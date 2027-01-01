"""
`api_token` contra la app real y los dos almacenamientos.

Lo que se fija: que el token sólo puede lo que dice su lista, que revocarlo vale desde la petición
siguiente, que siempre se sabe quién actuó, y que un token no sirve para administrar tokens.
"""
from __future__ import annotations

import asyncio
import os
import typing as t

import pytest

pytest.importorskip("sqlalchemy")
pytest.importorskip("aiosqlite")
pytest.importorskip("fastapi")
pytest.importorskip("httpx")
pytest.importorskip("joserfc")
pytest.importorskip("argon2")

from fastapi import APIRouter, Depends  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import select  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402

from hexcore.darwin import (  # noqa: E402
    IdentityConfig,
    PluginRegistry,
    StaticKeyStore,
    SystemPrincipal,
    build_identity_router,
    configure_identity,
    create_identity_tables,
    generate_signing_key,
    reset_identity,
)
from hexcore.darwin.domain.ports import (  # noqa: E402
    AbstractPrincipalResolver,
    ResolvedPrincipal,
)
from hexcore.darwin.infrastructure.api.authorization import require_permission  # noqa: E402
from hexcore.darwin.infrastructure.api.dependencies import provide_auth  # noqa: E402
from hexcore.darwin.plugins.api_token import (  # noqa: E402
    ApiTokenNotFoundError,
    ApiTokenPlugin,
    InvalidApiTokenError,
    get_api_token_service,
)
from hexcore.darwin.plugins.api_token.orms.sqlalchemy.models import (  # noqa: E402
    ApiTokenModel,
    create_api_token_tables,
)
from hexcore.fastapi import AppFeatures, create_app  # noqa: E402
from hexcore.infrastructure.repositories.orms.sqlalchemy.session import (  # noqa: E402
    dispose_engine,
    init_engine,
)

CLAVE = "k" * 48
PASS = "una frase larga y buena"
VER, VENDER = "contabilidad.ver", "venta.crear"


class _TodosAdministran(AbstractPrincipalResolver):
    async def resolve(self, user: t.Any) -> ResolvedPrincipal:
        return ResolvedPrincipal(scopes=frozenset({"api_token.manage"}))


@pytest.fixture
def plugin() -> ApiTokenPlugin:
    return ApiTokenPlugin(permissions=[VER, VENDER])


@pytest.fixture
def client(plugin: ApiTokenPlugin) -> t.Iterator[TestClient]:
    asyncio.run(dispose_engine())
    motor = init_engine("sqlite+aiosqlite:///:memory:", poolclass=StaticPool)
    asyncio.run(create_identity_tables(motor))
    asyncio.run(create_api_token_tables(motor))

    from hexcore.config import LazyConfig
    from hexcore.infrastructure.cache.cache_backends.memory import MemoryCache

    # El límite de intentos de sign-in vive en el cache, y se compartiría entre tests.
    LazyConfig.get_config().cache_backend = MemoryCache()

    reset_identity()
    plugins = PluginRegistry([plugin])
    configure_identity(
        IdentityConfig(
            storage="sqlalchemy", secret_key=CLAVE, require_verified_email=False
        ),
        key_store=StaticKeyStore([generate_signing_key(kid="k1")]),
        plugins=plugins,
        principals=_TodosAdministran(),
    )

    router = APIRouter()

    @router.get("/contabilidad", dependencies=[Depends(require_permission(VER))])
    async def contabilidad(auth: t.Any = Depends(provide_auth)) -> dict[str, t.Any]:
        return {
            "autor": auth.actor_id,
            "es_sistema": isinstance(auth.actor, SystemPrincipal),
        }

    @router.post("/ventas", dependencies=[Depends(require_permission(VENDER))])
    async def vender() -> dict[str, bool]:
        return {"ok": True}

    app = create_app(
        title="t",
        features=AppFeatures(auth_context=True, csrf=True),
        routers=[build_identity_router(), *plugins.routers(), router],
    )
    with TestClient(app) as cliente:
        yield cliente

    reset_identity()
    asyncio.run(dispose_engine())


def _crear(*permisos: str, nombre: str = "Central") -> tuple[t.Any, str]:
    return asyncio.run(
        get_api_token_service().create(name=nombre, permissions=permisos)
    )


def _cabeceras(secreto: str, operador: str | None = "Indroic") -> dict[str, str]:
    base = {"Authorization": f"Bearer {secreto}"}
    return base if operador is None else {**base, "X-Operator": operador}


@pytest.fixture
def admin(client: TestClient) -> dict[str, str]:
    """Las cabeceras de un usuario real con permiso para administrar tokens."""
    from hexcore.darwin.application.container import get_identity_container

    asyncio.run(
        get_identity_container()
        .identity_service()
        .sign_up(email="admin@ejemplo.com", password=PASS)
    )
    respuesta = client.post(
        "/auth/sign-in",
        json={"email": "admin@ejemplo.com", "password": PASS},
        headers={"X-Darwin-Transport": "bearer"},
    )
    assert respuesta.status_code == 200, respuesta.text
    client.cookies.clear()
    return {"Authorization": f"Bearer {respuesta.json()['access_token']}"}


class TestPeticiones:
    def test_el_autor_es_la_persona_y_el_sistema(self, client: TestClient):
        _, secreto = _crear(VER)

        respuesta = client.get("/contabilidad", headers=_cabeceras(secreto))

        assert respuesta.status_code == 200
        assert respuesta.json() == {"autor": "Indroic (Central)", "es_sistema": True}

    def test_solo_puede_lo_que_dice_su_lista(self, client: TestClient):
        _, lectura = _crear(VER)
        _, venta = _crear(VENDER)

        assert client.post("/ventas", headers=_cabeceras(lectura)).status_code == 403
        assert client.post("/ventas", headers=_cabeceras(venta)).status_code == 200

    def test_revocado_deja_de_servir_en_la_peticion_siguiente(self, client: TestClient):
        token, secreto = _crear(VER)
        assert client.get("/contabilidad", headers=_cabeceras(secreto)).status_code == 200

        asyncio.run(get_api_token_service().revoke(token.id))

        assert client.get("/contabilidad", headers=_cabeceras(secreto)).status_code == 401

    def test_rotar_no_cambia_el_autor(self, client: TestClient):
        viejo, _ = _crear(VER)
        _, nuevo = _crear(VER)
        asyncio.run(get_api_token_service().revoke(viejo.id))

        respuesta = client.get("/contabilidad", headers=_cabeceras(nuevo))

        assert respuesta.json()["autor"] == "Indroic (Central)"

    @pytest.mark.parametrize(
        "operador", [None, "", "con espacio", "Indroic (Otro)", "a" * 65, "Indroic,Otro"]
    )
    def test_sin_un_operador_valido_no_entra(
        self, client: TestClient, operador: str | None
    ):
        _, secreto = _crear(VER)

        respuesta = client.get("/contabilidad", headers=_cabeceras(secreto, operador))

        assert respuesta.status_code == 401

    def test_un_token_inventado_no_entra(self, client: TestClient):
        assert (
            client.get("/contabilidad", headers=_cabeceras("hxt_inventado")).status_code
            == 401
        )

    def test_quitar_un_permiso_del_plugin_se_lo_quita_a_los_tokens(
        self, client: TestClient, plugin: ApiTokenPlugin
    ):
        _, secreto = _crear(VER, VENDER)
        plugin._permissions = frozenset({VER})
        plugin.reset()

        assert client.get("/contabilidad", headers=_cabeceras(secreto)).status_code == 200
        assert client.post("/ventas", headers=_cabeceras(secreto)).status_code == 403

    @pytest.mark.parametrize(
        "metodo, ruta", [("GET", "/auth/sessions"), ("POST", "/auth/sign-out-everywhere")]
    )
    def test_las_rutas_que_son_de_un_usuario_lo_rechazan(
        self, client: TestClient, metodo: str, ruta: str
    ):
        _, secreto = _crear(VER)

        respuesta = client.request(metodo, ruta, headers=_cabeceras(secreto))

        assert respuesta.status_code == 403

    def test_la_cabecera_no_cambia_a_un_usuario_normal(
        self, client: TestClient, admin: dict[str, str]
    ):
        respuesta = client.get("/auth/me", headers={**admin, "X-Operator": "Indroic"})

        assert respuesta.json()["email"] == "admin@ejemplo.com"


class TestMotorSoloDePlugins:
    """Una app puede armar el motor sin `ScopeAuthorizationProvider`: el plugin decide igual."""

    @pytest.fixture(autouse=True)
    def _motor(self, client: TestClient) -> None:
        from hexcore.darwin.application.authorization import AuthorizationEngine
        from hexcore.darwin.application.container import get_identity_container

        contenedor = get_identity_container()
        contenedor._authorizer = AuthorizationEngine(
            contenedor.plugins.authorization_providers()
        )

    def test_el_token_puede_lo_que_dice_su_lista_y_nada_mas(self, client: TestClient):
        _, secreto = _crear(VER)

        assert client.get("/contabilidad", headers=_cabeceras(secreto)).status_code == 200
        assert client.post("/ventas", headers=_cabeceras(secreto)).status_code == 403
        assert (
            client.get("/auth/api-tokens", headers=_cabeceras(secreto)).status_code == 403
        )

    def test_el_permiso_se_compara_exacto(self, client: TestClient):
        from hexcore.darwin.application.container import get_identity_container
        from hexcore.darwin.domain.authorization import AccessRequest

        _, secreto = _crear(VER)
        motor = get_identity_container().authorizer()

        async def efecto(accion: str) -> str:
            contexto = await get_api_token_service().authenticate(secreto, "Indroic")
            assert contexto is not None
            return (
                await motor.decide(AccessRequest(context=contexto, action=accion))
            ).effect

        assert asyncio.run(efecto(VER)) == "allow"
        for otra in ("contabilidad", f"{VER}.todo", "contabilidad.*"):
            assert asyncio.run(efecto(otra)) == "deny"

    def test_no_le_da_nada_a_un_usuario_ni_a_un_proceso_interno(self, client: TestClient):
        from uuid import uuid4

        from hexcore.darwin.application.container import get_identity_container
        from hexcore.darwin.domain.authorization import AccessRequest
        from hexcore.darwin.domain.context import AuthContext, system_context

        motor = get_identity_container().authorizer()
        usuario = AuthContext.external(uuid4(), scopes={VER})
        with system_context("cron:cierre", scopes={VER}) as proceso:
            for contexto in (usuario, proceso):
                decision = asyncio.run(
                    motor.decide(AccessRequest(context=contexto, action=VER))
                )
                assert decision.effect == "deny"


class TestGestion:
    def test_crear_listar_usar_y_revocar(
        self, client: TestClient, admin: dict[str, str]
    ):
        creado = client.post(
            "/auth/api-tokens",
            json={"name": "Central", "permissions": [VER]},
            headers=admin,
        )
        assert creado.status_code == 201, creado.text
        secreto, id_ = creado.json()["token"], creado.json()["id"]

        listado = client.get("/auth/api-tokens", headers=admin)
        assert [x["name"] for x in listado.json()] == ["Central"]
        # El valor sólo sale en la respuesta de creación, y el hash en ninguna.
        assert secreto not in listado.text
        assert "hash" not in listado.text

        assert client.get("/contabilidad", headers=_cabeceras(secreto)).status_code == 200
        url = f"/auth/api-tokens/{id_}"
        assert client.delete(url, headers=admin).status_code == 204
        assert client.get("/contabilidad", headers=_cabeceras(secreto)).status_code == 401
        assert client.delete(url, headers=admin).status_code == 404
        assert client.get("/auth/api-tokens", headers=admin).json()[0]["revoked_at"]

    def test_los_permisos_que_se_pueden_elegir(
        self, client: TestClient, admin: dict[str, str]
    ):
        respuesta = client.get("/auth/api-tokens/permissions", headers=admin)

        assert respuesta.json() == [VER, VENDER]

    def test_un_token_no_administra_tokens(self, client: TestClient):
        _, secreto = _crear(VER, VENDER)

        assert client.get("/auth/api-tokens").status_code == 401
        for metodo in ("GET", "POST"):
            respuesta = client.request(
                metodo, "/auth/api-tokens", headers=_cabeceras(secreto)
            )
            assert respuesta.status_code == 403

    @pytest.mark.parametrize(
        "nombre, permisos",
        [
            ("Central", []),
            ("Central", ["otro.permiso"]),
            ("Central", ["*"]),
            ("Central", ["api_token.manage"]),
            ("", [VER]),
            ("Central)", [VER]),
            (" Central", [VER]),
            ("a" * 65, [VER]),
        ],
    )
    def test_lo_invalido_es_422(
        self,
        client: TestClient,
        admin: dict[str, str],
        nombre: str,
        permisos: list[str],
    ):
        respuesta = client.post(
            "/auth/api-tokens",
            json={"name": nombre, "permissions": permisos},
            headers=admin,
        )

        assert respuesta.status_code == 422


class TestServicio:
    def test_guarda_el_hash_y_no_el_token(self, client: TestClient):
        from hexcore.infrastructure.uow.scopes import session_scope

        _, secreto = _crear(VER)

        async def leer() -> t.Any:
            async with session_scope() as session:
                return await session.scalar(select(ApiTokenModel))

        fila = asyncio.run(leer())
        assert secreto.startswith("hxt_")
        assert len(fila.token_hash) == 64
        assert secreto not in (fila.token_hash, fila.name)

    @pytest.mark.parametrize("permiso", ["*", "venta.*", "api_token.manage"])
    def test_el_plugin_no_acepta_permisos_peligrosos(self, permiso: str):
        with pytest.raises(ValueError, match="no puede tener"):
            ApiTokenPlugin(permissions=[permiso])

    def test_sin_registrar_el_error_dice_como(self):
        reset_identity()
        configure_identity(IdentityConfig(storage="sqlalchemy", secret_key=CLAVE))
        try:
            with pytest.raises(RuntimeError, match="ApiTokenPlugin"):
                get_api_token_service()
        finally:
            reset_identity()

    def test_los_errores_son_propios(self, client: TestClient):
        token, _ = _crear(VER)
        servicio = get_api_token_service()
        asyncio.run(servicio.revoke(token.id))

        with pytest.raises(ApiTokenNotFoundError):
            asyncio.run(servicio.revoke(token.id))
        with pytest.raises(InvalidApiTokenError):
            asyncio.run(servicio.create(name="Central", permissions=["x"]))


@pytest.mark.mongo
@pytest.mark.skipif(
    not os.environ.get("HEXCORE_TEST_MONGO_URI"), reason="sin HEXCORE_TEST_MONGO_URI"
)
def test_el_mismo_ciclo_contra_mongo_real():
    """Crear, autenticar, listar y revocar con el repositorio de Beanie."""
    pytest.importorskip("beanie")
    from beanie import init_beanie
    from pymongo import AsyncMongoClient

    from hexcore.darwin.infrastructure.clock import SystemClock
    from hexcore.darwin.plugins.api_token.orms.beanie.repository import (
        PLUGIN_DOCUMENTS,
        BeanieApiTokenRepository,
    )
    from hexcore.darwin.plugins.api_token.service import ApiTokenService

    async def ciclo() -> None:
        cliente = AsyncMongoClient(os.environ["HEXCORE_TEST_MONGO_URI"])
        db = cliente.get_database("hexcore_test_api_token")
        await cliente.drop_database(db.name)
        try:
            await init_beanie(database=db, document_models=list(PLUGIN_DOCUMENTS))
            servicio = ApiTokenService(
                repository=BeanieApiTokenRepository(),
                clock=SystemClock(),
                permissions=frozenset({VER}),
            )
            token, secreto = await servicio.create(name="Central", permissions=[VER])

            contexto = await servicio.authenticate(secreto, "Indroic")
            assert contexto is not None
            assert contexto.actor_id == "Indroic (Central)"
            assert contexto.actor.scopes == {VER}

            await servicio.revoke(token.id)
            assert await servicio.authenticate(secreto, "Indroic") is None
            with pytest.raises(ApiTokenNotFoundError):
                await servicio.revoke(token.id)
            (listado,) = await servicio.list()
            assert listado.id == token.id
            assert listado.revoked_at is not None and listado.revoked_at.tzinfo
        finally:
            await cliente.drop_database(db.name)
            await cliente.close()

    asyncio.run(ciclo())
