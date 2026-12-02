"""
Notifications router for CampusOps.
Supports PRD endpoints:
GET    /notifications (and /api/notifications) with ?filter=all|unread|escalations
PATCH  /notifications/:id/read
PATCH  /notifications/read-all
DELETE /notifications/:id
"""
from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from core.auth import get_current_user
from core.database import Notification, User, get_db
from core.events import emit

router = APIRouter(tags=["Notifications"])


@router.get("/notifications")
@router.get("/api/notifications")
async def get_notifications(
    filter: Optional[str] = Query(None, description="all | unread | escalations"),
    limit: int = 50,
    offset: int = 0,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    q = select(Notification).where(Notification.user_id == current_user.id)
    if filter == "unread":
        q = q.where(Notification.is_read == False)
    elif filter == "escalations":
        q = q.where(Notification.type.ilike("%ESCALAT%") | Notification.type.ilike("%SLA%"))

    q = q.order_by(Notification.created_at.desc()).limit(limit).offset(offset)
    result = await db.execute(q)
    notifs = result.scalars().all()

    # Total unread count
    count_q = select(Notification).where(
        Notification.user_id == current_user.id,
        Notification.is_read == False
    )
    count_res = await db.execute(count_q)
    unread_count = len(count_res.scalars().all())

    return {
        "unread_count": unread_count,
        "items": [
            {
                "id": n.id,
                "user_id": n.user_id,
                "type": n.type or "INFO",
                "title": n.title or "CampusOps Alert",
                "message": n.message,
                "link": n.link,
                "is_read": n.is_read,
                "created_at": n.created_at.isoformat() if n.created_at else None,
            }
            for n in notifs
        ],
    }


@router.patch("/notifications/{notification_id}/read")
@router.post("/notifications/{notification_id}/read")
@router.patch("/api/notifications/{notification_id}/read")
async def mark_one_read(
    notification_id: int,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    n = await db.get(Notification, notification_id)
    if not n or n.user_id != current_user.id:
        raise HTTPException(status_code=404, detail="Notification not found")
    n.is_read = True
    await db.commit()
    await emit("notification.updated", {"id": n.id, "is_read": True}, user_id=current_user.id)
    return {"ok": True, "id": n.id, "is_read": True}


@router.patch("/notifications/read-all")
@router.post("/notifications/read")
@router.patch("/api/notifications/read-all")
async def mark_all_read(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    await db.execute(
        update(Notification)
        .where(Notification.user_id == current_user.id, Notification.is_read == False)
        .values(is_read=True)
    )
    await db.commit()
    await emit("notification.all_read", {"user_id": current_user.id}, user_id=current_user.id)
    return {"ok": True}


@router.delete("/notifications/{notification_id}")
@router.delete("/api/notifications/{notification_id}")
async def delete_notification(
    notification_id: int,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    n = await db.get(Notification, notification_id)
    if not n or n.user_id != current_user.id:
        raise HTTPException(status_code=404, detail="Notification not found")
    await db.delete(n)
    await db.commit()
    return {"ok": True, "id": notification_id}
