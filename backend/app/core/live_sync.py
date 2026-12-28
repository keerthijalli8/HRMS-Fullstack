"""In-process monotonic revision broker and SSE broadcaster for live dashboard updates."""

from __future__ import annotations

import asyncio
import json
import secrets
import threading
from datetime import datetime, timezone
from typing import Iterable


# Which topics a changed API path affects. frontend/src/services/liveSync.js holds the same list.
PATH_TOPICS: list[tuple[tuple[str, ...], str]] = [
    (("/leave",), "leaves notifications attendance payroll"),
    (("/attendance",), "attendance notifications shifts"),
    (("/shift",), "shifts attendance notifications"),
    (("/employee", "/hrms/", "/access", "/suspensions", "/approval-requests", "/users",), "employees users departments leaves attendance tasks notifications"),
    (("/department",), "departments employees leaves attendance tasks"),
    (("/task",), "tasks notifications"),
    (("/announcement",), "announcements notifications"),
    (("/holiday",), "holidays attendance notifications"),
    (("/notification",), "notifications"),
    (("/it/", "/asset", "/software",), "it_assets audit notifications"),
    (("/support", "/ticket",), "tickets audit notifications"),
    (("/audit",), "audit"),
    (("/payroll",), "payroll billing notifications"),
    (("/billing", "/plan", "/subscription", "/license",), "billing tenants organization platform notifications"),
    (("/performance",), "performance notifications"),
    (("/recruitment", "/careers",), "recruitment employees documents"),
    (("/document", "/onboarding", "/offboarding",), "documents employees recruitment notifications"),
    (("/organization", "/platform", "/tenant",), "tenants organization platform billing users settings"),
    (("/branch",), "branches tenants organization"),
    (("/permission",), "permissions settings admin"),
    (("/setting", "/admin",), "settings admin organization"),
    (("/state",), "state"),
    (("/meeting",), "meetings notifications"),
    (("/project",), "projects tasks notifications"),
    (("/timesheet",), "timesheets notifications"),
]


def infer_topics_from_path(path: str) -> list[str]:
    """Topics to refresh after a change at ``path``. Only an unknown path refreshes everything."""
    p = str(path or "").lower()
    topics = {topic for fragments, names in PATH_TOPICS if any(f in p for f in fragments) for topic in names.split()}
    return sorted(topics) or ["all"]


class LiveSyncBroker:
    """Thread-safe revision tracker with fan-out to async SSE subscribers."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        # Revisions restart with the server, so browsers need to know when they talk to a new one.
        self._server = secrets.token_hex(4)
        self._revision = 1
        self._topic_revisions: dict[str, int] = {"all": 1}
        self._last_topics: list[str] = []
        self._updated_at = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
        self._subscribers: set[tuple[asyncio.AbstractEventLoop, asyncio.Queue[str]]] = set()

    def snapshot(self) -> dict:
        with self._lock:
            return {
                "server": self._server,
                "revision": self._revision,
                "topics": dict(self._topic_revisions),
                "lastTopics": list(self._last_topics),
                "updatedAt": self._updated_at,
            }

    def bump(self, topics: Iterable[str], path: str = "", method: str = "") -> dict:
        normalized = sorted({str(t).strip().lower() for t in topics if str(t).strip()} or {"all"})
        now_iso = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
        with self._lock:
            self._revision += 1
            for topic in normalized:
                self._topic_revisions[topic] = self._revision
            self._last_topics = normalized
            self._updated_at = now_iso
            payload = {
                "server": self._server,
                "revision": self._revision,
                "topics": dict(self._topic_revisions),
                "changedTopics": normalized,
                "path": path,
                "method": method,
                "updatedAt": now_iso,
            }
            subscribers = list(self._subscribers)

        encoded = json.dumps(payload)
        for loop, queue in subscribers:
            if loop.is_closed():
                continue
            try:
                loop.call_soon_threadsafe(self._enqueue_latest, queue, encoded)
            except RuntimeError:
                pass
        return payload

    @staticmethod
    def _enqueue_latest(queue: asyncio.Queue[str], encoded: str) -> None:
        if queue.full():
            try:
                queue.get_nowait()
            except asyncio.QueueEmpty:
                pass
        try:
            queue.put_nowait(encoded)
        except asyncio.QueueFull:
            pass

    def subscribe(self, loop: asyncio.AbstractEventLoop) -> asyncio.Queue[str]:
        queue: asyncio.Queue[str] = asyncio.Queue(maxsize=32)
        with self._lock:
            self._subscribers.add((loop, queue))
        return queue

    def unsubscribe(self, loop: asyncio.AbstractEventLoop, queue: asyncio.Queue[str]) -> None:
        with self._lock:
            self._subscribers.discard((loop, queue))


live_sync_broker = LiveSyncBroker()

