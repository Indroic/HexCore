"""
`api_token`: que un sistema externo llame a esta API con un token, sin ser un usuario.

Un token tiene un nombre y una lista exacta de permisos. El sistema externo manda además quién
de los suyos está actuando, y el actor de la petición queda como ``Indroic (Central)``: un
`SystemPrincipal`, no un usuario.

    Authorization: Bearer hxt_...
    X-Operator: Indroic

Los tokens no vencen; se revocan. Requiere `AppFeatures(auth_context=True)`.

Uso::

    from hexcore.darwin import PluginRegistry, configure_identity
    from hexcore.darwin.plugins.api_token import ApiTokenPlugin

    plugins = PluginRegistry([
        ApiTokenPlugin(permissions=["contabilidad.ver", "venta.crear"]),
    ])
    configure_identity(config, plugins=plugins)
    app = create_app(
        features=AppFeatures(auth_context=True),
        routers=[build_identity_router(), *plugins.routers()],
    )
"""
from __future__ import annotations

import threading
import typing as t

from hexcore.darwin.domain.plugins import DarwinPlugin
from hexcore.darwin.plugins.api_token.domain import (
    API_TOKEN_EXCEPTION_STATUS_MAP,
    MANAGE_PERMISSION,
    OPERATOR_HEADER,
    AbstractApiTokenRepository,
    ApiToken,
    ApiTokenNotFoundError,
    InvalidApiTokenError,
)

if t.TYPE_CHECKING:
    from hexcore.darwin.domain.authorization import AuthorizationProvider
    from hexcore.darwin.domain.context import AuthContext
    from hexcore.darwin.plugins.api_token.orms.sqlalchemy.models_mixins import (
        ApiTokenMixin as ApiTokenMixin,
    )
    from hexcore.darwin.plugins.api_token.service import ApiTokenService

__all__ = [
    "API_TOKEN_EXCEPTION_STATUS_MAP",
    "MANAGE_PERMISSION",
    "OPERATOR_HEADER",
    "AbstractApiTokenRepository",
    "ApiToken",
    "ApiTokenMixin",
    "ApiTokenNotFoundError",
    "ApiTokenPlugin",
    "InvalidApiTokenError",
    "get_api_token_service",
]


class ApiTokenPlugin(DarwinPlugin):
    """
    El plugin de tokens de API.

    Args:
        permissions: Los permisos que un token **puede** tener, con las claves de la app. Es una
            lista cerrada: un permiso nuevo de la app no le llega a ningún token hasta que
            alguien lo agregue acá. Sin comodines.
        repository: Un repositorio propio.
        include_router: Si aporta las rutas de gestión.
    """

    name = "api_token"
    contributed_tables = ("ApiTokenMixin",)

    def __init__(
        self,
        *,
        permissions: t.Iterable[str] = (),
        repository: AbstractApiTokenRepository | None = None,
        include_router: bool = True,
    ) -> None:
        self._permissions = frozenset(str(p) for p in permissions)
        for permiso in self._permissions:
            if "*" in permiso or permiso == MANAGE_PERMISSION:
                raise ValueError(
                    f"Un token de API no puede tener el permiso {permiso!r}: ni comodines ni "
                    f"{MANAGE_PERMISSION!r}."
                )
        self._repository = repository
        self._include_router = include_router
        self._lock = threading.RLock()
        self._service: "ApiTokenService | None" = None

    def service(self) -> "ApiTokenService":
        """El servicio, construido al primer uso: el plugin se declara antes que el contenedor."""
        with self._lock:
            if self._service is None:
                from hexcore.darwin.application.container import get_identity_container
                from hexcore.darwin.plugins.api_token.service import ApiTokenService

                self._service = ApiTokenService(
                    repository=self._repository or self._repositorio_por_defecto(),
                    clock=get_identity_container().clock(),
                    permissions=self._permissions,
                )
            return self._service

    @staticmethod
    def _repositorio_por_defecto() -> AbstractApiTokenRepository:
        from hexcore.darwin.plugins.storage import plugin_repositories

        return plugin_repositories("api_token").ApiTokenRepository()

    def reset(self) -> None:
        """Descarta el servicio cacheado. Para los tests, que reconfiguran el contenedor."""
        with self._lock:
            self._service = None

    async def authenticate_request(
        self, request: t.Any
    ) -> "AuthContext[t.Any] | None":
        esquema, _, token = request.headers.get("Authorization", "").partition(" ")
        if esquema.lower() != "bearer":
            return None
        return await self.service().authenticate(
            token.strip(), request.headers.get(OPERATOR_HEADER)
        )

    def authorization_providers(self) -> t.Sequence["AuthorizationProvider"]:
        from hexcore.darwin.plugins.api_token.provider import (
            ApiTokenAuthorizationProvider,
        )

        return (ApiTokenAuthorizationProvider(),)

    def tables(self) -> t.Mapping[str, type]:
        from hexcore.darwin.plugins.api_token.orms.sqlalchemy.models_mixins import (
            ApiTokenMixin,
        )

        return {"ApiTokenMixin": ApiTokenMixin}

    def exception_status_map(self) -> t.Mapping[type[Exception], int]:
        return API_TOKEN_EXCEPTION_STATUS_MAP

    def routers(self) -> t.Sequence[t.Any]:
        if not self._include_router:
            return ()
        from hexcore.darwin.plugins.api_token.router import build_api_token_router

        return [build_api_token_router(permissions=self._permissions)]


def get_api_token_service() -> "ApiTokenService":
    """El servicio del plugin registrado en este despliegue."""
    from hexcore.darwin.application.container import get_identity_container

    plugin = get_identity_container().plugins.get(ApiTokenPlugin.name)
    if not isinstance(plugin, ApiTokenPlugin):
        raise RuntimeError(
            "El plugin 'api_token' no está registrado en este despliegue.\n\n"
            "    from hexcore.darwin.plugins.api_token import ApiTokenPlugin\n\n"
            "    configure_identity(config, plugins=[ApiTokenPlugin(permissions=[...])])"
        )
    return plugin.service()


def __getattr__(name: str) -> t.Any:
    """`ApiTokenMixin` perezoso: importarlo arrastra sqlalchemy."""
    if name == "ApiTokenMixin":
        from hexcore.darwin.plugins.api_token.orms.sqlalchemy.models_mixins import (
            ApiTokenMixin,
        )

        return ApiTokenMixin
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
