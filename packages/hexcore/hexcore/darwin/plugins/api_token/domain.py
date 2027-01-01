"""
El dominio de `api_token`: la entidad, el puerto y los errores. Sin dependencias de terceros.
"""
from __future__ import annotations

import abc
import re
import typing as t
from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict

__all__ = [
    "API_TOKEN_EXCEPTION_STATUS_MAP",
    "MANAGE_PERMISSION",
    "OPERATOR_HEADER",
    "TOKEN_PREFIX",
    "AbstractApiTokenRepository",
    "ApiToken",
    "ApiTokenNotFoundError",
    "InvalidApiTokenError",
    "author_label",
]

#: Con qué empieza todo token. Deja distinguirlo de un access token sin ir a la base, y que un
#: escáner de secretos lo reconozca si termina en un repositorio.
TOKEN_PREFIX = "hxt_"

#: La cabecera con el nombre de usuario de quien actúa dentro del sistema externo.
OPERATOR_HEADER = "X-Operator"

#: El permiso que exigen las rutas de gestión. Ningún token lo puede tener.
MANAGE_PERMISSION = "api_token.manage"

_OPERADOR = re.compile(r"[A-Za-z0-9._-]{1,64}")
#: Sin paréntesis: el nombre va entre paréntesis en `author_label`.
_NOMBRE = re.compile(r"[^\W_](?:[\w .-]{0,62}[^\W_])?")


class InvalidApiTokenError(ValueError):
    """El nombre o los permisos pedidos para un token no valen."""


class ApiTokenNotFoundError(LookupError):
    """No hay un token activo con ese id."""


API_TOKEN_EXCEPTION_STATUS_MAP: dict[type[Exception], int] = {
    InvalidApiTokenError: 422,
    ApiTokenNotFoundError: 404,
}


class ApiToken(BaseModel):
    """Un token de un sistema externo. `token_hash` y no el token: se muestra una sola vez."""

    model_config = ConfigDict(frozen=True)

    id: UUID
    name: str
    token_hash: str
    permissions: frozenset[str]
    created_at: datetime
    revoked_at: datetime | None = None


class AbstractApiTokenRepository(abc.ABC):
    """El puerto de almacenamiento."""

    @abc.abstractmethod
    async def add(self, token: ApiToken) -> None: ...

    @abc.abstractmethod
    async def get_active_by_hash(self, token_hash: str) -> ApiToken | None: ...

    @abc.abstractmethod
    async def list_all(self) -> t.Sequence[ApiToken]:
        """Todos, también los revocados, del más nuevo al más viejo."""

    @abc.abstractmethod
    async def revoke(self, token_id: UUID, *, at: datetime) -> bool:
        """`False` si no existe o ya estaba revocado."""


def is_valid_operator(value: str) -> bool:
    return _OPERADOR.fullmatch(value) is not None


def is_valid_name(value: str) -> bool:
    return _NOMBRE.fullmatch(value) is not None


def author_label(operator: str, token_name: str) -> str:
    """Cómo se nombra a quien actuó: ``Indroic (Central)``."""
    return f"{operator} ({token_name})"
