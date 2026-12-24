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
from types import SimpleNamespace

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


class _Coleccion:
    """
    Un `SessionDocument` en memoria que **evalúa** los filtros del adaptador de Beanie.

    No es Mongo: cubre lo que el adaptador de sesiones usa (igualdades, `>`, `$or`, `$set`).
    """

    def __init__(self) -> None:
        self.docs: list[SimpleNamespace] = []

        class _Campo:
            def __init__(self, nombre: str) -> None:
                self.nombre = nombre

            def __eq__(self, valor: object) -> object:  # type: ignore[override]
                return (self.nombre, "==", valor)

            def __ne__(self, valor: object) -> object:  # type: ignore[override]
                return (self.nombre, "!=", valor)

            def __gt__(self, valor: object) -> object:
                return (self.nombre, ">", valor)

        for campo in ("entity_id", "family_id", "revoked_at", "consumed_at", "expires_at"):
            setattr(self, campo, _Campo(campo))

    def __call__(self, **datos: object) -> SimpleNamespace:
        doc = SimpleNamespace(**datos)

        async def insert() -> None:
            self.docs.append(doc)

        doc.insert = insert
        return doc

    def find_one(self, *filtros: object) -> "_Consulta":
        return _Consulta(self, filtros, una=True)

    def find(self, *filtros: object) -> "_Consulta":
        return _Consulta(self, filtros, una=False)


def _cumple(doc: SimpleNamespace, filtro: object) -> bool:
    if not isinstance(filtro, tuple):  # `Or(...)` de Beanie
        return any(_cumple(doc, f) for f in filtro.expressions)  # type: ignore[attr-defined]
    nombre, operador, valor = filtro
    real = getattr(doc, nombre)
    if operador == "==":
        return real == valor
    if operador == "!=":
        return real != valor
    return real > valor


class _Consulta:
    def __init__(self, coleccion: _Coleccion, filtros: tuple, *, una: bool) -> None:
        self.coleccion, self.filtros, self.una = coleccion, filtros, una
        self.tope = 0

    def _hallados(self) -> list[SimpleNamespace]:
        return [d for d in self.coleccion.docs if all(_cumple(d, f) for f in self.filtros)]

    def __await__(self):
        async def _resolver() -> SimpleNamespace | None:
            hallados = self._hallados()
            return hallados[0] if hallados else None

        return _resolver().__await__()

    def sort(self, _orden: str) -> "_Consulta":
        return self

    def limit(self, tope: int) -> "_Consulta":
        self.tope = tope
        return self

    async def to_list(self) -> list[SimpleNamespace]:
        hallados = sorted(self._hallados(), key=lambda d: d.created_at, reverse=True)
        return hallados[: self.tope or None]

    async def update(self, operacion: dict, **_: object) -> SimpleNamespace:
        hallados = self._hallados()[: 1 if self.una else None]
        for doc in hallados:
            doc.__dict__.update(operacion["$set"])
        return SimpleNamespace(modified_count=len(hallados))


def coleccion_en_memoria() -> _Coleccion:
    return _Coleccion()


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
async def _restaurar(contenedor, usuario, session_id) -> None:
    """Sella un sobre para esa sesión y lo restaura, como haría el worker."""
    principal = Principal(user_id=usuario.id, session_id=session_id)
    contexto = AuthContext(actor=principal, subject=principal, transport="cookie")
    comando = AnotarAccion()
    sellado = contenedor.envelope_codec().seal(contexto, comando)
    async with contenedor.envelope_restorer().restore(sellado, comando):
        assert current_auth() is not None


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
async def _repositorio(contenedor, cual: str):
    """El repositorio pedido y un id de usuario que sirva para sus filas."""
    from uuid import uuid4

    if cual == "sqlalchemy":
        usuario, _ = await contenedor.identity_service().sign_up(email=MAIL, password=PASS)
        return contenedor.sessions_repository(), usuario.id
    if cual == "fake":
        from hexcore.darwin.testing.fakes import FakeSessionRepository

        return FakeSessionRepository(), uuid4()
    pytest.importorskip("beanie")
    from hexcore.darwin.infrastructure.orms.beanie.repositories import (
        BeanieSessionRepository,
    )

    return BeanieSessionRepository(document=coleccion_en_memoria()), uuid4()


def _buscar(repo, implementacion: str):
    from hexcore.darwin.domain.ports import AbstractSessionRepository

    if implementacion == "propia":
        return repo.get_live_in_family
    return AbstractSessionRepository.get_live_in_family.__get__(repo)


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

    repo, usuario_id = await _repositorio(contenedor, repositorio)
    familia = uuid4()
    buscar = _buscar(repo, implementacion)

    await repo.add(_fila(usuario_id, familia, consumed_at=AHORA))
    await repo.add(_fila(usuario_id, familia, expires_at=AHORA))
    assert await buscar(familia, at=AHORA) is None

    viva = await repo.add(_fila(usuario_id, familia))
    encontrada = await buscar(familia, at=AHORA)

    assert encontrada is not None and encontrada.id == viva.id
    assert await buscar(uuid4(), at=AHORA) is None


# ── Revocar mientras se rota ──────────────────────────────────────────────────
@pytest.mark.anyio
@pytest.mark.parametrize("corte", ["sign_out", "sign_out_everywhere", "reuso"])
async def test_revocar_entre_consumir_y_crear_no_resucita_la_sesion(
    contenedor, sesiones, reloj, monkeypatch, corte
):
    """La revocación cae cuando la fila vieja ya se consumió y la nueva todavía no existe."""
    usuario, sesion, primero = await _entrar(contenedor)
    _, segundo = await _refrescar(sesiones, primero)
    reloj.advance(seconds=11)

    async def _cortar() -> None:
        if corte == "sign_out":
            await sesiones.revoke(sesion.family_id)
        elif corte == "sign_out_everywhere":
            await sesiones.revoke_all_for(usuario.id, reason="test")
        else:
            with pytest.raises(TokenRevokedError, match="reuso"):
                await _refrescar(sesiones, primero)

    repo = contenedor.sessions_repository()
    agregar = repo.add
    nuevas: list[IdentitySession] = []

    async def _agregar_tras_el_corte(fila: IdentitySession) -> IdentitySession:
        await _cortar()
        nuevas.append(await agregar(fila))
        return nuevas[-1]

    monkeypatch.setattr(repo, "add", _agregar_tras_el_corte)

    with pytest.raises(TokenRevokedError):
        await _refrescar(sesiones, segundo)

    nueva = await repo.get(nuevas[0].id)
    assert nueva is not None and nueva.revoked_at is not None, "la fila nueva nace muerta"
    with pytest.raises(WorkerContextIntegrityError, match="ya no está viva"):
        await _restaurar(contenedor, usuario, sesion.family_id)


@pytest.mark.anyio
@pytest.mark.parametrize("implementacion", ["propia", "por_defecto"])
@pytest.mark.parametrize("repositorio", ["sqlalchemy", "fake", "beanie"])
async def test_una_familia_con_una_fila_revocada_no_esta_viva(
    contenedor, repositorio, implementacion
):
    """
    Si la revocación no alcanzó a la fila que una rotación estaba creando, queda viva al lado
    de una revocada. La sesión está terminada igual.
    """
    from uuid import uuid4

    repo, usuario_id = await _repositorio(contenedor, repositorio)
    familia = uuid4()
    await repo.add(_fila(usuario_id, familia, revoked_at=AHORA, created_at=AHORA))
    await repo.add(
        _fila(usuario_id, familia, created_at=AHORA + timedelta(seconds=1))
    )

    assert await _buscar(repo, implementacion)(familia, at=AHORA) is None


# ── `repo.revoke` con el id estable ───────────────────────────────────────────
@pytest.mark.anyio
@pytest.mark.parametrize("repositorio", ["sqlalchemy", "fake", "beanie"])
async def test_el_revoke_del_repositorio_acepta_el_id_estable(contenedor, repositorio):
    from uuid import uuid4

    repo, usuario_id = await _repositorio(contenedor, repositorio)
    familia, otra = uuid4(), uuid4()
    consumida = await repo.add(_fila(usuario_id, familia, consumed_at=AHORA))
    viva = await repo.add(_fila(usuario_id, familia))
    ajena = await repo.add(_fila(usuario_id, otra))

    await repo.revoke(familia, at=AHORA, reason="logout")

    for fila in (consumida, viva):
        guardada = await repo.get(fila.id)
        assert guardada is not None and guardada.revoked_at is not None
    intacta = await repo.get(ajena.id)
    assert intacta is not None and intacta.revoked_at is None


@pytest.mark.anyio
@pytest.mark.parametrize("repositorio", ["sqlalchemy", "fake", "beanie"])
async def test_el_revoke_del_repositorio_con_un_id_de_fila_toca_solo_esa(
    contenedor, repositorio
):
    from uuid import uuid4

    repo, usuario_id = await _repositorio(contenedor, repositorio)
    familia = uuid4()
    una = await repo.add(_fila(usuario_id, familia, consumed_at=AHORA))
    otra = await repo.add(_fila(usuario_id, familia))

    await repo.revoke(una.id, at=AHORA, reason="logout")

    assert (await repo.get(una.id)).revoked_at is not None
    assert (await repo.get(otra.id)).revoked_at is None


@pytest.mark.anyio
async def test_la_fila_viva_en_beanie(contenedor):
    from uuid import uuid4

    repo, usuario_id = await _repositorio(contenedor, "beanie")
    familia = uuid4()
    await repo.add(_fila(usuario_id, familia, consumed_at=AHORA))
    await repo.add(_fila(usuario_id, familia, expires_at=AHORA))
    assert await repo.get_live_in_family(familia, at=AHORA) is None

    viva = await repo.add(_fila(usuario_id, familia))

    encontrada = await repo.get_live_in_family(familia, at=AHORA)
    assert encontrada is not None and encontrada.id == viva.id
    assert await repo.get_live_in_family(uuid4(), at=AHORA) is None
