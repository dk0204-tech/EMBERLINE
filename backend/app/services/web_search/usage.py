"""Web search usage accounting, caching and quota controls (Phase 11.3).

Process-local accounting is used deliberately: Phase 11.3 does not add a
database migration. Render workers restart monthly counters on deploy, so the
configured ceiling is a safeguard, not billing enforcement. The provider's own
free-tier quota remains the source of truth for hard exhaustion.
"""

from __future__ import annotations

import time
from collections import OrderedDict
from dataclasses import dataclass, field
from typing import Callable, Generic, TypeVar

T = TypeVar("T")


@dataclass
class WebSearchUsage:
    monthly_credit_limit: int = 1000
    clock: Callable[[], float] = time.time
    credits_by_month: dict[str, int] = field(default_factory=dict)
    queries_by_user: dict[str, int] = field(default_factory=dict)
    requests_by_user: dict[str, int] = field(default_factory=dict)

    def month_key(self, now: float | None = None) -> str:
        return time.strftime("%Y-%m", time.gmtime(self.clock() if now is None else now))

    def credits_used(self) -> int:
        return int(self.credits_by_month.get(self.month_key(), 0))

    def credits_remaining(self) -> int:
        return max(0, int(self.monthly_credit_limit) - self.credits_used())

    def can_spend(self, credits: int) -> bool:
        return self.credits_remaining() >= max(0, int(credits))

    def record(self, credits: int, *, user_id: str | None = None, queries: int = 1) -> None:
        key = self.month_key()
        self.credits_by_month[key] = int(self.credits_by_month.get(key, 0)) + max(0, int(credits))
        identity = user_id or "guest"
        self.queries_by_user[identity] = int(self.queries_by_user.get(identity, 0)) + max(0, int(queries))
        self.requests_by_user[identity] = int(self.requests_by_user.get(identity, 0)) + 1
        # Bound memory: keep only the current and previous month.
        if len(self.credits_by_month) > 3:
            for old_key in sorted(self.credits_by_month)[:-2]:
                self.credits_by_month.pop(old_key, None)

    def snapshot(self, user_id: str | None = None) -> dict[str, object]:
        identity = user_id or "guest"
        return {
            "month": self.month_key(),
            "credits_used": self.credits_used(),
            "credits_limit": int(self.monthly_credit_limit),
            "credits_remaining": self.credits_remaining(),
            "user_queries": int(self.queries_by_user.get(identity, 0)),
            "user_requests": int(self.requests_by_user.get(identity, 0)),
        }

    def reset(self) -> None:
        self.credits_by_month.clear()
        self.queries_by_user.clear()
        self.requests_by_user.clear()


class WebSearchCache:
    """Small bounded TTL cache for search results and extracted pages."""

    def __init__(self, max_entries: int = 128, clock: Callable[[], float] = time.monotonic) -> None:
        self.max_entries = max(1, int(max_entries))
        self.clock = clock
        self._entries: OrderedDict[str, tuple[float, object]] = OrderedDict()

    def get(self, key: str, ttl_seconds: float) -> object | None:
        if ttl_seconds <= 0:
            return None
        entry = self._entries.get(key)
        if entry is None:
            return None
        expires_at, value = entry
        if self.clock() >= expires_at:
            self._entries.pop(key, None)
            return None
        self._entries.move_to_end(key)
        return value

    def set(self, key: str, value: object, ttl_seconds: float) -> None:
        if ttl_seconds <= 0:
            return
        self._entries[key] = (self.clock() + ttl_seconds, value)
        self._entries.move_to_end(key)
        while len(self._entries) > self.max_entries:
            self._entries.popitem(last=False)

    def clear(self) -> None:
        self._entries.clear()


# Process-local shared instances. Tests reset them explicitly.
web_search_usage = WebSearchUsage()
web_search_cache = WebSearchCache()


def reset_web_search_state() -> None:
    web_search_usage.reset()
    web_search_cache.clear()
