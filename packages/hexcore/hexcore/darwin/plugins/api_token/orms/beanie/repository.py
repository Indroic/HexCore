"""`AbstractApiTokenRepository` sobre Beanie. Requiere `[darwin-beanie]`."""
from __future__ import annotations

import typing as t
from datetime import UTC, datetime
from uuid import UUID

import pymongo
from beanie import Document
from pydantic import Field
from pymongo import IndexModel

from hexcore.darwin.plugins.api_token.domain import AbstractApiTokenRepository, ApiToken

__all__ = [
    "PLUGIN_DOCUMENTS",
    "ApiTokenDocument",
    "ApiTokenRepository",
    "BeanieApiTokenRepository",
]


class ApiTokenDocument(Document):
    """Colección `darwin_api_token`."""

    entity_id: UUID
    name: str
    token_hash: str
    permissions: list[str]
    revoked_at: datetime | None = None
    created_at: datetime
    updated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))

    class Settings:
        name = "darwin_api_token"
        use_cache = False
        indexes = [
            IndexModel([("entity_id", pymongo.ASCENDING)], unique=True),
            IndexModel([("token_hash", pymongo.ASCENDING)], unique=True),
        ]


class BeanieApiTokenRepository(AbstractApiTokenRepository):
    _doc: t.Any

    def __init__(self, *, document: type | None = None) -> None:
        self._doc = document or ApiTokenDocument

    async def add(self, token: ApiToken) -> None:
        await self._doc(
            entity_id=token.id,
            name=token.name,
            token_hash=token.token_hash,
            permissions=sorted(token.permissions),
            created_at=token.created_at,
        ).insert()

    async def get_active_by_hash(self, token_hash: str) -> ApiToken | None:
        doc = await self._doc.find_one(
            self._doc.token_hash == token_hash,
            self._doc.revoked_at == None,  # noqa: E711
        )
        return _a_entidad(doc) if doc is not None else None

    async def list_all(self) -> t.Sequence[ApiToken]:
        docs = await self._doc.find_all().sort("-created_at").to_list()
        return [_a_entidad(doc) for doc in docs]

    async def revoke(self, token_id: UUID, *, at: datetime) -> bool:
        resultado = await self._doc.find_one(
            self._doc.entity_id == token_id,
            self._doc.revoked_at == None,  # noqa: E711
        ).update({"$set": {"revoked_at": at, "updated_at": datetime.now(UTC)}})
        return bool(getattr(resultado, "modified_count", 0))


def _a_entidad(doc: t.Any) -> ApiToken:
    from hexcore.darwin.infrastructure.orms.beanie.repositories import to_utc

    return ApiToken(
        id=doc.entity_id,
        name=doc.name,
        token_hash=doc.token_hash,
        permissions=frozenset(doc.permissions),
        created_at=to_utc(doc.created_at) or doc.created_at,
        revoked_at=to_utc(doc.revoked_at),
    )


#: Los nombres neutros que buscan `plugin_repositories` e `identity_documents`.
ApiTokenRepository = BeanieApiTokenRepository
PLUGIN_DOCUMENTS = (ApiTokenDocument,)
