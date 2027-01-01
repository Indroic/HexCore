"""
El router de `api_token`: lo que necesita la pantalla de gestión. Requiere `[api]`.

Todas las rutas exigen `api_token.manage`, que ningún token puede tener.
"""
# pyright: reportUnusedFunction=false
from __future__ import annotations

import typing as t
from datetime import datetime
from uuid import UUID

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from hexcore.darwin.plugins.api_token.domain import MANAGE_PERMISSION, ApiToken

__all__ = [
    "ApiTokenOut",
    "CreateApiTokenBody",
    "CreatedApiTokenOut",
    "build_api_token_router",
]


class CreateApiTokenBody(BaseModel):
    name: str
    permissions: list[str]


class ApiTokenOut(BaseModel):
    id: UUID
    name: str
    permissions: list[str]
    created_at: datetime
    revoked_at: datetime | None


class CreatedApiTokenOut(ApiTokenOut):
    #: El token en claro. Es la única respuesta que lo lleva.
    token: str


def build_api_token_router(
    *,
    permissions: t.Iterable[str],
    prefix: str = "/auth/api-tokens",
    tags: t.Sequence[str] = ("api-tokens",),
) -> APIRouter:
    """Construye el router. `permissions` es lo que la pantalla ofrece para elegir."""
    from hexcore.darwin.infrastructure.api.authorization import require_permission

    disponibles = sorted(permissions)
    router = APIRouter(
        prefix=prefix,
        tags=list(tags),
        dependencies=[Depends(require_permission(MANAGE_PERMISSION))],
    )

    @router.get("")
    async def listar_tokens() -> list[ApiTokenOut]:
        from hexcore.darwin.plugins.api_token import get_api_token_service

        return [ApiTokenOut(**_datos(x)) for x in await get_api_token_service().list()]

    @router.get("/permissions")
    async def permisos_disponibles() -> list[str]:
        return disponibles

    @router.post("", status_code=201)
    async def crear_token(payload: CreateApiTokenBody) -> CreatedApiTokenOut:
        from hexcore.darwin.plugins.api_token import get_api_token_service

        token, secreto = await get_api_token_service().create(
            name=payload.name, permissions=payload.permissions
        )
        return CreatedApiTokenOut(**_datos(token), token=secreto)

    @router.delete("/{token_id}", status_code=204, response_model=None)
    async def revocar_token(token_id: UUID) -> None:
        from hexcore.darwin.plugins.api_token import get_api_token_service

        await get_api_token_service().revoke(token_id)

    return router


def _datos(token: ApiToken) -> dict[str, t.Any]:
    return {
        "id": token.id,
        "name": token.name,
        "permissions": sorted(token.permissions),
        "created_at": token.created_at,
        "revoked_at": token.revoked_at,
    }
