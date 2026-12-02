"""
Event bus & Server-Sent Events (SSE) system for CampusOps.
Supports real-time pub/sub for:
- notification.new
- complaint.updated
- booking.updated
- sla.warning
- sla.breached
- sla.escalated
"""
import asyncio
import json
import logging
from datetime import datetime
from typing import AsyncGenerator, Dict, List, Optional, Set

from sqlalchemy.ext.asyncio import AsyncSession
from core.database import Notification, AuditLog

logger = logging.getLogger("campusops.events")

# Global subscriber queues for SSE connections: set of asyncio.Queue
_subscribers: Set[asyncio.Queue] = set()
_user_subscribers: Dict[int, Set[asyncio.Queue]] = {}


async def subscribe(user_id: Optional[int] = None) -> AsyncGenerator[str, None]:
    """Yields SSE data chunks for connected clients."""
    queue = asyncio.Queue(maxsize=100)
    _subscribers.add(queue)
    if user_id:
        if user_id not in _user_subscribers:
            _user_subscribers[user_id] = set()
        _user_subscribers[user_id].add(queue)

    try:
        # Send initial keepalive / connection confirmation
        init_payload = json.dumps({"event": "connected", "time": datetime.utcnow().isoformat()})
        yield f"event: connected\ndata: {init_payload}\n\n"

        while True:
            try:
                # Wait for next event or send ping every 25 seconds
                event_data = await asyncio.wait_for(queue.get(), timeout=25.0)
                yield event_data
            except asyncio.TimeoutError:
                # SSE ping comment
                yield ": ping\n\n"
    finally:
        _subscribers.discard(queue)
        if user_id and user_id in _user_subscribers:
            _user_subscribers[user_id].discard(queue)
            if not _user_subscribers[user_id]:
                del _user_subscribers[user_id]


async def emit(
    event: str,
    payload: dict,
    db: Optional[AsyncSession] = None,
    user_id: Optional[int] = None,
    actor_id: Optional[int] = None,
    title: Optional[str] = None,
    message: Optional[str] = None,
    link: Optional[str] = None,
    notif_type: Optional[str] = None,
    entity: Optional[str] = None,
    entity_id: Optional[int] = None,
    meta: Optional[dict] = None,
):
    """
    Central cross-module event dispatcher:
    1. Writes to Notification table (if user_id + message)
    2. Writes to AuditLog table (if actor_id + entity)
    3. Broadcasts real-time event to SSE subscribers
    """
    now_iso = datetime.utcnow().isoformat()

    # 1. Database notification record
    if db is not None and user_id is not None and message:
        try:
            n = Notification(
                user_id=user_id,
                type=notif_type or event.upper(),
                title=title or event.replace(".", " ").title(),
                message=message,
                link=link,
                is_read=False,
            )
            db.add(n)
        except Exception as e:
            logger.warning(f"Failed to record notification: {e}")

    # 2. Database audit log record
    if db is not None and actor_id is not None and entity:
        try:
            audit = AuditLog(
                actor_id=actor_id,
                action=event,
                entity=entity,
                entity_id=entity_id,
                detail=message or json.dumps(payload),
                meta_json=json.dumps(meta) if meta else None,
            )
            db.add(audit)
        except Exception as e:
            logger.warning(f"Failed to record audit log: {e}")

    # 3. Format SSE payload
    sse_data = {
        "event": event,
        "payload": payload,
        "title": title,
        "message": message,
        "link": link,
        "time": now_iso,
        "user_id": user_id,
    }
    chunk = f"event: {event}\ndata: {json.dumps(sse_data)}\n\n"

    # 4. Dispatch to subscribers
    target_queues = list(_subscribers) if user_id is None else list(_user_subscribers.get(user_id, []))
    # Also notify all if it's a global event or ticket update
    if user_id is not None and event in ("complaint.updated", "booking.updated", "sla.warning", "sla.breached"):
        target_queues = list(_subscribers)

    for q in target_queues:
        try:
            q.put_nowait(chunk)
        except asyncio.QueueFull:
            pass
        except Exception:
            pass
