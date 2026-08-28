from __future__ import annotations

import math
import time
from collections.abc import Callable

USER_COOLDOWN_SECONDS = 5.0
ROUTE_COOLDOWN_SECONDS = 3.0
GLOBAL_COOLDOWN_SECONDS = 2.0


def is_sender_allowlisted(
    user_id: str,
    member_role_ids: set[str],
    allowed_user_ids: set[str],
    allowed_role_ids: set[str],
) -> bool:
    """Deny by default unless the Discord user ID or a role ID is allowlisted."""
    if not allowed_user_ids and not allowed_role_ids:
        return False
    if user_id and user_id in allowed_user_ids:
        return True
    return bool(member_role_ids & allowed_role_ids)


class CommandRateLimiter:
    """Per-user, per-route, and global cooldowns for Discord → MeshCore sends."""

    def __init__(
        self,
        user_seconds: float = USER_COOLDOWN_SECONDS,
        route_seconds: float = ROUTE_COOLDOWN_SECONDS,
        global_seconds: float = GLOBAL_COOLDOWN_SECONDS,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._user_seconds = user_seconds
        self._route_seconds = route_seconds
        self._global_seconds = global_seconds
        self._clock = clock
        self._users: dict[str, float] = {}
        self._routes: dict[str, float] = {}
        self._global = 0.0

    def acquire(self, user_id: str, route_key: str) -> float:
        """Return seconds to wait, or 0 after recording a permitted send."""
        now = self._clock()
        remaining = 0.0
        last_user = self._users.get(user_id)
        last_route = self._routes.get(route_key)
        if last_user is not None:
            remaining = max(remaining, self._user_seconds - (now - last_user))
        if last_route is not None:
            remaining = max(remaining, self._route_seconds - (now - last_route))
        if self._global:
            remaining = max(remaining, self._global_seconds - (now - self._global))
        if remaining > 0:
            return remaining
        self._users[user_id] = now
        self._routes[route_key] = now
        self._global = now
        return 0.0


def format_retry_wait(seconds: float) -> int:
    return max(1, math.ceil(seconds))
