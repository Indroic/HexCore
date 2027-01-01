"""El modelo concreto de `api_token`. **Importar este módulo SÍ registra la tabla.**"""
from __future__ import annotations

import typing as t

from hexcore.darwin.plugins.api_token.orms.sqlalchemy.models_mixins import (
    DEFAULT_API_TOKEN_TABLE,
    ApiTokenMixin,
)
from hexcore.infrastructure.repositories.orms.sqlalchemy import Base

__all__ = ["API_TOKEN_MODELS", "PLUGIN_MODELS", "ApiTokenModel", "create_api_token_tables"]


class ApiTokenModel(ApiTokenMixin, Base):
    """Tabla `darwin_api_token`."""

    __tablename__ = DEFAULT_API_TOKEN_TABLE


API_TOKEN_MODELS = (ApiTokenModel,)


async def create_api_token_tables(
    engine: t.Any = None, *, models: t.Sequence[type] | None = None
) -> None:
    """
    Crea la tabla si no existe. Para tests y desarrollo; **en producción usá Alembic**::

        op.create_table(
            "darwin_api_token",
            sa.Column("id", sa.Uuid(), nullable=False),
            sa.Column("name", sa.String(64), nullable=False),
            sa.Column("token_hash", sa.String(64), nullable=False),
            sa.Column("permissions", sa.JSON(), nullable=False),
            sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.PrimaryKeyConstraint("id", name="pk_darwin_api_token"),
            sa.UniqueConstraint("token_hash", name="uq_darwin_api_token_token_hash"),
        )
    """
    from hexcore.infrastructure.repositories.orms.sqlalchemy.session import get_engine

    objetivo: t.Sequence[t.Any] = models if models is not None else API_TOKEN_MODELS
    tablas: list[t.Any] = [modelo.__table__ for modelo in objetivo]
    async with (engine or get_engine()).begin() as connection:
        await connection.run_sync(Base.metadata.create_all, tables=tablas)


#: El nombre neutro que busca `ensure_identity_schema_loaded`.
PLUGIN_MODELS = API_TOKEN_MODELS
