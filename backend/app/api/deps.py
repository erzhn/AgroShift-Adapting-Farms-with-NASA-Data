"""Кто делает запрос и можно ли ему это. Права — только из матрицы core/permissions.py.

Пока вход по SMS не сделан (FR-1.1), работает лишь демо-режим: роль приходит в заголовке
X-Demo-Role. При DEMO_MODE=false API закрыт целиком (503), а не открыт без проверки.
"""

from collections.abc import Callable
from typing import Annotated

from fastapi import Depends, Header

from app.core.config import get_settings
from app.core.errors import ProblemError
from app.core.permissions import Obj, allowed, needs_owner_grant
from app.core.security import Principal
from app.models.enums import Role


def current_principal(
    role: Annotated[str, Header(alias="X-Demo-Role")] = Role.FARMER.value,
) -> Principal:
    if not get_settings().demo_mode:
        raise ProblemError(
            503, "Service Unavailable",
            "Вход пользователей ещё не реализован: для работы API нужен DEMO_MODE=true",
        )
    try:
        return Principal(user_id=None, roles=frozenset({Role(role)}), is_demo=True)
    except ValueError as exc:
        raise ProblemError(403, "Forbidden", "Неизвестная роль в X-Demo-Role") from exc


CurrentPrincipal = Annotated[Principal, Depends(current_principal)]


def require(obj: Obj, action: str) -> Callable:
    """Зависимость FastAPI: пропускает роли, у которых в матрице есть право `action`.

    Роли с пометкой «*» (агроном, кооператив) видят чужое хозяйство только по приглашению
    владельца; приглашений ещё нет, поэтому им отказано.
    """

    def check(principal: CurrentPrincipal) -> Principal:
        if any(allowed(r, obj, action) and not needs_owner_grant(r, obj) for r in principal.roles):
            return principal
        raise ProblemError(403, "Forbidden", "Этой роли действие недоступно")

    return check


def require_role(*roles: Role) -> Callable:
    """Для действий, которых нет в матрице прав отдельной строкой (ответ фермера каналу)."""

    def check(principal: CurrentPrincipal) -> Principal:
        if principal.roles.isdisjoint(roles):
            raise ProblemError(403, "Forbidden", "Этой роли действие недоступно")
        return principal

    return check
