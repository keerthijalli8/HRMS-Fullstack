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
    """Thread-safe tenant-scoped revision tracker with fan-out to async SSE subscribers."""

    _GLOBAL_KEY = "__global__"

    def __init__(self) -> None:
        self._lock = threading.Lock()
        # Revisions restart with the server, so browsers need to know when they talk to a new one.
        self._server = secrets.token_hex(4)
        self._tenant_state: dict[str, dict] = {}
        self._subscribers: dict[str, set[tuple[asyncio.AbstractEventLoop, asyncio.Queue[str]]]] = {}

    def _scope_key(self, tenant_id: str | None) -> str:
        clean = (tenant_id or "").strip()
        return clean if clean else self._GLOBAL_KEY

    def _get_or_init_state_locked(self, key: str) -> dict:
        state = self._tenant_state.get(key)
        if state is None:
            state = {
                "revision": 1,
                "topics": {"all": 1},
                "lastTopics": [],
                "updatedAt": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
            }
            self._tenant_state[key] = state
        return state

    def snapshot(self, tenant_id: str | None = None) -> dict:
        key = self._scope_key(tenant_id)
        with self._lock:
            state = self._get_or_init_state_locked(key)
            return {
                "server": self._server,
                "revision": state["revision"],
                "topics": dict(state["topics"]),
                "lastTopics": list(state["lastTopics"]),
                "updatedAt": state["updatedAt"],
            }

    def bump(
        self,
        topics: Iterable[str],
        path: str = "",  # noqa: ARG002 - intentionally omitted from broadcast payloads
        method: str = "",  # noqa: ARG002 - intentionally omitted from broadcast payloads
        tenant_id: str | None = None,
    ) -> dict:
        normalized = sorted({str(t).strip().lower() for t in topics if str(t).strip()} or {"all"})
        now_iso = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
        key = self._scope_key(tenant_id)
        with self._lock:
            state = self._get_or_init_state_locked(key)
            state["revision"] += 1
            for topic in normalized:
                state["topics"][topic] = state["revision"]
            state["lastTopics"] = normalized
            state["updatedAt"] = now_iso
            payload = {
                "server": self._server,
                "revision": state["revision"],
                "topics": dict(state["topics"]),
                "changedTopics": normalized,
                "updatedAt": now_iso,
            }
            subscribers = list(self._subscribers.get(key, ()))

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

    def subscribe(
        self,
        loop: asyncio.AbstractEventLoop,
        tenant_id: str | None = None,
    ) -> asyncio.Queue[str]:
        key = self._scope_key(tenant_id)
        queue: asyncio.Queue[str] = asyncio.Queue(maxsize=32)
        with self._lock:
            self._subscribers.setdefault(key, set()).add((loop, queue))
        return queue

    def unsubscribe(
        self,
        loop: asyncio.AbstractEventLoop,
        queue: asyncio.Queue[str],
        tenant_id: str | None = None,
    ) -> None:
        key = self._scope_key(tenant_id)
        with self._lock:
            subs = self._subscribers.get(key)
            if subs:
                subs.discard((loop, queue))
                if not subs:
                    self._subscribers.pop(key, None)


live_sync_broker = LiveSyncBroker()

