"""In-process wake signal so active SSE order streams close cleanly on logout."""

from __future__ import annotations

import asyncio
from threading import Lock

_lock = Lock()
_waiters: dict[str, set[tuple[asyncio.AbstractEventLoop, asyncio.Event]]] = {}


def subscribe_session_revocation(session_id: str) -> asyncio.Event:
    """Register an event for the current asyncio loop that fires when session_id is revoked."""
    loop = asyncio.get_running_loop()
    event = asyncio.Event()
    with _lock:
        _waiters.setdefault(session_id, set()).add((loop, event))
    return event


def unsubscribe_session_revocation(session_id: str, event: asyncio.Event) -> None:
    """Remove a previously registered revocation waiter."""
    with _lock:
        entries = _waiters.get(session_id)
        if not entries:
            return
        remaining = {pair for pair in entries if pair[1] is not event}
        if remaining:
            _waiters[session_id] = remaining
        else:
            _waiters.pop(session_id, None)


def notify_session_revoked(session_id: str) -> None:
    """Wake all active SSE waiters for session_id (safe from worker threads)."""
    with _lock:
        entries = list(_waiters.pop(session_id, set()))
    for loop, event in entries:
        if not loop.is_closed():
            loop.call_soon_threadsafe(event.set)
