"""
El servicio de `api_token`: crear, listar, revocar y autenticar.
"""
from __future__ import annotations

import logging
import secrets
import typing as t
from uuid import UUID

from hexcore.darwin.domain.context import AuthContext, SystemPrincipal
from hexcore.darwin.infrastructure.hashing import hash_token
from hexcore.darwin.plugins.api_token.domain import (
    OPERATOR_HEADER,
    TOKEN_PREFIX,
    AbstractApiTokenRepository,
    ApiToken,
    ApiTokenNotFoundError,
    InvalidApiTokenError,
    author_label,
    is_valid_name,
    is_valid_operator,
)
from hexcore.domain.identifiers import uuid_factory

if t.TYPE_CHECKING:
    from hexcore.darwin.domain.ports import AbstractClock

__all__ = ["ApiTokenService"]

logger = logging.getLogger("hexcore.darwin.api_token")


class ApiTokenService:
    """
    Los tokens de los sistemas externos.

    Uso::

        servicio = get_api_token_service()
        token, secreto = await servicio.create(
            name="Central", permissions=["contabilidad.ver"]
        )
        # `secreto` no se puede volver a obtener
    """

    def __init__(
        self,
        *,
        repository: AbstractApiTokenRepository,
        clock: "AbstractClock",
        permissions: frozenset[str],
    ) -> None:
        self._repository = repository
        self._clock = clock
        self._permissions = permissions

    async def create(
        self, *, name: str, permissions: t.Iterable[str]
    ) -> tuple[ApiToken, str]:
        """
        Crea un token y devuelve también su valor en claro, que no se guarda.

        El nombre se puede repetir: para cambiar un token se crea otro con el mismo nombre y se
        revoca el anterior, y quien lo usa sigue apareciendo igual.
        """
        if not is_valid_name(name):
            raise InvalidApiTokenError(
                "El nombre lleva de 1 a 64 letras, números, espacios, puntos o guiones, y "
                "empieza y termina con una letra o un número."
            )
        pedidos = frozenset(permissions)
        if not pedidos:
            raise InvalidApiTokenError("El token necesita al menos un permiso.")
        ajenos = pedidos - self._permissions
        if ajenos:
            raise InvalidApiTokenError(
                f"Un token no puede tener estos permisos: {', '.join(sorted(ajenos))}."
            )

        secreto = TOKEN_PREFIX + secrets.token_urlsafe(32)
        token = ApiToken(
            id=uuid_factory()(),
            name=name,
            token_hash=hash_token(secreto),
            permissions=pedidos,
            created_at=self._clock.now(),
        )
        await self._repository.add(token)
        return token, secreto

    async def list(self) -> t.Sequence[ApiToken]:
        return await self._repository.list_all()

    async def revoke(self, token_id: UUID) -> None:
        """Vale desde la petición siguiente: no hay cache en el medio."""
        if not await self._repository.revoke(token_id, at=self._clock.now()):
            raise ApiTokenNotFoundError("No hay un token activo con ese id.")

    async def authenticate(
        self, token: str, operator: str | None
    ) -> AuthContext[t.Any] | None:
        """
        El contexto de quien actúa con ese token, o `None` si la credencial no vale.

        El actor es un `SystemPrincipal` y no un `Principal`: no hay un usuario detrás, así que
        una ruta que lo necesite lo rechaza sola. Su `name` es el autor ya armado
        (``Indroic (Central)``), que es lo que la app guarda y muestra.

        Es un método aparte de la petición HTTP para que un WebSocket pueda usarlo en su saludo.
        """
        if not token.startswith(TOKEN_PREFIX):
            return None
        if operator is None or not is_valid_operator(operator):
            # Se avisa porque desde afuera es un 401 igual al de un token malo.
            logger.warning(
                "Petición con token de API y la cabecera %s ausente o inválida.",
                OPERATOR_HEADER,
            )
            return None
        encontrado = await self._repository.get_active_by_hash(hash_token(token))
        if encontrado is None:
            return None
        actor = SystemPrincipal(
            name=author_label(operator, encontrado.name),
            # Sacar un permiso de la lista del plugin se lo saca también a los tokens viejos.
            scopes=encontrado.permissions & self._permissions,
        )
        return AuthContext(actor=actor, subject=actor, transport="bearer")
