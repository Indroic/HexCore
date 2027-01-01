"""
El mixin de `api_token`. **Importarlo no registra ninguna tabla.**

Uso, en el paquete ``models/`` del consumidor::

    from hexcore.darwin.plugins.api_token import ApiTokenMixin
    from hexcore.sql import Base

    class ApiToken(ApiTokenMixin, Base):
        __tablename__ = "darwin_api_token"
"""
from __future__ import annotations

import typing as t
from datetime import datetime
from uuid import UUID as PythonUUID

from sqlalchemy import JSON, DateTime, String, UniqueConstraint
from sqlalchemy.orm import Mapped, declared_attr, mapped_column

from hexcore.darwin.infrastructure.orms.sqlalchemy.models_mixins import TimestampMixin
from hexcore.domain.identifiers import uuid_factory

__all__ = ["DEFAULT_API_TOKEN_TABLE", "ApiTokenMixin"]

DEFAULT_API_TOKEN_TABLE = "darwin_api_token"


class ApiTokenMixin(TimestampMixin):
    """Columnas de un token. El nombre no es único: ver `ApiTokenService.create`."""

    __tablename__: t.ClassVar[str]

    id: Mapped[PythonUUID] = mapped_column(primary_key=True, default=uuid_factory())
    name: Mapped[str] = mapped_column(String(64), nullable=False)
    #: SHA-256 del token, nunca el token.
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    permissions: Mapped[list[str]] = mapped_column(JSON, nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    @declared_attr.directive
    def __table_args__(cls) -> tuple[t.Any, ...]:  # noqa: N805
        return (
            UniqueConstraint("token_hash", name=f"uq_{cls.__tablename__}_token_hash"),
        )
