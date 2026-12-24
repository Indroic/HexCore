"""
El `session_id` es estable: el mismo desde el sign-in hasta que la sesión termina.

El refresh rota la **fila** y el refresh token, no la identidad de la sesión. Lo que se fija acá
es que el access token, el `Principal`, los eventos, el sobre de las colas y las revocaciones
hablan del mismo identificador —el `family_id`— sin configurar nada, y que ni la rotación ni la
detección de reuso pierden fuerza por eso.
"""
from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta

import pytest

pytest.importorskip("sqlalchemy")
pytest.importorskip("aiosqlite")
pytest.importorskip("joserfc")
pytest.importorskip("argon2")

from sqlalchemy.pool import StaticPool  # noqa: E402

from hexcore.cqrs import background_command  # noqa: E402
from hexcore.darwin import (  # noqa: E402
    AuthContext,
    FixedClock,
    IdentityConfig,
    IdentitySession,
    Principal,
    StaticKeyStore,
    TokenConfig,
    TokenRevokedError,
    WorkerContextIntegrityError,
    configure_identity,
    create_identity_tables,
    current_auth,
    generate_signing_key,
    reset_identity,
)
from hexcore.darwin.domain.events import (  # noqa: E402
    SessionCreatedEvent,
    SessionRefreshedEvent,
    SessionReuseDetectedEvent,
    SessionRevokedEvent,
)
from hexcore.domain.cqrs.commands import Command  # noqa: E402
from hexcore.infrastructure.repositories.orms.sqlalchemy.session import (  # noqa: E402
    dispose_engine,
    init_engine,
)

AHORA = datetime(2026, 8, 6, 12, 0, tzinfo=UTC)
CLAVE = "k" * 48
MAIL = "ana@ejemplo.com"
PASS = "una frase larga y buena"


@background_command(queue="sesiones")
class AnotarAccion(Command):
    nota: str = "x"


class _Eventos:
    """Junta lo publicado; `SessionService` sólo usa `publish`."""

    def __init__(self) -> None:
        self.todos: list[object] = []

    async def publish(self, evento: object) -> None:
        self.todos.append(evento)

    def de(self, tipo: type) -> list:
        return [e for e in self.todos if isinstance(e, tipo)]


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
def reloj() -> FixedClock:
    return FixedClock(AHORA)


@pytest.fixture
def eventos() -> _Eventos:
    return _Eventos()


@pytest.fixture
def contenedor(reloj, eventos):
    asyncio.run(dispose_engine())
    motor = init_engine("sqlite+aiosqlite:///:memory:", poolclass=StaticPool)
    asyncio.run(create_identity_tables(motor))

    from hexcore.config import LazyConfig
    from hexcore.infrastructure.cache.cache_backends.memory import MemoryCache

    LazyConfig.get_config().cache_backend = MemoryCache()

    reset_identity()
    yield configure_identity(
        IdentityConfig(
            storage="sqlalchemy",
            secret_key=CLAVE,
            tokens=TokenConfig(issuer="https://api.test"),
            require_verified_email=False,
        ),
        clock=reloj,
        key_store=StaticKeyStore([generate_signing_key(kid="k1")]),
        events=eventos,
    )
    reset_identity()
    asyncio.run(dispose_engine())


@pytest.fixture
def sesiones(contenedor):
    return contenedor.session_service()


async def _entrar(contenedor):
    identidad = contenedor.identity_service()
    if await contenedor.users().get_by_email(MAIL) is None:
        await identidad.sign_up(email=MAIL, password=PASS)
    return await identidad.sign_in(identifier=MAIL, password=PASS)


async def _sid(sesiones, par) -> object:
    contexto = await sesiones.authenticate(par.access_token, transport="cookie")
    return contexto.actor.session_id


async def _refrescar(sesiones, par):
    return await sesiones.refresh(par.refresh_token, transport="cookie")


@pytest.mark.anyio
async def test_el_session_id_no_cambia_al_refrescar(contenedor, sesiones):
    _, sesion, primero = await _entrar(contenedor)
    _, segundo = await _refrescar(sesiones, primero)
    fila, tercero = await _refrescar(sesiones, segundo)

    ids = [await _sid(sesiones, p) for p in (primero, segundo, tercero)]

    assert ids == [sesion.family_id] * 3
    assert [p.session_id for p in (primero, segundo, tercero)] == ids
    assert fila.id != sesion.id, "la fila sí rota: es lo que detecta el reuso"
    contexto = await sesiones.authenticate(tercero.access_token, transport="cookie")
    assert contexto.subject.session_id == sesion.family_id


@pytest.mark.anyio
async def test_el_access_token_anterior_vale_hasta_vencer(contenedor, sesiones):
    """El `sid` es compartido: denegarlo al rotar cortaría también al token nuevo."""
    _, _, primero = await _entrar(contenedor)
    await _refrescar(sesiones, primero)

    await sesiones.authenticate(primero.access_token, transport="cookie")


@pytest.mark.anyio
@pytest.mark.parametrize("con_el_id", ["estable", "de_la_primera_fila", "de_la_fila_viva"])
async def test_revocar_tras_un_refresh_cierra_la_sesion_entera(
    contenedor, sesiones, con_el_id
):
    _, sesion, primero = await _entrar(contenedor)
    fila, segundo = await _refrescar(sesiones, primero)
    ids = {
        "estable": segundo.session_id,
        "de_la_primera_fila": sesion.id,
        "de_la_fila_viva": fila.id,
    }

    await sesiones.revoke(ids[con_el_id])

    for par in (primero, segundo):
        with pytest.raises(TokenRevokedError):
            await sesiones.authenticate(par.access_token, transport="cookie")
    with pytest.raises(TokenRevokedError):
        await _refrescar(sesiones, segundo)


@pytest.mark.anyio
async def test_reusar_un_refresh_rechaza_el_access_token_vigente(
    contenedor, sesiones, reloj
):
    _, _, primero = await _entrar(contenedor)
    _, segundo = await _refrescar(sesiones, primero)
    reloj.advance(seconds=11)

    with pytest.raises(TokenRevokedError, match="reuso"):
        await _refrescar(sesiones, primero)

    with pytest.raises(TokenRevokedError):
        await sesiones.authenticate(segundo.access_token, transport="cookie")
    with pytest.raises(TokenRevokedError):
        await _refrescar(sesiones, segundo)


@pytest.mark.anyio
async def test_revoke_all_for_cuenta_sesiones_y_no_filas(contenedor, sesiones):
    usuario, _, uno = await _entrar(contenedor)
    _, _, dos = await _entrar(contenedor)
    _, uno_rotado = await _refrescar(sesiones, uno)

    cerradas = await sesiones.revoke_all_for(usuario.id, reason="test")

    assert cerradas == 2
    for par in (uno_rotado, dos):
        assert await contenedor.revocations().is_revoked(par.session_id)


@pytest.mark.anyio
async def test_los_eventos_llevan_el_id_estable(contenedor, sesiones, eventos, reloj):
    _, sesion, primero = await _entrar(contenedor)
    fila, segundo = await _refrescar(sesiones, primero)
    await _refrescar(sesiones, segundo)
    reloj.advance(seconds=11)
    with pytest.raises(TokenRevokedError):
        await _refrescar(sesiones, primero)
    await sesiones.revoke(fila.id)

    estable = sesion.family_id
    assert [e.session_id for e in eventos.de(SessionCreatedEvent)] == [estable]
    rotaciones = eventos.de(SessionRefreshedEvent)
    assert [e.session_id for e in rotaciones] == [estable, estable]
    # La fila que se reemplazó, para reconstruir el linaje.
    assert rotaciones[0].previous_session_id == sesion.id
    assert rotaciones[1].previous_session_id == fila.id
    assert [e.session_id for e in eventos.de(SessionReuseDetectedEvent)] == [estable]
    assert [e.session_id for e in eventos.de(SessionRevokedEvent)] == [estable]


# ── El sobre de las colas ─────────────────────────────────────────────────────
def _sellar(contenedor, usuario, session_id):
    principal = Principal(user_id=usuario.id, session_id=session_id)
    contexto = AuthContext(actor=principal, subject=principal, transport="cookie")
    return contenedor.envelope_codec().seal(contexto, AnotarAccion())


async def _restaurar(contenedor, sellado):
    async with contenedor.envelope_restorer().restore(sellado, AnotarAccion()):
        actual = current_auth()
        assert actual is not None
        return actual.actor.session_id


@pytest.mark.anyio
async def test_un_sobre_anterior_al_refresh_sigue_valiendo(contenedor, sesiones):
    usuario, _, primero = await _entrar(contenedor)
    sid = await _sid(sesiones, primero)
    # El sellado ata el sobre al mensaje: se restaura con el mismo `command_id`.
    comando = AnotarAccion()
    principal = Principal(user_id=usuario.id, session_id=sid)
    contexto = AuthContext(actor=principal, subject=principal, transport="cookie")
    sellado = contenedor.envelope_codec().seal(contexto, comando)

    await _refrescar(sesiones, primero)

    async with contenedor.envelope_restorer().restore(sellado, comando):
        actual = current_auth()
        assert actual is not None
        assert actual.actor.session_id == sid

    await sesiones.revoke(sid)
    with pytest.raises(WorkerContextIntegrityError, match="ya no está viva"):
        async with contenedor.envelope_restorer().restore(sellado, comando):
            pass  # pragma: no cover


@pytest.mark.anyio
async def test_un_sobre_con_el_id_de_una_fila_se_resuelve_por_su_familia(
    contenedor, sesiones
):
    """Los mensajes encolados antes de actualizar traen el id de la fila."""
    usuario, sesion, primero = await _entrar(contenedor)
    comando = AnotarAccion()
    principal = Principal(user_id=usuario.id, session_id=sesion.id)
    contexto = AuthContext(actor=principal, subject=principal, transport="cookie")
    sellado = contenedor.envelope_codec().seal(contexto, comando)

    await _refrescar(sesiones, primero)

    async with contenedor.envelope_restorer().restore(sellado, comando):
        assert current_auth() is not None


# ── El puerto ─────────────────────────────────────────────────────────────────
def _fila(usuario_id, familia, **cambios) -> IdentitySession:
    from uuid import uuid4

    datos = dict(
        actor_user_id=usuario_id,
        subject_user_id=usuario_id,
        family_id=familia,
        token_hash=uuid4().hex,
        expires_at=AHORA + timedelta(minutes=30),
    )
    datos.update(cambios)
    return IdentitySession(**datos)


@pytest.mark.anyio
@pytest.mark.parametrize("implementacion", ["propia", "por_defecto"])
@pytest.mark.parametrize("repositorio", ["sqlalchemy", "fake"])
async def test_la_fila_viva_de_una_familia(contenedor, repositorio, implementacion):
    from uuid import uuid4

    from hexcore.darwin.domain.ports import AbstractSessionRepository
    from hexcore.darwin.testing.fakes import FakeSessionRepository

    repo = (
        contenedor.sessions_repository()
        if repositorio == "sqlalchemy"
        else FakeSessionRepository()
    )
    usuario, _ = await contenedor.identity_service().sign_up(email=MAIL, password=PASS)
    familia = uuid4()
    buscar = (
        repo.get_live_in_family
        if implementacion == "propia"
        else AbstractSessionRepository.get_live_in_family.__get__(repo)
    )

    await repo.add(_fila(usuario.id, familia, consumed_at=AHORA))
    await repo.add(_fila(usuario.id, familia, revoked_at=AHORA))
    await repo.add(_fila(usuario.id, familia, expires_at=AHORA))
    assert await buscar(familia, at=AHORA) is None

    viva = await repo.add(_fila(usuario.id, familia))
    encontrada = await buscar(familia, at=AHORA)

    assert encontrada is not None and encontrada.id == viva.id
    assert await buscar(uuid4(), at=AHORA) is None
