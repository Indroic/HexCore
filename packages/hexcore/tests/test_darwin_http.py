"""
Darwin Fase 7: el borde HTTP, contra la app real.

`TestClient` sobre `create_app()`, con SQLite en memoria. Lo que se fija:

1. **Un endpoint, dos transportes.** El cliente cookie recibe `Set-Cookie` y **ningún** token
   en el cuerpo; el cliente Bearer recibe los tokens en el cuerpo y **ningún** `Set-Cookie`.
2. **Los atributos de la cookie, aserteados literalmente**: prefijo `__Host-`, `HttpOnly`,
   `Secure`, `SameSite=Lax`, `Path=/`, sin `Domain`.
3. **El token va atado a su transporte**: una cookie replayeada como Bearer se rechaza.
4. **CSRF**: cross-origin con cookie válida → 403; origen declarado + double-submit → 200; sin
   header → 403; valor forjado → 403; `GET` exento.
5. **401 con `WWW-Authenticate`** (RFC 6750 §3), que sólo es posible por el `headers_for` de
   la Fase 0.
6. **Fijación de sesión**: el token cambia en sign-in y en cambio de contraseña.
7. El `reset` del ContextVar ocurre **aunque el endpoint lance**.
"""
from __future__ import annotations

import asyncio
import base64
import json
from datetime import UTC, datetime
from uuid import UUID

import pytest

pytest.importorskip("sqlalchemy")
pytest.importorskip("aiosqlite")
pytest.importorskip("fastapi")
pytest.importorskip("httpx")
pytest.importorskip("joserfc")
pytest.importorskip("argon2")

from fastapi import Depends  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402

from hexcore.config import ServerConfig  # noqa: E402
from hexcore.darwin import (  # noqa: E402
    AuthContext,
    CSRF_HEADER,
    CookieConfig,
    FixedClock,
    IdentityConfig,
    StaticKeyStore,
    TokenConfig,
    build_identity_router,
    configure_identity,
    create_identity_tables,
    current_auth,
    derive_csrf_token,
    generate_signing_key,
    provide_auth,
    require_scopes,
    reset_identity,
)
from hexcore.darwin.infrastructure.transports import TRANSPORT_HEADER  # noqa: E402
from hexcore.fastapi import AppFeatures, create_app  # noqa: E402
from hexcore.infrastructure.repositories.orms.sqlalchemy.session import (  # noqa: E402
    dispose_engine,
    init_engine,
)

AHORA = datetime(2026, 8, 6, 12, 0, tzinfo=UTC)
SQLITE_URL = "sqlite+aiosqlite:///:memory:"
CLAVE = "k" * 48
ORIGEN = "https://app.test"
MAIL = "ana@test.com"
PASS = "una frase larga y buena"


@pytest.fixture
def anyio_backend():
    return "asyncio"


def _configurar(
    *,
    secure_cookies: bool = False,
    verified: bool = False,
    trusted_origin_predicate=None,
    expose_csrf_header: bool = True,
):
    """
    Cablea Darwin contra SQLite en memoria.

    `secure=False` por defecto: `TestClient` habla `http://`, y una cookie `Secure` no se
    guardaría — el test fallaría por el transporte y no por lo que quiere probar. Los tests
    que verifican los atributos de la cookie sí piden `secure=True` y leen el header crudo.
    """
    asyncio.run(dispose_engine())
    motor = init_engine(SQLITE_URL, poolclass=StaticPool)
    asyncio.run(create_identity_tables(motor))

    # El `rate_limit` del router usa `config.cache_backend`, que es un `MemoryCache`
    # **global del proceso**. Sin resetearlo, el contador de intentos de login se acumula
    # entre tests: los primeros pasan y del sexto en adelante todo da 429, con el síntoma
    # desconcertante de que cada test pasa aislado y falla en la suite.
    from hexcore.config import LazyConfig
    from hexcore.infrastructure.cache.cache_backends.memory import MemoryCache

    LazyConfig.get_config().cache_backend = MemoryCache()

    reset_identity()
    return configure_identity(
        IdentityConfig(
            storage="sqlalchemy",
            secret_key=CLAVE,
            tokens=TokenConfig(issuer="https://api.test"),
            cookies=CookieConfig(secure=secure_cookies),
            trusted_origins=(ORIGEN,),
            trusted_origin_predicate=trusted_origin_predicate,
            expose_csrf_header=expose_csrf_header,
            require_verified_email=not verified,
        ),
        clock=FixedClock(AHORA),
        key_store=StaticKeyStore([generate_signing_key(kid="k1")]),
    )


@pytest.fixture
def contenedor():
    yield _configurar(verified=True)
    reset_identity()
    asyncio.run(dispose_engine())


@pytest.fixture
def contenedor_sin_cabecera_csrf():
    yield _configurar(verified=True, expose_csrf_header=False)
    reset_identity()
    asyncio.run(dispose_engine())


@pytest.fixture
def app(contenedor):
    aplicacion = create_app(
        features=AppFeatures(auth_context=True, csrf=True, health=False),
        routers=[build_identity_router()],
    )

    @aplicacion.get("/protegida")
    async def protegida(auth: AuthContext = Depends(provide_auth)) -> dict[str, str]:
        return {"actor": str(auth.actor_id), "transport": auth.transport}

    @aplicacion.get("/publica")
    async def publica() -> dict[str, bool]:
        return {"ok": True, "hay_contexto": current_auth() is not None}

    @aplicacion.get("/con-scope", dependencies=[Depends(require_scopes("dinero.mover"))])
    async def con_scope() -> dict[str, bool]:
        return {"ok": True}

    @aplicacion.get("/explota")
    async def explota(auth: AuthContext = Depends(provide_auth)) -> None:
        raise RuntimeError("el endpoint falló con contexto activo")

    return aplicacion


@pytest.fixture
def client(app):
    return TestClient(app, raise_server_exceptions=False)


def _alta(client: TestClient) -> None:
    """Crea la cuenta y verifica el mail, dejándola lista para el sign-in."""
    r = client.post("/auth/sign-up", json={"email": MAIL, "password": PASS})
    assert r.status_code == 201, r.text
    codigo = r.json()["verification_code"]
    r = client.post("/auth/verify-email", json={"email": MAIL, "code": codigo})
    assert r.status_code == 200, r.text


def _sign_in_cookie(client: TestClient):
    return client.post(
        "/auth/sign-in",
        json={"email": MAIL, "password": PASS},
        headers={"Origin": ORIGEN},
    )


def _sign_in_bearer(client: TestClient):
    return client.post(
        "/auth/sign-in",
        json={"email": MAIL, "password": PASS},
        headers={TRANSPORT_HEADER: "bearer"},
    )


# ── 1. Un endpoint, dos transportes ───────────────────────────────────────────
def test_el_cliente_cookie_no_recibe_tokens_en_el_cuerpo(client, contenedor):
    """
    Un cliente web no tiene dónde guardarlos que sea mejor que la cookie, así que devolverlos
    sólo agrega una copia que puede terminar en `localStorage` — lo que `HttpOnly` evita.
    """
    _alta(client)
    r = _sign_in_cookie(client)

    assert r.status_code == 200, r.text
    cuerpo = r.json()
    assert "access_token" not in cuerpo
    assert "refresh_token" not in cuerpo
    assert cuerpo["session_id"]
    assert "set-cookie" in r.headers


def test_el_cliente_bearer_recibe_los_tokens_y_ninguna_cookie(client, contenedor):
    """Asimetría deliberada: un cliente nativo no tiene cookies y tiene que guardarlos él."""
    _alta(client)
    r = _sign_in_bearer(client)

    assert r.status_code == 200, r.text
    cuerpo = r.json()
    assert cuerpo["access_token"]
    assert cuerpo["refresh_token"]
    assert "set-cookie" not in {k.lower() for k in r.headers}


def test_la_respuesta_declara_vary(client, contenedor):
    """
    Sin `Vary`, un cache compartido puede servirle a un usuario la respuesta de otro.
    """
    _alta(client)

    assert "Cookie" in _sign_in_cookie(client).headers.get("Vary", "")

    # Cliente nuevo: el de arriba ya tiene cookie de sesión, así que su próximo POST exige
    # CSRF — que es exactamente lo que el middleware tiene que hacer.
    limpio = TestClient(client.app, raise_server_exceptions=False)
    assert "Authorization" in _sign_in_bearer(limpio).headers.get("Vary", "")


def test_el_header_de_transporte_manda_sobre_la_cookie(client, contenedor):
    """
    Una webview nativa dentro de una sesión web manda las dos cosas; el header es la señal
    intencional y tiene que ganar.
    """
    _alta(client)
    _sign_in_cookie(client)  # el cliente ya tiene cookies

    # Con cookie de sesión presente, el POST necesita el double-submit: el middleware de CSRF
    # corre igual, y sólo después el router mira el transporte.
    r = client.post(
        "/auth/sign-in",
        json={"email": MAIL, "password": PASS},
        headers={TRANSPORT_HEADER: "bearer", **_csrf_headers(client)},
    )

    assert r.status_code == 200, r.text
    assert r.json()["access_token"]


# ── 2. Los atributos de la cookie ─────────────────────────────────────────────
def test_los_atributos_de_la_cookie_son_los_seguros():
    """
    Aserteados literalmente sobre el header, no sobre la config: lo que protege es lo que el
    navegador recibe.

    `__Host-` es lo que impide que un subdominio comprometido **escriba** la cookie de sesión;
    `HttpOnly` es lo que impide que un XSS la **lea**. Son dos ataques distintos.
    """
    _configurar(secure_cookies=True, verified=True)
    try:
        app = create_app(
            features=AppFeatures(auth_context=True, health=False),
            routers=[build_identity_router()],
        )
        with TestClient(app, base_url="https://testserver") as client:
            _alta(client)
            r = _sign_in_cookie(client)

        crudas = r.headers.get_list("set-cookie")
        acceso = next(c for c in crudas if "__Host-session" in c)

        assert "__Host-session=" in acceso
        assert "HttpOnly" in acceso
        assert "Secure" in acceso
        assert "samesite=lax" in acceso.lower()
        assert "Path=/" in acceso
        assert "Domain=" not in acceso, (
            "con Domain el navegador rechaza el prefijo __Host- entero"
        )
    finally:
        reset_identity()
        asyncio.run(dispose_engine())


def test_las_cookies_viven_lo_que_su_credencial(client, contenedor):
    """
    Cada cookie con el `max_age` de lo que representa, y ninguno con el del access token.

    Dos defectos en el mismo bloque de código:

    - La de **refresh** salía sin `max_age`, o sea como cookie de sesión: el navegador la
      descartaba al cerrarse y el usuario se deslogueaba, aunque `refresh_ttl` fueran 30 días.
    - La de **CSRF** salía con `max_age=tokens.expires_in`, que es la vida del access token
      (120 s). Pasados dos minutos de inactividad el navegador la descartaba y el
      `CsrfMiddleware` rechazaba con 403 el siguiente `POST` — `/auth/refresh` incluido, así
      que la sesión no se podía ni renovar.
    """
    _alta(client)
    r = _sign_in_cookie(client)
    crudas = r.headers.get_list("set-cookie")

    def _max_age(prefijo: str) -> int | None:
        cruda = next(c for c in crudas if c.startswith(prefijo))
        for parte in cruda.split(";"):
            clave, _, valor = parte.strip().partition("=")
            if clave.lower() == "max-age":
                return int(valor)
        return None

    # De la config vigente, no de números a mano: si alguien cambia un default, el test
    # tiene que seguir describiendo la regla y no el valor.
    vidas = contenedor.config.tokens
    acceso_ttl = int(vidas.access_ttl.total_seconds())
    refresco_ttl = int(vidas.refresh_ttl.total_seconds())

    assert _max_age("session=") == acceso_ttl, (
        "La cookie de acceso tiene que durar lo que el access token."
    )
    assert _max_age("refresh=") == refresco_ttl, (
        "La cookie de refresco salió sin max_age (cookie de sesión: muere al cerrar el "
        "navegador) o con el del access token."
    )
    assert _max_age("csrf=") == refresco_ttl, (
        "La cookie de CSRF tiene que durar lo que la sesión. Con el max_age del access "
        "token vence a los dos minutos y el double-submit rechaza hasta el refresh."
    )


def test_la_cookie_de_csrf_es_legible_por_el_cliente(client, contenedor):
    """
    **No** es `HttpOnly`, y tiene que no serlo: el cliente la lee para devolverla en el
    header. Que sea legible es justamente lo que obliga a que su valor sea derivado del `sid`
    y no aleatorio.
    """
    _alta(client)
    r = _sign_in_cookie(client)

    csrf = next(c for c in r.headers.get_list("set-cookie") if c.startswith("csrf="))

    assert "HttpOnly" not in csrf


def test_el_valor_de_csrf_es_derivado_del_sid(client, contenedor):
    """
    Si fuera aleatorio, un subdominio comprometido podría escribir la cookie de CSRF y mandar
    el mismo valor en el header, pasando el double-submit con un valor que eligió él.
    """
    _alta(client)
    r = _sign_in_cookie(client)
    sid = r.json()["session_id"]

    assert client.cookies.get("csrf") == derive_csrf_token(sid, CLAVE)


# ── 2b. El token CSRF sin depender de la cookie legible ───────────────────────
#
# Con la SPA en otro origen que la API (`app.ejemplo.com` → `api.ejemplo.com`), la cookie de
# CSRF es del host de la API y `document.cookie` de la página **no la ve**: el cliente no puede
# hacer el double-submit y toda escritura con cookie responde 403 — sin ningún error que apunte
# a la causa. El servidor entrega el mismo valor por otros dos caminos que sí se pueden leer
# cuando el CORS lo permite: la cabecera de las respuestas que emiten la cookie, y
# `GET /auth/csrf` para recuperarlo al abrir la página con una sesión que ya existe.
def test_el_sign_in_por_cookie_entrega_el_token_csrf_tambien_en_una_cabecera(client, contenedor):
    _alta(client)
    r = _sign_in_cookie(client)
    sid = r.json()["session_id"]

    assert r.headers[CSRF_HEADER] == derive_csrf_token(sid, CLAVE)
    assert r.headers[CSRF_HEADER] == client.cookies.get("csrf")


def test_el_sign_in_bearer_no_lleva_el_token_csrf(client, contenedor):
    """Un cliente Bearer adjunta su token a propósito: no hace CSRF y no tiene qué guardar."""
    _alta(client)
    r = _sign_in_bearer(client)

    assert CSRF_HEADER not in r.headers


def test_el_refresh_por_cookie_tambien_entrega_el_token_csrf(client, contenedor):
    _alta(client)
    _sign_in_cookie(client)

    r = client.post("/auth/refresh", headers=_csrf_headers(client))

    assert r.status_code == 200, r.text
    assert r.headers[CSRF_HEADER] == client.cookies.get("csrf")


def test_auth_csrf_devuelve_el_valor_derivado_de_la_sesion(client, contenedor):
    _alta(client)
    r = _sign_in_cookie(client)
    sid = r.json()["session_id"]

    r = client.get("/auth/csrf")

    assert r.status_code == 200, r.text
    assert r.json() == {"csrf_token": derive_csrf_token(sid, CLAVE)}
    assert r.json()["csrf_token"] == client.cookies.get("csrf")


def test_auth_csrf_no_se_cachea(client, contenedor):
    """El valor es de la sesión: una caché compartida no puede guardarlo."""
    _alta(client)
    _sign_in_cookie(client)

    assert client.get("/auth/csrf").headers["cache-control"] == "no-store"


def test_el_token_de_auth_csrf_sirve_para_escribir_sin_leer_la_cookie(client, contenedor):
    """El flujo de una SPA cross-origin: pide el token y lo manda, sin tocar `document.cookie`."""
    _alta(client)
    _sign_in_cookie(client)
    token = client.get("/auth/csrf").json()["csrf_token"]

    r = client.post("/auth/sign-out", headers={"Origin": ORIGEN, CSRF_HEADER: token})

    assert r.status_code == 200, r.text


def test_auth_csrf_sin_sesion_da_401(client, contenedor):
    r = client.get("/auth/csrf")

    assert r.status_code == 401
    assert "WWW-Authenticate" in r.headers


def test_auth_csrf_por_bearer_da_401(client, contenedor):
    """Un cliente Bearer no hace CSRF: pedirlo es un error de uso y no devuelve nada."""
    _alta(client)
    token = _sign_in_bearer(client).json()["access_token"]

    r = client.get(
        "/auth/csrf",
        headers={"Authorization": f"Bearer {token}", TRANSPORT_HEADER: "bearer"},
    )

    assert r.status_code == 401


def _app_con_csrf() -> TestClient:
    """Una app con CSRF y los routers de Darwin, sin CORS: sólo interesa la forma de la respuesta."""
    return TestClient(
        create_app(
            features=AppFeatures(auth_context=True, csrf=True, health=False),
            routers=[build_identity_router()],
        ),
        raise_server_exceptions=False,
    )


def _app_con_cors(monkeypatch, **features):
    config = ServerConfig(allow_origins=[ORIGEN], allow_credentials=True)
    monkeypatch.setattr("hexcore.infrastructure.api.app._config", lambda: config)
    return TestClient(
        create_app(
            features=AppFeatures(auth_context=True, health=False, **features),
            routers=[build_identity_router()],
        ),
        raise_server_exceptions=False,
    )


def test_con_csrf_prendido_el_cors_expone_la_cabecera_del_token(contenedor, monkeypatch):
    """Sin `Access-Control-Expose-Headers` el JS de otro origen no puede leerla."""
    client = _app_con_cors(monkeypatch, csrf=True)
    _alta(client)

    r = _sign_in_cookie(client)

    assert "x-csrf-token" in r.headers["access-control-expose-headers"].lower()


def test_sin_csrf_el_cors_no_expone_nada_de_mas(contenedor, monkeypatch):
    client = _app_con_cors(monkeypatch, csrf=False)
    _alta(client)

    r = _sign_in_cookie(client)

    assert "access-control-expose-headers" not in r.headers


def test_la_cabecera_del_token_no_se_duplica_si_ya_estaba_declarada(contenedor, monkeypatch):
    config = ServerConfig(
        allow_origins=[ORIGEN], allow_credentials=True, cors_expose_headers=["x-csrf-token"]
    )
    monkeypatch.setattr("hexcore.infrastructure.api.app._config", lambda: config)
    client = TestClient(
        create_app(
            features=AppFeatures(auth_context=True, csrf=True, health=False),
            routers=[build_identity_router()],
        ),
        raise_server_exceptions=False,
    )
    _alta(client)

    r = _sign_in_cookie(client)

    expuestas = [h.strip().lower() for h in r.headers["access-control-expose-headers"].split(",")]
    assert expuestas.count("x-csrf-token") == 1


def test_el_sign_out_no_lleva_el_token_csrf(client, contenedor):
    """El sign-out **borra** la cookie: repetir el valor en la cabecera daría un token de una sesión muerta."""
    _alta(client)
    _sign_in_cookie(client)

    r = client.post("/auth/sign-out", headers=_csrf_headers(client))

    assert r.status_code == 200, r.text
    assert CSRF_HEADER not in r.headers


def test_con_expose_csrf_header_apagado_la_cookie_sigue_pero_la_cabecera_no(
    contenedor_sin_cabecera_csrf,
):
    """El flag sólo quita la cabecera: la cookie y el chequeo de double-submit no cambian."""
    client = _app_con_csrf()
    _alta(client)

    r = _sign_in_cookie(client)

    assert CSRF_HEADER not in r.headers
    assert client.cookies.get("csrf") == derive_csrf_token(r.json()["session_id"], CLAVE)


def test_con_expose_csrf_header_apagado_el_refresh_tampoco_lleva_la_cabecera(
    contenedor_sin_cabecera_csrf,
):
    client = _app_con_csrf()
    _alta(client)
    _sign_in_cookie(client)

    r = client.post("/auth/refresh", headers=_csrf_headers(client))

    assert r.status_code == 200, r.text
    assert CSRF_HEADER not in r.headers


def test_con_expose_csrf_header_apagado_el_cors_no_la_expone(
    contenedor_sin_cabecera_csrf, monkeypatch
):
    """Exponer una cabecera que el servidor no emite sólo ensancharía el CORS sin motivo."""
    client = _app_con_cors(monkeypatch, csrf=True)
    _alta(client)

    r = _sign_in_cookie(client)

    assert "access-control-expose-headers" not in r.headers


def test_con_expose_csrf_header_apagado_get_auth_csrf_sigue_dando_el_token(
    contenedor_sin_cabecera_csrf,
):
    """Apagar la cabecera no deja sin salida al cliente: `GET /auth/csrf` es el camino de respaldo."""
    client = _app_con_csrf()
    _alta(client)
    sid = _sign_in_cookie(client).json()["session_id"]

    r = client.get("/auth/csrf")

    assert r.status_code == 200, r.text
    assert r.json() == {"csrf_token": derive_csrf_token(sid, CLAVE)}


def test_el_flag_de_server_config_darwin_gana_sobre_el_contenedor(contenedor, monkeypatch):
    """`create_app` corre antes que `configure_identity`: ahí el flag sale de `ServerConfig.darwin`."""
    config = ServerConfig(
        allow_origins=[ORIGEN],
        allow_credentials=True,
        darwin=IdentityConfig(secret_key=CLAVE, expose_csrf_header=False),
    )
    monkeypatch.setattr("hexcore.infrastructure.api.app._config", lambda: config)
    client = TestClient(
        create_app(
            features=AppFeatures(auth_context=True, csrf=True, health=False),
            routers=[build_identity_router()],
        ),
        raise_server_exceptions=False,
    )
    _alta(client)

    r = _sign_in_cookie(client)

    assert "access-control-expose-headers" not in r.headers


# ── 3. El token va atado a su transporte ──────────────────────────────────────
def test_una_cookie_replayeada_como_bearer_se_rechaza(client, contenedor):
    """
    **El ataque de confusión de transporte.** Un token de cookie presentado como Bearer
    esquivaría `SameSite` y el chequeo anti-CSRF por completo. El `aud` lo ata.
    """
    _alta(client)
    _sign_in_cookie(client)
    de_cookie = client.cookies.get("session")
    assert de_cookie

    limpio = TestClient(client.app, raise_server_exceptions=False)
    r = limpio.get("/protegida", headers={"Authorization": f"Bearer {de_cookie}"})

    assert r.status_code == 401


def test_un_bearer_puesto_como_cookie_se_rechaza(client, contenedor):
    """El mismo ataque en el otro sentido."""
    _alta(client)
    token = _sign_in_bearer(client).json()["access_token"]

    limpio = TestClient(client.app, raise_server_exceptions=False)
    limpio.cookies.set("session", token)
    r = limpio.get("/protegida")

    assert r.status_code == 401


def test_cada_transporte_funciona_con_su_propio_token(client, contenedor):
    _alta(client)

    _sign_in_cookie(client)
    assert client.get("/protegida").json()["transport"] == "cookie"

    limpio = TestClient(client.app, raise_server_exceptions=False)
    token = _sign_in_bearer(limpio).json()["access_token"]
    otro = TestClient(client.app, raise_server_exceptions=False)
    r = otro.get("/protegida", headers={"Authorization": f"Bearer {token}"})
    assert r.json()["transport"] == "bearer"


# ── 4. CSRF ───────────────────────────────────────────────────────────────────
def _csrf_headers(client: TestClient) -> dict[str, str]:
    return {"Origin": ORIGEN, CSRF_HEADER: client.cookies.get("csrf") or ""}


def test_un_post_cross_origin_con_cookie_valida_se_rechaza(client, contenedor):
    """El ataque que `SameSite` solo no cubre: un subdominio adyacente es same-site."""
    _alta(client)
    _sign_in_cookie(client)

    r = client.post(
        "/auth/sign-out",
        headers={"Origin": "https://evil.test", CSRF_HEADER: client.cookies.get("csrf") or ""},
    )

    assert r.status_code == 403


def test_un_post_del_origen_declarado_con_double_submit_pasa(client, contenedor):
    _alta(client)
    _sign_in_cookie(client)

    r = client.post("/auth/sign-out", headers=_csrf_headers(client))

    assert r.status_code == 200, r.text


def test_un_post_sin_el_header_de_csrf_se_rechaza(client, contenedor):
    _alta(client)
    _sign_in_cookie(client)

    r = client.post("/auth/sign-out", headers={"Origin": ORIGEN})

    assert r.status_code == 403


def test_un_valor_de_csrf_forjado_se_rechaza(client, contenedor):
    """
    Lo que un subdominio comprometido podría escribir: un valor que él eligió. No verifica,
    porque el esperado es el HMAC del `sid`.
    """
    _alta(client)
    _sign_in_cookie(client)

    r = client.post(
        "/auth/sign-out",
        headers={"Origin": ORIGEN, CSRF_HEADER: "valor-inventado-por-el-atacante"},
    )

    assert r.status_code == 403


def test_el_403_de_csrf_lleva_las_cabeceras_de_cors(contenedor, monkeypatch):
    """
    Una SPA en otro origen tiene que poder **leer** el 403 del CSRF: sin
    `Access-Control-Allow-Origin` el navegador lo convierte en un error de red opaco, y la
    app no puede saber que hay que pedir un token nuevo. Pasaba porque `create_app` registraba
    el CORS *por dentro* del CSRF.
    """
    config = ServerConfig(allow_origins=[ORIGEN], allow_credentials=True)
    monkeypatch.setattr("hexcore.infrastructure.api.app._config", lambda: config)
    aplicacion = create_app(
        features=AppFeatures(auth_context=True, csrf=True, health=False),
        routers=[build_identity_router()],
    )
    client = TestClient(aplicacion, raise_server_exceptions=False)
    _alta(client)
    _sign_in_cookie(client)

    r = client.post("/auth/sign-out", headers={"Origin": ORIGEN})

    assert r.status_code == 403
    assert r.json()["error"] == "CsrfValidationError"
    assert r.headers["access-control-allow-origin"] == ORIGEN
    assert r.headers["access-control-allow-credentials"] == "true"
    assert r.headers["X-Request-ID"]  # el request-id sigue envolviéndolo todo


@pytest.fixture
def contenedor_con_predicado():
    """Como `contenedor`, pero con `trusted_origin_predicate` para un tenant dinámico
    (`https://{sub}.tenant.test`) — el caso que `trusted_origins` (tupla fija) no cubre."""
    yield _configurar(
        verified=True,
        trusted_origin_predicate=lambda origen: origen.endswith(".tenant.test"),
    )
    reset_identity()
    asyncio.run(dispose_engine())


@pytest.fixture
def app_con_predicado(contenedor_con_predicado):
    return create_app(
        features=AppFeatures(auth_context=True, csrf=True, health=False),
        routers=[build_identity_router()],
    )


@pytest.fixture
def client_con_predicado(app_con_predicado):
    return TestClient(app_con_predicado, raise_server_exceptions=False)


def test_un_post_de_un_origen_aceptado_por_el_predicado_pasa(
    client_con_predicado, contenedor_con_predicado
):
    _alta(client_con_predicado)
    client_con_predicado.post(
        "/auth/sign-in", json={"email": MAIL, "password": PASS}, headers={"Origin": ORIGEN}
    )

    origen_dinamico = "https://a.tenant.test"
    r = client_con_predicado.post(
        "/auth/sign-out",
        headers={
            "Origin": origen_dinamico,
            CSRF_HEADER: client_con_predicado.cookies.get("csrf") or "",
        },
    )

    assert r.status_code == 200, r.text


def test_un_post_de_un_origen_que_el_predicado_rechaza_sigue_403(
    client_con_predicado, contenedor_con_predicado
):
    _alta(client_con_predicado)
    client_con_predicado.post(
        "/auth/sign-in", json={"email": MAIL, "password": PASS}, headers={"Origin": ORIGEN}
    )

    r = client_con_predicado.post(
        "/auth/sign-out",
        headers={
            "Origin": "https://evil.test",
            CSRF_HEADER: client_con_predicado.cookies.get("csrf") or "",
        },
    )

    assert r.status_code == 403


def test_un_predicado_que_lanza_se_trata_como_no_confiable(contenedor):
    """El mismo criterio que un `AuthorizationProvider` que revienta: nunca decide "confío"."""
    from starlette.requests import Request

    from hexcore.darwin.infrastructure.api.middlewares import CsrfMiddleware
    from hexcore.darwin.domain.exceptions import CsrfValidationError

    def _predicado_roto(origen: str) -> bool:
        raise RuntimeError("boom")

    config = contenedor.config.model_copy(
        update={"trusted_origin_predicate": _predicado_roto}
    )
    request = Request(
        {
            "type": "http",
            "method": "POST",
            "path": "/x",
            "headers": [
                (b"origin", b"https://cualquiera.test"),
                (b"x-csrf-token", b"t"),
                (b"cookie", b"__Host-csrf=t"),
            ],
        }
    )

    middleware = CsrfMiddleware(app=object())
    with pytest.raises(CsrfValidationError):
        middleware._verificar(request, config)


def test_un_get_esta_exento_de_csrf(client, contenedor):
    """`GET` no cambia estado. Exigirle el header rompería toda navegación normal."""
    _alta(client)
    _sign_in_cookie(client)

    assert client.get("/protegida", headers={"Origin": "https://evil.test"}).status_code == 200


def test_el_csrf_no_aplica_al_transporte_bearer(client, contenedor):
    """
    Un cliente Bearer adjunta el token a propósito en cada petición, así que un origen ajeno
    no puede provocar una petición autenticada. Exigirle CSRF sería un chequeo que nunca se
    dispara y que rompe a los clientes nativos.
    """
    _alta(client)
    token = _sign_in_bearer(client).json()["access_token"]

    limpio = TestClient(client.app, raise_server_exceptions=False)
    r = limpio.post("/auth/sign-out", headers={"Authorization": f"Bearer {token}"})

    assert r.status_code == 200, r.text


def test_un_post_anonimo_no_pide_csrf(client, contenedor):
    """
    Sin cookie de sesión no hay nada que un origen ajeno pueda aprovechar. Exigirlo rompería
    el propio sign-in, que es un POST anónimo.
    """
    r = client.post(
        "/auth/sign-in",
        json={"email": "nadie@test.com", "password": "x"},
        headers={"Origin": "https://cualquiera.test"},
    )

    assert r.status_code == 401  # rechazado por credenciales, no por CSRF


# ── 5. 401 con WWW-Authenticate ───────────────────────────────────────────────
def test_un_401_lleva_www_authenticate(client, contenedor):
    """RFC 6750 §3. Sólo es posible por el `headers_for` que la Fase 0 agregó."""
    r = client.get("/protegida")

    assert r.status_code == 401
    assert "Bearer" in r.headers.get("WWW-Authenticate", "")


def test_un_403_no_lleva_www_authenticate(client, contenedor):
    """
    El header describe **cómo autenticarse**, así que en un 403 —ya sabemos quién sos— no
    tiene sentido y confundiría al cliente para que reintente el login.
    """
    _alta(client)
    _sign_in_cookie(client)

    r = client.get("/con-scope")

    assert r.status_code == 403
    assert "WWW-Authenticate" not in r.headers


def test_el_cuerpo_del_error_conserva_la_forma_del_framework(client, contenedor):
    r = client.get("/protegida")

    cuerpo = r.json()
    assert cuerpo["error"] == "UnauthenticatedError"
    assert "detail" in cuerpo


def test_el_mapa_de_darwin_se_mergea_solo_con_auth_context(contenedor):
    """
    `IDENTITY_EXCEPTION_STATUS_MAP` **no** está en `DEFAULT_EXCEPTION_STATUS_MAP`: importar
    las excepciones de Darwin en tiempo de import de la capa `api` la acoplaría al módulo y
    rompería el contrato de dependencias opcionales.
    """
    from hexcore.darwin import UnauthenticatedError

    sin_auth = create_app(features=AppFeatures(auth_context=False, health=False))

    @sin_auth.get("/x")
    async def x() -> None:
        raise UnauthenticatedError("sin mapear")

    r = TestClient(sin_auth, raise_server_exceptions=False).get("/x")

    # Sin el feature, la excepción no está mapeada: sale como 500, no como 401.
    assert r.status_code == 500


# ── 6. Fijación de sesión ─────────────────────────────────────────────────────
def test_el_token_cambia_en_cada_sign_in(client, contenedor):
    _alta(client)
    primero = _sign_in_bearer(client).json()["access_token"]
    segundo = _sign_in_bearer(client).json()["access_token"]

    assert primero != segundo


def test_el_refresh_rota_el_token(client, contenedor):
    _alta(client)
    par = _sign_in_bearer(client).json()

    r = client.post(
        "/auth/refresh",
        headers={
            TRANSPORT_HEADER: "bearer",
            "X-Refresh-Token": par["refresh_token"],
        },
    )

    assert r.status_code == 200, r.text
    assert r.json()["access_token"] != par["access_token"]


def test_el_refresh_con_kid_desconocido_da_401_no_500(client, contenedor):
    """
    Regresión de incidente: un `kid` que el almacén no reconoce tiene que traducirse a un 401
    de `TokenMalformedError` vía `IDENTITY_EXCEPTION_STATUS_MAP`, no reventar como 500 —
    `UnknownKeyError` hereda de `TokenMalformedError` para eso.
    """
    _alta(client)
    par = _sign_in_bearer(client).json()
    _cabecera, payload, firma = par["refresh_token"].split(".")
    cabecera_forjada = base64.urlsafe_b64encode(
        json.dumps({"alg": "Ed25519", "kid": "3u0X2GDLJR_3abGs"}).encode()
    ).rstrip(b"=").decode()

    r = client.post(
        "/auth/refresh",
        headers={
            TRANSPORT_HEADER: "bearer",
            "X-Refresh-Token": f"{cabecera_forjada}.{payload}.{firma}",
        },
    )

    assert r.status_code == 401, r.text


def test_el_refresh_con_kid_retirado_da_401_no_500(client, contenedor):
    """Mismo contrato que arriba, pero para una clave que existió y ya fue retirada."""
    _alta(client)
    par = _sign_in_bearer(client).json()

    asyncio.run(contenedor.key_store().retire("k1"))

    r = client.post(
        "/auth/refresh",
        headers={TRANSPORT_HEADER: "bearer", "X-Refresh-Token": par["refresh_token"]},
    )

    assert r.status_code == 401, r.text


def test_el_sign_out_borra_las_cookies_y_revoca(client, contenedor):
    """
    Las dos cosas: borrar la cookie sin revocar deja el token vivo para quien lo copió, y
    revocar sin borrar la cookie le deja al navegador una credencial muerta.
    """
    _alta(client)
    _sign_in_cookie(client)
    assert client.get("/protegida").status_code == 200

    r = client.post("/auth/sign-out", headers=_csrf_headers(client))

    assert r.status_code == 200
    assert not client.cookies.get("session")
    assert client.get("/protegida").status_code == 401


def test_sign_out_everywhere_revoca_todas(client, contenedor):
    _alta(client)
    bearer = _sign_in_bearer(client).json()
    _sign_in_cookie(client)

    r = client.post("/auth/sign-out-everywhere", headers=_csrf_headers(client))
    assert r.status_code == 200, r.text
    assert r.json()["revoked"] >= 1

    otro = TestClient(client.app, raise_server_exceptions=False)
    caido = otro.get(
        "/protegida", headers={"Authorization": f"Bearer {bearer['access_token']}"}
    )
    assert caido.status_code == 401


# ── 7. El ContextVar ──────────────────────────────────────────────────────────
def test_una_ruta_publica_ve_el_contexto_si_hay_sesion(client, contenedor):
    """
    La doble publicación: el endpoint puede leer `current_auth()` sin declarar dependencias.
    """
    _alta(client)
    assert client.get("/publica").json()["hay_contexto"] is False

    _sign_in_cookie(client)
    assert client.get("/publica").json()["hay_contexto"] is True


def test_el_contexto_se_limpia_aunque_el_endpoint_lance(client, contenedor):
    """
    El `reset` va en un `finally`: sin eso, un endpoint que falla deja el contexto colgado
    para la corutina siguiente que reuse el mismo task — filtrado de identidad entre requests.
    """
    _alta(client)
    _sign_in_cookie(client)

    assert client.get("/explota").status_code == 500
    assert current_auth() is None


def test_una_credencial_invalida_deja_el_request_anonimo(client, contenedor):
    """
    El middleware no rechaza: publica `None` y deja pasar. Rechazar ahí le daría 401 a las
    rutas públicas de un cliente cuyo token acaba de vencer — incluida la de refresh.
    """
    limpio = TestClient(client.app, raise_server_exceptions=False)
    limpio.cookies.set("session", "esto-no-es-un-token")

    assert limpio.get("/publica").status_code == 200
    assert limpio.get("/publica").json()["hay_contexto"] is False
    assert limpio.get("/protegida").status_code == 401


# ── El router ─────────────────────────────────────────────────────────────────
def test_me_devuelve_actor_y_subject(client, contenedor):
    """
    Los dos ids incluso acá: un operador que impersona tiene que ver en su propia UI que está
    dentro de la cuenta de otro.
    """
    _alta(client)
    _sign_in_cookie(client)

    cuerpo = client.get("/auth/me").json()

    assert cuerpo["actor_id"] == cuerpo["subject_id"]
    assert cuerpo["impersonating"] is False
    assert cuerpo["email"] == MAIL


def test_sessions_no_expone_el_hash_del_token(client, contenedor):
    """
    Publicar el hash de una credencial no aporta nada y sí le da a un atacante con acceso de
    lectura el índice por el que buscar.
    """
    _alta(client)
    _sign_in_cookie(client)

    sesiones = client.get("/auth/sessions").json()

    assert len(sesiones) == 1
    assert "token_hash" not in sesiones[0]
    assert sesiones[0]["current"] is True


def test_sessions_lista_una_sola_por_sign_in_con_el_id_del_token(client, contenedor):
    """Cada refresh deja una fila consumida; la pantalla lista sesiones, no filas."""
    _alta(client)
    sid = _sign_in_cookie(client).json()["session_id"]
    creada = client.get("/auth/sessions").json()[0]["created_at"]
    for _ in range(2):
        assert client.post("/auth/refresh", headers=_csrf_headers(client)).status_code == 200

    sesiones = client.get("/auth/sessions").json()

    assert [(s["session_id"], s["current"]) for s in sesiones] == [(sid, True)]
    assert sesiones[0]["created_at"] == creada, "es la del sign-in, no la de la rotación"


def test_sign_out_tras_un_refresh_cierra_todos_los_tokens_de_la_sesion(client, contenedor):
    _alta(client)
    primero = _sign_in_bearer(client).json()
    r = client.post(
        "/auth/refresh",
        headers={TRANSPORT_HEADER: "bearer", "X-Refresh-Token": primero["refresh_token"]},
    )
    segundo = r.json()
    assert segundo["session_id"] == primero["session_id"]

    def _bearer(par):
        return {TRANSPORT_HEADER: "bearer", "Authorization": f"Bearer {par['access_token']}"}

    assert client.post("/auth/sign-out", headers=_bearer(segundo)).status_code == 200

    for par in (primero, segundo):
        assert client.get("/auth/me", headers=_bearer(par)).status_code == 401
    r = client.post(
        "/auth/refresh",
        headers={TRANSPORT_HEADER: "bearer", "X-Refresh-Token": segundo["refresh_token"]},
    )
    assert r.status_code == 401


def test_el_refresh_sin_token_da_401(client, contenedor):
    r = client.post("/auth/refresh", headers={TRANSPORT_HEADER: "bearer"})

    assert r.status_code == 401
    assert "X-Refresh-Token" in r.json()["detail"]


def test_el_sign_in_esta_limitado_por_ip(client, contenedor):
    """
    Con el `rate_limit` corregido en la Fase 0: `client_ip_key` ya no confía en XFF y el
    conteo es atómico. Sin las dos cosas el límite era un no-op.
    """
    for _ in range(5):
        client.post("/auth/sign-in", json={"email": MAIL, "password": "mal"})

    r = client.post("/auth/sign-in", json={"email": MAIL, "password": "mal"})

    assert r.status_code == 429
    assert "Retry-After" in r.headers


def test_el_router_se_puede_montar_sin_sign_up(contenedor):
    """Para una app donde las cuentas las crea un administrador."""
    app = create_app(
        features=AppFeatures(auth_context=True, health=False),
        routers=[build_identity_router(include_sign_up=False)],
    )
    rutas = {r.path for r in app.routes}  # type: ignore[attr-defined]

    assert "/auth/sign-up" not in rutas
    assert "/auth/sign-in" in rutas


# ── Los features están apagados por defecto ───────────────────────────────────
def test_auth_context_y_csrf_estan_apagados_por_defecto():
    """
    Prenderlos en silencio cambiaría el comportamiento de toda app existente: `create_app()`
    empezaría a resolver credenciales y a exigir que Darwin esté configurado.
    """
    features = AppFeatures()

    assert features.auth_context is False
    assert features.csrf is False


def test_una_app_sin_el_feature_no_resuelve_credenciales(contenedor):
    app = create_app(features=AppFeatures(health=False))

    @app.get("/x")
    async def x() -> dict[str, bool]:
        return {"hay_contexto": current_auth() is not None}

    r = TestClient(app).get("/x")

    assert r.json()["hay_contexto"] is False


# ── 2c. CSRF y rotación de sesión (HC-01) ─────────────────────────────────────
#
# El token anti-CSRF es `HMAC(session_id)` y el `session_id` no cambia al refrescar, así que una
# petición firmada antes del refresh sigue pasando. Queda un caso de «token anterior»: el
# derivado del id de una **fila** de la familia, que es lo que tiene en la mano un cliente que
# obtuvo su token antes de que el `session_id` fuera estable. Para él sigue el `code` propio.
CODIGO_SESION_ANTERIOR = "CsrfTokenFromPreviousSession"
CODIGO_INVALIDO = "CsrfTokenInvalid"


def _escribir(client: TestClient, token: str | None):
    """Una escritura por cookie con el token dado en el header (o sin header si es `None`)."""
    headers = {"Origin": ORIGEN}
    if token is not None:
        headers[CSRF_HEADER] = token
    return client.post("/auth/sign-out", headers=headers)


def _csrf_de_una_fila(contenedor, session_id: str) -> str:
    """El token anti-CSRF derivado del id de la primera fila de la familia."""
    filas = asyncio.run(
        contenedor.sessions_repository().list_family_session_ids(UUID(session_id))
    )
    return derive_csrf_token(str(filas[-1]), CLAVE)


def test_el_csrf_no_cambia_al_refrescar(client, contenedor):
    _alta(client)
    entrada = _sign_in_cookie(client)
    anterior = entrada.headers[CSRF_HEADER]

    r = client.post("/auth/refresh", headers=_csrf_headers(client))

    assert r.status_code == 200, r.text
    assert r.json()["session_id"] == entrada.json()["session_id"]
    assert r.headers[CSRF_HEADER] == anterior
    r = _escribir(client, anterior)
    assert r.status_code == 200, r.text


def test_un_token_derivado_de_una_fila_de_la_familia_tiene_su_propio_code(client, contenedor):
    _alta(client)
    sid = _sign_in_cookie(client).json()["session_id"]
    de_la_fila = _csrf_de_una_fila(contenedor, sid)
    assert client.post("/auth/refresh", headers=_csrf_headers(client)).status_code == 200

    r = _escribir(client, de_la_fila)

    assert r.status_code == 403
    cuerpo = r.json()
    assert cuerpo["error"] == "CsrfValidationError"
    assert cuerpo["code"] == CODIGO_SESION_ANTERIOR
    assert "sesión anterior" in cuerpo["detail"]


def test_un_token_inventado_tiene_el_code_generico(client, contenedor):
    _alta(client)
    _sign_in_cookie(client)

    r = _escribir(client, "x" * 43)

    assert r.status_code == 403
    cuerpo = r.json()
    assert cuerpo["error"] == "CsrfValidationError"
    assert cuerpo["code"] == CODIGO_INVALIDO
    assert "sesión anterior" not in cuerpo["detail"]


def test_un_token_inventado_tras_un_refresh_sigue_siendo_generico(client, contenedor):
    """Que la sesión haya rotado no vuelve «de una sesión anterior» a cualquier valor."""
    _alta(client)
    _sign_in_cookie(client)
    assert client.post("/auth/refresh", headers=_csrf_headers(client)).status_code == 200

    r = _escribir(client, derive_csrf_token("00000000-0000-0000-0000-000000000000", CLAVE))

    assert r.status_code == 403
    assert r.json()["code"] == CODIGO_INVALIDO


def test_el_token_de_otra_cuenta_es_generico_no_de_sesion_anterior(client, contenedor):
    """Un token **válido** pero de otra familia no se reconoce como «de una sesión anterior»."""
    ajeno = TestClient(client.app, raise_server_exceptions=False)
    r = ajeno.post("/auth/sign-up", json={"email": "bea@test.com", "password": PASS})
    assert r.status_code == 201, r.text
    r = ajeno.post(
        "/auth/verify-email",
        json={"email": "bea@test.com", "code": r.json()["verification_code"]},
    )
    assert r.status_code == 200, r.text
    token_ajeno = ajeno.post(
        "/auth/sign-in",
        json={"email": "bea@test.com", "password": PASS},
        headers={"Origin": ORIGEN},
    ).headers[CSRF_HEADER]

    # El alta y el sign-in tienen un límite de 5 por IP que comparten las dos cuentas del test.
    from hexcore.config import LazyConfig
    from hexcore.infrastructure.cache.cache_backends.memory import MemoryCache

    LazyConfig.get_config().cache_backend = MemoryCache()

    _alta(client)
    entrada = _sign_in_cookie(client)
    assert entrada.status_code == 200, entrada.text
    r = _escribir(client, token_ajeno)

    assert r.status_code == 403
    assert r.json()["code"] == CODIGO_INVALIDO


def test_sin_el_header_el_rechazo_tiene_el_code_generico(client, contenedor):
    _alta(client)
    _sign_in_cookie(client)

    r = _escribir(client, None)

    assert r.status_code == 403
    assert r.json()["code"] == CODIGO_INVALIDO


def test_un_origen_ajeno_se_rechaza_sin_code(client, contenedor):
    """No es un problema del token: no hay nada que recuperar pidiendo otro."""
    _alta(client)
    _sign_in_cookie(client)

    r = client.post(
        "/auth/sign-out",
        headers={"Origin": "https://evil.test", CSRF_HEADER: client.cookies.get("csrf") or ""},
    )

    assert r.status_code == 403
    assert "code" not in r.json()


def test_un_repositorio_sin_listado_de_familia_cae_al_code_generico(client, contenedor):
    """Un backend propio que no implementa el puerto nuevo no pierde el 403, sólo el `code`."""
    _alta(client)
    sid = _sign_in_cookie(client).json()["session_id"]
    anterior = _csrf_de_una_fila(contenedor, sid)
    assert client.post("/auth/refresh", headers=_csrf_headers(client)).status_code == 200

    from hexcore.darwin.domain.ports import AbstractSessionRepository

    repo = contenedor.sessions_repository()
    original = type(repo).list_family_session_ids
    type(repo).list_family_session_ids = AbstractSessionRepository.list_family_session_ids
    try:
        r = _escribir(client, anterior)
    finally:
        type(repo).list_family_session_ids = original

    assert r.status_code == 403
    assert r.json()["code"] == CODIGO_INVALIDO


def test_si_la_clasificacion_falla_el_rechazo_sigue_siendo_un_403(client, contenedor):
    """La lectura de la base es accesoria: si revienta nunca se convierte en un 500."""
    _alta(client)
    sid = _sign_in_cookie(client).json()["session_id"]
    anterior = _csrf_de_una_fila(contenedor, sid)
    assert client.post("/auth/refresh", headers=_csrf_headers(client)).status_code == 200

    repo = contenedor.sessions_repository()
    original = type(repo).list_family_session_ids

    async def _explota(self, family_id, *, limit=100):
        raise RuntimeError("la base no responde")

    type(repo).list_family_session_ids = _explota
    try:
        r = _escribir(client, anterior)
    finally:
        type(repo).list_family_session_ids = original

    assert r.status_code == 403
    assert r.json()["code"] == CODIGO_INVALIDO


def test_el_token_vigente_sigue_pasando_tras_la_rotacion(client, contenedor):
    """La clasificación sólo corre al rechazar: el camino feliz no cambia."""
    _alta(client)
    _sign_in_cookie(client)
    assert client.post("/auth/refresh", headers=_csrf_headers(client)).status_code == 200

    r = _escribir(client, client.cookies.get("csrf"))

    assert r.status_code == 200, r.text
