"""Risky actions wait here until the owner taps ✅ (or the request expires)."""

from __future__ import annotations

import secrets
import time
from collections.abc import Callable
from dataclasses import dataclass


@dataclass(frozen=True)
class Pending:
    request_id: str
    action: str
    args: dict
    owner_id: int
    created: float


class PendingStore:
    def __init__(self, ttl_s: float = 120, clock: Callable[[], float] = time.monotonic) -> None:
        self.ttl_s = ttl_s
        self.clock = clock
        self._items: dict[str, Pending] = {}

    def propose(self, action: str, args: dict, owner_id: int) -> str:
        self._prune()
        request_id = secrets.token_urlsafe(8)
        self._items[request_id] = Pending(request_id, action, dict(args), owner_id, self.clock())
        return request_id

    def take(self, request_id: str, user_id: int) -> Pending | None:
        """The pending request, removed so it can only run once. None if unknown,
        expired, or `user_id` is not the person it was proposed to."""
        self._prune()
        pending = self._items.get(request_id)
        if pending is None or pending.owner_id != user_id:
            return None
        del self._items[request_id]
        return pending

    def _prune(self) -> None:
        now = self.clock()
        for rid in [r for r, p in self._items.items() if now - p.created > self.ttl_s]:
            del self._items[rid]
