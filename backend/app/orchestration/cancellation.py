"""Cooperative async cancellation token for safe execution termination."""

import asyncio
from datetime import datetime, timezone


SHUTDOWN_DRAIN_REASON = "__SERVER_SHUTDOWN_DRAIN__"


class CancellationToken:
    """Async-safe cooperative cancellation token with idempotent signaling."""

    def __init__(self) -> None:
        self._event = asyncio.Event()
        self._reason: str | None = None
        self._cancelled_at: datetime | None = None

    @property
    def is_cancelled(self) -> bool:
        return self._event.is_set()

    @property
    def is_shutdown_drain(self) -> bool:
        return self._event.is_set() and self._reason == SHUTDOWN_DRAIN_REASON

    @property
    def reason(self) -> str | None:
        return self._reason

    @property
    def cancelled_at(self) -> datetime | None:
        return self._cancelled_at

    def cancel(self, reason: str = "Execution cancelled by user.") -> bool:
        """Signal cancellation idempotently; returns True only on first cancellation."""
        if self._event.is_set():
            return False
        self._reason = reason
        self._cancelled_at = datetime.now(timezone.utc)
        self._event.set()
        return True

    async def wait(self) -> None:
        """Suspend until cancellation is signaled."""
        await self._event.wait()
