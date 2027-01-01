"""`AbstractApiTokenRepository` sobre SQLAlchemy."""
from __future__ import annotations

import typing as t
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import select, update

from hexcore.darwin.plugins.api_token.domain import AbstractApiTokenRepository, ApiToken
from hexcore.infrastructure.repositories.orms.sqlalchemy.utils import filas_afectadas

__all__ = ["ApiTokenRepository", "SqlAlchemyApiTokenRepository"]

SessionScope = t.Callable[[], t.AsyncContextManager[t.Any]]


def _scope_por_defecto() -> SessionScope:
    from hexcore.infrastructure.uow.scopes import session_scope

    return session_scope


def _modelo_por_defecto() -> type:
    from hexcore.darwin.plugins.api_token.orms.sqlalchemy.models import ApiTokenModel

    return ApiTokenModel


class SqlAlchemyApiTokenRepository(AbstractApiTokenRepository):
    #: `t.Any`: el modelo es inyectable, así que su tipo concreto no se conoce acá.
    _model: t.Any

    def __init__(
        self, *, model: type | None = None, session_scope: SessionScope | None = None
    ) -> None:
        self._model = model or _modelo_por_defecto()
        self._session_scope = session_scope or _scope_por_defecto()

    async def add(self, token: ApiToken) -> None:
        async with self._session_scope() as session:
            session.add(
                self._model(
                    id=token.id,
                    name=token.name,
                    token_hash=token.token_hash,
                    permissions=sorted(token.permissions),
                    created_at=token.created_at,
                )
            )
            await session.commit()

    async def get_active_by_hash(self, token_hash: str) -> ApiToken | None:
        async with self._session_scope() as session:
            fila = await session.scalar(
                select(self._model).where(
                    self._model.token_hash == token_hash,
                    self._model.revoked_at.is_(None),
                )
            )
            return _a_entidad(fila) if fila is not None else None

    async def list_all(self) -> t.Sequence[ApiToken]:
        async with self._session_scope() as session:
            filas = await session.scalars(
                select(self._model).order_by(self._model.created_at.desc())
            )
            return [_a_entidad(fila) for fila in filas]

    async def revoke(self, token_id: UUID, *, at: datetime) -> bool:
        async with self._session_scope() as session:
            resultado = await session.execute(
                update(self._model)
                .where(self._model.id == token_id, self._model.revoked_at.is_(None))
                .values(revoked_at=at)
            )
            await session.commit()
            return filas_afectadas(resultado) > 0


def _aware(valor: datetime) -> datetime:
    """SQLite devuelve datetimes naive aunque la columna tenga zona."""
    return valor if valor.tzinfo is not None else valor.replace(tzinfo=UTC)


def _a_entidad(fila: t.Any) -> ApiToken:
    return ApiToken(
        id=fila.id,
        name=fila.name,
        token_hash=fila.token_hash,
        permissions=frozenset(fila.permissions),
        created_at=_aware(fila.created_at),
        revoked_at=_aware(fila.revoked_at) if fila.revoked_at is not None else None,
    )


#: El nombre neutro que busca `plugin_repositories`.
ApiTokenRepository = SqlAlchemyApiTokenRepository
