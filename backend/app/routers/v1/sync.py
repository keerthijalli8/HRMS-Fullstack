"""Live synchronization revision and SSE endpoints for real-time cross-dashboard updates."""

from __future__ import annotations

import asyncio
import json

from fastapi import APIRouter, Depends, Request
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.live_sync import live_sync_broker
from app.core.security import CurrentUser, authenticate, require_verified_tenant_context

router = APIRouter(prefix="/sync", tags=["Live Sync"])


def _sync_tenant_id(db: Session, user: CurrentUser) -> str | None:
    if (user.role or "").strip().upper() == "SUPER_ADMIN" and not user.tenant_id:
        return None
    return require_verified_tenant_context(db, user)


@router.get("/revision")
def get_sync_revision(
    user: CurrentUser = Depends(authenticate),
    db: Session = Depends(get_db),
):
    """Return current monotonic revision counters per domain topic for the caller's tenant."""
    tenant_id = _sync_tenant_id(db, user)
    return {"success": True, **live_sync_broker.snapshot(tenant_id=tenant_id)}


@router.get("/events")
async def stream_sync_events(
    request: Request,
    user: CurrentUser = Depends(authenticate),
    db: Session = Depends(get_db),
):
    """Server-Sent Events stream emitting lightweight tenant-scoped topic revision notices."""
    tenant_id = _sync_tenant_id(db, user)
    loop = asyncio.get_running_loop()
    queue = live_sync_broker.subscribe(loop, tenant_id=tenant_id)

    async def event_generator():
        try:
            initial = json.dumps(live_sync_broker.snapshot(tenant_id=tenant_id))
            yield f"event: sync\ndata: {initial}\n\n"
            while True:
                if await request.is_disconnected():
                    break
                try:
                    data = await asyncio.wait_for(queue.get(), timeout=20.0)
                    yield f"event: sync\ndata: {data}\n\n"
                except asyncio.TimeoutError:
                    yield ": keepalive\n\n"
        finally:
            live_sync_broker.unsubscribe(loop, queue, tenant_id=tenant_id)

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )

