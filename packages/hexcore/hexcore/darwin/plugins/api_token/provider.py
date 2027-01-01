"""
El proveedor de autorización de `api_token`: los permisos del token, ante cualquier motor.
"""
from __future__ import annotations

from hexcore.darwin.domain.authorization import (
    AccessRequest,
    AuthorizationProvider,
    Decision,
)
from hexcore.darwin.domain.context import SystemPrincipal

__all__ = ["ApiTokenAuthorizationProvider"]


class ApiTokenAuthorizationProvider(AuthorizationProvider):
    """
    Permite lo que está en la lista del token, por igualdad exacta.

    Existe para las apps que arman el motor sólo con los providers de sus plugins, sin
    `ScopeAuthorizationProvider`: sin él, ahí un token válido recibe 403 en todo.

    Sólo responde por quien entró con un token: un `SystemPrincipal` con transporte ``bearer``. Un
    cron o un worker también es un `SystemPrincipal`, pero su transporte es ``internal`` o
    ``worker``, y sus permisos no son asunto de este plugin.
    """

    name = "api_token"

    async def decide(self, request: AccessRequest) -> Decision:
        contexto = request.context
        es_token = (
            isinstance(contexto.actor, SystemPrincipal)
            and contexto.transport == "bearer"
        )
        if es_token and request.action in contexto.actor.scopes:
            return Decision(effect="allow", provider=self.name)
        return Decision(effect="not_applicable", provider=self.name)
