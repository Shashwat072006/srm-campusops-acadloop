"""
Resources router — Smart Resource Allocation Module matching PRD Section 3.
Provides:
- Shared atomic checkConflict engine
- Alternatives generation:
    (a) other free resources of same type with capacity >= requested, ranked by closeness of capacity
    (b) nearest free slots for same resource (+-3 h, next 3 days)
- Live check-conflict endpoint
- Day/week calendar
- Approvals with atomic transaction re-check
- Immediate slot freeing on cancellation
"""
import json
import os
from datetime import datetime, timedelta, timezone
from typing import List, Optional, Tuple

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import and_, or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from core.auth import get_current_user, require_roles
from core.database import (
    Allocation, AllocationStatus, AvailabilityRule, BlackoutPeriod,
    Resource, ResourceRequest, ResourceStatus, ResourceType, RequestStatus,
    User, UserRole, get_db,
)
from core.events import emit
from zoneinfo import ZoneInfo

router = APIRouter(tags=["Resources"])

CAMPUS_TZ = ZoneInfo(os.getenv("CAMPUS_TIMEZONE", "Asia/Kolkata"))


def to_naive_utc(dt: Optional[datetime]) -> Optional[datetime]:
    """Ensures datetime is offset-naive UTC to avoid Python comparison errors and DB mismatches."""
    if dt is None:
        return None
    if isinstance(dt, str):
        try:
            dt = datetime.fromisoformat(dt.replace("Z", "+00:00"))
        except Exception:
            return None
    if getattr(dt, "tzinfo", None) is not None:
        return dt.astimezone(timezone.utc).replace(tzinfo=None)
    return dt


def to_campus_local(dt: Optional[datetime]) -> Optional[datetime]:
    """Converts a UTC or naive datetime to campus local time (Asia/Kolkata)."""
    if dt is None:
        return None
    if isinstance(dt, str):
        dt = to_naive_utc(dt)
        if dt is None:
            return None
    if getattr(dt, "tzinfo", None) is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(CAMPUS_TZ)


def format_datetime_human(dt: Optional[datetime]) -> str:
    """Formats datetime into e.g. 'Thu, 01 Oct 2026, 12:00 PM' or relative day."""
    if not dt:
        return "Indefinitely"
    dt_local = to_campus_local(dt)
    now_local = datetime.now(CAMPUS_TZ)
    date_diff = (dt_local.date() - now_local.date()).days
    time_str = dt_local.strftime("%I:%M %p").lstrip("0")
    if date_diff == 0:
        return f"Today, {time_str}"
    elif date_diff == 1:
        return f"Tomorrow, {time_str}"
    elif 1 < date_diff < 7:
        return f"{dt_local.strftime('%A')}, {time_str}"
    else:
        return f"{dt_local.strftime('%a, %d %b %Y')}, {time_str}"


def format_datetime_full(dt: Optional[datetime]) -> str:
    if not dt:
        return "Indefinitely"
    dt_local = to_campus_local(dt)
    return dt_local.strftime("%A, %d %b %Y at %I:%M %p").replace(" 0", " ")


# ── Schemas ───────────────────────────────────────────────────────────────────

class ConflictCheckRequest(BaseModel):
    resource_id: int
    start_time: datetime
    end_time: datetime
    exclude_request_id: Optional[int] = None


class RequestCreate(BaseModel):
    resource_id: int
    purpose: str
    start_time: datetime
    end_time: datetime
    expected_capacity: Optional[int] = None
    required_features: Optional[dict] = None


class RequestAction(BaseModel):
    action: str  # "approve" | "reject" | "cancel"
    remark: Optional[str] = None


# ── Shared Conflict Engine (PRD 3.2) ──────────────────────────────────────────

async def check_conflict(
    db: AsyncSession,
    resource_id: int,
    start: datetime,
    end: datetime,
    exclude_request_id: Optional[int] = None,
) -> tuple[bool, Optional[str]]:
    """
    Validates:
    1. start < end and not in past
    2. resource status == ACTIVE
    3. outside blackout_periods
    4. within availability_rules
    5. overlaps with existing allocations
    Returns: (has_conflict: bool, reason_message: Optional[str])
    """
    start = to_naive_utc(start)
    end = to_naive_utc(end)
    now = datetime.utcnow()

    if end <= start:
        return True, "End time must be after start time."
    if end < now:
        return True, "Cannot book a time slot in the past."

    # 1. Resource active
    r = await db.get(Resource, resource_id)
    if not r:
        return True, "Resource not found."
    if r.status != ResourceStatus.ACTIVE:
        return True, f"{r.name} is currently under maintenance."

    # 2. Blackout periods
    blackout_q = select(BlackoutPeriod).where(
        BlackoutPeriod.resource_id == resource_id,
        BlackoutPeriod.start_at < end,
        BlackoutPeriod.end_at > start,
    )
    blackout = (await db.execute(blackout_q)).scalar_one_or_none()
    if blackout:
        reason = blackout.reason or "Scheduled Maintenance"
        return True, f"{r.name} is blocked for maintenance: {reason}"

    # 3. Existing allocations check
    alloc_q = (
        select(Allocation)
        .options(selectinload(Allocation.request).selectinload(ResourceRequest.requester))
        .where(
            Allocation.resource_id == resource_id,
            Allocation.status.in_([AllocationStatus.ALLOCATED, "APPROVED"]),
            Allocation.start_time < end,
            Allocation.end_time > start,
        )
    )
    if exclude_request_id:
        alloc_q = alloc_q.where(Allocation.request_id != exclude_request_id)

    overlap = (await db.execute(alloc_q)).scalar_one_or_none()
    if overlap:
        dept = "Dept of Campus Operations"
        if overlap.request and overlap.request.requester and overlap.request.requester.department:
            dept = overlap.request.requester.department
        s_local = to_campus_local(overlap.start_time)
        e_local = to_campus_local(overlap.end_time)
        start_str = s_local.strftime("%I:%M %p").lstrip("0")
        end_str = e_local.strftime("%I:%M %p").lstrip("0")
        return True, f"{r.name} is booked {start_str}–{end_str} by {dept}"

    # 4. Weekly availability rules check in campus local time
    start_local = to_campus_local(start)
    end_local = to_campus_local(end)
    dow = start_local.weekday()  # 0=Mon ... 6=Sun in campus local time
    rules_q = select(AvailabilityRule).where(
        AvailabilityRule.resource_id == resource_id,
        AvailabilityRule.day_of_week == dow,
    )
    rules = (await db.execute(rules_q)).scalars().all()
    if rules:
        if end_local.date() > start_local.date():
            return True, "Bookings cannot span across multiple calendar days."
        start_time_str = start_local.strftime("%H:%M")
        end_time_str = end_local.strftime("%H:%M")
        fits_rule = any(rule.start_time <= start_time_str and rule.end_time >= end_time_str for rule in rules)
        if not fits_rule:
            rule_windows = ", ".join(f"{rule.start_time}-{rule.end_time}" for rule in rules)
            return True, f"Outside operating hours on this day (Allowed: {rule_windows})"

    return False, None


# ── Alternatives Engine (PRD 3.1 & 3.3) ───────────────────────────────────────

async def find_alternatives(
    db: AsyncSession,
    resource: Resource,
    start: datetime,
    end: datetime,
    capacity: Optional[int] = None,
) -> list[dict]:
    start = to_naive_utc(start)
    end = to_naive_utc(end)
    alternatives = []
    duration = end - start

    # Option A: Other free resources of the same type with capacity >= requested
    other_q = select(Resource).where(
        Resource.type == resource.type,
        Resource.id != resource.id,
        Resource.status == ResourceStatus.ACTIVE,
    )
    if capacity or resource.capacity:
        req_cap = capacity or resource.capacity
        other_q = other_q.where(Resource.capacity >= req_cap)

    other_resources = (await db.execute(other_q)).scalars().all()

    # Rank by closeness of capacity
    target_cap = capacity or resource.capacity or 40
    other_resources = sorted(other_resources, key=lambda x: abs((x.capacity or 0) - target_cap))

    for o_res in other_resources:
        conflict, _ = await check_conflict(db, o_res.id, start, end)
        if not conflict:
            alternatives.append({
                "type": "OTHER_RESOURCE",
                "id": o_res.id,
                "resource_id": o_res.id,
                "name": o_res.name,
                "resource_name": o_res.name,
                "location": o_res.location,
                "capacity": o_res.capacity,
                "resource_type": o_res.type.value if hasattr(o_res.type, "value") else str(o_res.type),
                "start_time": start.isoformat(),
                "end_time": end.isoformat(),
                "label": f"{o_res.name} (Cap: {o_res.capacity}, {o_res.location or 'Main'})",
            })
            if len(alternatives) >= 3:
                break

    # Option B: Nearest free slots for the same resource (+-3 hours or next 3 days)
    candidate_offsets = [-3, -2, -1, 1, 2, 3, 24, 48]
    now_utc = datetime.utcnow()
    for offset_hours in candidate_offsets:
        cand_start = start + timedelta(hours=offset_hours)
        cand_end = cand_start + duration
        if cand_start < now_utc:
            continue
        conflict, _ = await check_conflict(db, resource.id, cand_start, cand_end)
        if not conflict:
            alternatives.append({
                "type": "ALTERNATIVE_SLOT",
                "id": resource.id,
                "resource_id": resource.id,
                "name": resource.name,
                "resource_name": resource.name,
                "location": resource.location,
                "capacity": resource.capacity,
                "resource_type": resource.type.value if hasattr(resource.type, "value") else str(resource.type),
                "start_time": cand_start.isoformat(),
                "end_time": cand_end.isoformat(),
                "label": f"{resource.name} at {format_datetime_human(cand_start)}",
            })
            if len(alternatives) >= 5:
                break

    return alternatives[:5]


# ── Live Availability & Logs Engine ──────────────────────────────────────────

async def get_resource_live_availability(db: AsyncSession, resource: Resource, now: Optional[datetime] = None) -> dict:
    """Computes exact live status: whether free, and if free till what day and time."""
    if now is None:
        now = datetime.utcnow()
    else:
        now = to_naive_utc(now)

    # 1. Check if resource is inactive or maintenance
    if resource.status != ResourceStatus.ACTIVE:
        status_val = resource.status.value if hasattr(resource.status, "value") else str(resource.status)
        return {
            "resource_id": resource.id,
            "resource_name": resource.name,
            "is_free": False,
            "status_code": "MAINTENANCE",
            "status_badge": "🔧 MAINTENANCE",
            "status_label": f"Under Maintenance ({status_val})",
            "free_until": None,
            "free_until_formatted": "Unavailable (Under Maintenance)",
            "busy_until": None,
            "busy_until_formatted": "Indefinite Maintenance",
            "current_booking": None,
            "next_booking": None,
        }

    # 2. Check active blackout period
    blackout_active_q = select(BlackoutPeriod).where(
        BlackoutPeriod.resource_id == resource.id,
        BlackoutPeriod.start_at <= now,
        BlackoutPeriod.end_at > now,
    )
    active_blackout = (await db.execute(blackout_active_q)).scalars().first()
    if active_blackout:
        end_naive = to_naive_utc(active_blackout.end_at)
        return {
            "resource_id": resource.id,
            "resource_name": resource.name,
            "is_free": False,
            "status_code": "BLACKOUT",
            "status_badge": "🔴 BLACKOUT",
            "status_label": f"Blocked for Maintenance until {format_datetime_human(end_naive)}",
            "free_until": None,
            "free_until_formatted": f"Free after maintenance: {format_datetime_human(end_naive)}",
            "busy_until": end_naive.isoformat() if end_naive else None,
            "busy_until_formatted": format_datetime_human(end_naive),
            "current_booking": {
                "purpose": active_blackout.reason or "Scheduled Maintenance",
                "requester": "Campus Facilities / Admin",
                "department": "Campus Operations",
                "start_time": to_naive_utc(active_blackout.start_at).isoformat(),
                "end_time": end_naive.isoformat(),
            },
            "next_booking": None,
        }

    # 3. Check active allocation (is someone using it right now?)
    active_alloc_q = (
        select(Allocation)
        .options(selectinload(Allocation.request).selectinload(ResourceRequest.requester))
        .where(
            Allocation.resource_id == resource.id,
            Allocation.status.in_([AllocationStatus.ALLOCATED, "APPROVED"]),
            Allocation.start_time <= now,
            Allocation.end_time > now,
        )
        .order_by(Allocation.end_time.desc())
        .limit(1)
    )
    active_alloc = (await db.execute(active_alloc_q)).scalar_one_or_none()

    if active_alloc:
        busy_end = to_naive_utc(active_alloc.end_time)
        req_obj = active_alloc.request
        requester_name = req_obj.requester.name if (req_obj and req_obj.requester) else "Campus Dept"
        department = req_obj.requester.department if (req_obj and req_obj.requester and req_obj.requester.department) else "SRM"
        purpose = req_obj.purpose if req_obj else "Reserved Session"

        # Check next booking after this active one
        next_alloc_q = (
            select(Allocation)
            .options(selectinload(Allocation.request).selectinload(ResourceRequest.requester))
            .where(
                Allocation.resource_id == resource.id,
                Allocation.status.in_([AllocationStatus.ALLOCATED, "APPROVED"]),
                Allocation.start_time >= busy_end,
            )
            .order_by(Allocation.start_time.asc())
            .limit(1)
        )
        next_alloc = (await db.execute(next_alloc_q)).scalar_one_or_none()
        next_booking_info = None

        if next_alloc:
            next_start = to_naive_utc(next_alloc.start_time)
            next_booking_info = {
                "purpose": next_alloc.request.purpose if next_alloc.request else "Reserved",
                "requester": next_alloc.request.requester.name if (next_alloc.request and next_alloc.request.requester) else "Campus Ops",
                "department": next_alloc.request.requester.department if (next_alloc.request and next_alloc.request.requester) else "SRM",
                "start_time": next_start.isoformat(),
                "end_time": to_naive_utc(next_alloc.end_time).isoformat(),
            }

        return {
            "resource_id": resource.id,
            "resource_name": resource.name,
            "is_free": False,
            "status_code": "OCCUPIED",
            "status_badge": "🔴 OCCUPIED",
            "status_label": f"Occupied until {format_datetime_human(busy_end)}",
            "free_until": None,
            "free_until_formatted": f"Currently booked ({purpose}). Will be free from {format_datetime_human(busy_end)}",
            "busy_until": busy_end.isoformat(),
            "busy_until_formatted": format_datetime_human(busy_end),
            "current_booking": {
                "purpose": purpose,
                "requester": requester_name,
                "department": department,
                "start_time": to_naive_utc(active_alloc.start_time).isoformat(),
                "end_time": busy_end.isoformat(),
            },
            "next_booking": next_booking_info,
        }

    # 4. Currently FREE! Determine until what day and time it will remain free
    upcoming_alloc_q = (
        select(Allocation)
        .options(selectinload(Allocation.request).selectinload(ResourceRequest.requester))
        .where(
            Allocation.resource_id == resource.id,
            Allocation.status.in_([AllocationStatus.ALLOCATED, "APPROVED"]),
            Allocation.start_time > now,
        )
        .order_by(Allocation.start_time.asc())
        .limit(1)
    )
    upcoming_alloc = (await db.execute(upcoming_alloc_q)).scalar_one_or_none()

    upcoming_blackout_q = (
        select(BlackoutPeriod)
        .where(
            BlackoutPeriod.resource_id == resource.id,
            BlackoutPeriod.start_at > now,
        )
        .order_by(BlackoutPeriod.start_at.asc())
        .limit(1)
    )
    upcoming_blackout = (await db.execute(upcoming_blackout_q)).scalar_one_or_none()

    earliest_next_time = None
    next_booking_info = None

    if upcoming_alloc:
        earliest_next_time = to_naive_utc(upcoming_alloc.start_time)
        req_obj = upcoming_alloc.request
        next_booking_info = {
            "purpose": req_obj.purpose if req_obj else "Reserved",
            "requester": req_obj.requester.name if (req_obj and req_obj.requester) else "Campus Ops",
            "department": req_obj.requester.department if (req_obj and req_obj.requester) else "SRM",
            "start_time": earliest_next_time.isoformat(),
            "end_time": to_naive_utc(upcoming_alloc.end_time).isoformat(),
        }

    if upcoming_blackout:
        b_start = to_naive_utc(upcoming_blackout.start_at)
        if earliest_next_time is None or b_start < earliest_next_time:
            earliest_next_time = b_start
            next_booking_info = {
                "purpose": upcoming_blackout.reason or "Scheduled Maintenance",
                "requester": "Campus Facilities / Admin",
                "department": "Campus Operations",
                "start_time": b_start.isoformat(),
                "end_time": to_naive_utc(upcoming_blackout.end_at).isoformat(),
            }

    if earliest_next_time:
        free_formatted = f"Free until {format_datetime_human(earliest_next_time)}"
        badge_label = f"🟢 FREE until {format_datetime_human(earliest_next_time)}"
        free_until_iso = earliest_next_time.isoformat()
    else:
        free_formatted = "Free indefinitely (No upcoming reservations scheduled)"
        badge_label = "🟢 FREE (Available now)"
        free_until_iso = None

    return {
        "resource_id": resource.id,
        "resource_name": resource.name,
        "is_free": True,
        "status_code": "FREE",
        "status_badge": "🟢 FREE",
        "status_label": badge_label,
        "free_until": free_until_iso,
        "free_until_formatted": free_formatted,
        "busy_until": None,
        "busy_until_formatted": None,
        "current_booking": None,
        "next_booking": next_booking_info,
    }


async def get_resource_logs_data(db: AsyncSession, resource: Resource) -> dict:
    """Compiles complete live availability and chronological booking logs for a room/place."""
    availability = await get_resource_live_availability(db, resource)

    # Fetch all allocations
    alloc_q = (
        select(Allocation)
        .options(selectinload(Allocation.request).selectinload(ResourceRequest.requester))
        .where(Allocation.resource_id == resource.id)
        .order_by(Allocation.start_time.desc())
    )
    allocs = (await db.execute(alloc_q)).scalars().all()

    # Fetch all requests
    req_q = (
        select(ResourceRequest)
        .options(selectinload(ResourceRequest.requester), selectinload(ResourceRequest.approver))
        .where(ResourceRequest.resource_id == resource.id)
        .order_by(ResourceRequest.created_at.desc())
    )
    reqs = (await db.execute(req_q)).scalars().all()

    # Fetch blackout periods
    blackout_q = (
        select(BlackoutPeriod)
        .where(BlackoutPeriod.resource_id == resource.id)
        .order_by(BlackoutPeriod.start_at.desc())
    )
    blackouts = (await db.execute(blackout_q)).scalars().all()

    now = datetime.utcnow()
    logs = []

    # Map allocations
    for a in allocs:
        s = to_naive_utc(a.start_time)
        e = to_naive_utc(a.end_time)
        req = a.request
        is_current = (s <= now < e) and a.status in (AllocationStatus.ALLOCATED, "APPROVED")
        is_upcoming = (s > now) and a.status in (AllocationStatus.ALLOCATED, "APPROVED")
        is_past = (e <= now)
        logs.append({
            "type": "ALLOCATION",
            "id": a.id,
            "status": a.status.value if hasattr(a.status, "value") else str(a.status),
            "start_time": s.isoformat(),
            "end_time": e.isoformat(),
            "start_formatted": format_datetime_human(s),
            "end_formatted": format_datetime_human(e),
            "duration": f"{(e - s).total_seconds() / 3600:.1f} hrs",
            "purpose": req.purpose if req else "Room Reservation",
            "requester_name": req.requester.name if (req and req.requester) else "Campus Dept",
            "department": req.requester.department if (req and req.requester and req.requester.department) else "SRM",
            "is_current": is_current,
            "is_upcoming": is_upcoming,
            "is_past": is_past,
            "created_at": to_naive_utc(a.created_at).isoformat() if hasattr(a, "created_at") and a.created_at else s.isoformat(),
        })

    # Map pending / rejected / cancelled requests not yet allocated
    allocated_request_ids = {a.request_id for a in allocs if a.request_id}
    for r in reqs:
        if r.id not in allocated_request_ids:
            s = to_naive_utc(r.start_time)
            e = to_naive_utc(r.end_time)
            logs.append({
                "type": "REQUEST",
                "id": r.id,
                "status": r.status.value if hasattr(r.status, "value") else str(r.status),
                "start_time": s.isoformat(),
                "end_time": e.isoformat(),
                "start_formatted": format_datetime_human(s),
                "end_formatted": format_datetime_human(e),
                "duration": f"{(e - s).total_seconds() / 3600:.1f} hrs",
                "purpose": r.purpose,
                "requester_name": r.requester.name if r.requester else "Unknown",
                "department": r.requester.department if (r.requester and r.requester.department) else "SRM",
                "is_current": False,
                "is_upcoming": s > now,
                "is_past": e <= now,
                "remark": r.remark,
                "created_at": to_naive_utc(r.created_at).isoformat() if r.created_at else s.isoformat(),
            })

    # Map blackouts
    for b in blackouts:
        s = to_naive_utc(b.start_at)
        e = to_naive_utc(b.end_at)
        logs.append({
            "type": "MAINTENANCE",
            "id": b.id,
            "status": "BLACKOUT",
            "start_time": s.isoformat(),
            "end_time": e.isoformat(),
            "start_formatted": format_datetime_human(s),
            "end_formatted": format_datetime_human(e),
            "duration": f"{(e - s).total_seconds() / 3600:.1f} hrs",
            "purpose": b.reason or "Scheduled Maintenance / Blackout",
            "requester_name": "Campus Facilities",
            "department": "Campus Operations",
            "is_current": s <= now < e,
            "is_upcoming": s > now,
            "is_past": e <= now,
            "created_at": s.isoformat(),
        })

    # Sort logs chronologically descending
    logs.sort(key=lambda item: item["start_time"], reverse=True)

    return {
        "resource": _resource_to_dict(resource),
        "availability": availability,
        "logs": logs,
    }


# ── Helpers ───────────────────────────────────────────────────────────────────

def _resource_to_dict(r: Resource) -> dict:
    return {
        "id": r.id,
        "name": r.name,
        "type": r.type.value if hasattr(r.type, "value") else str(r.type),
        "location": r.location,
        "capacity": r.capacity,
        "features": r.features,
        "dept": r.dept,
        "status": r.status.value if hasattr(r.status, "value") else str(r.status),
        "photo_url": r.photo_url,
        "owner_id": r.owner_id,
        "skill": r.skill,
        "created_at": r.created_at.isoformat() if r.created_at else None,
    }


def _request_to_dict(req: ResourceRequest, res: Optional[Resource] = None) -> dict:
    s = to_naive_utc(req.start_time)
    e = to_naive_utc(req.end_time)
    return {
        "id": req.id,
        "requester_id": req.requester_id,
        "requester_name": req.requester.name if req.requester else None,
        "user_name": req.requester.name if req.requester else None,
        "department": req.requester.department if req.requester else None,
        "resource_id": req.resource_id,
        "resource_name": res.name if res else (req.resource.name if req.resource else None),
        "purpose": req.purpose,
        "start_time": s.isoformat() if s else None,
        "end_time": e.isoformat() if e else None,
        "start_formatted": format_datetime_human(s) if s else None,
        "end_formatted": format_datetime_human(e) if e else None,
        "status": req.status.value if hasattr(req.status, "value") else str(req.status),
        "approver_id": req.approver_id,
        "remark": req.remark,
        "created_at": req.created_at.isoformat() if req.created_at else None,
    }


# ── Resources Endpoints ───────────────────────────────────────────────────────

@router.get("/resources")
@router.get("/api/resources")
async def list_resources(
    type: Optional[str] = None,
    capacity: Optional[int] = None,
    status: Optional[str] = None,
    search: Optional[str] = None,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    q = select(Resource)
    if type and type.upper() != "ALL":
        try:
            q = q.where(Resource.type == ResourceType[type.upper()])
        except KeyError:
            pass

    if capacity:
        q = q.where(Resource.capacity >= capacity)

    if status:
        try:
            q = q.where(Resource.status == ResourceStatus[status.upper()])
        except KeyError:
            pass
    else:
        q = q.where(Resource.status == ResourceStatus.ACTIVE)

    if search:
        s = f"%{search.strip()}%"
        q = q.where(or_(Resource.name.ilike(s), Resource.location.ilike(s)))

    q = q.order_by(Resource.name.asc())
    result = await db.execute(q)
    resources = result.scalars().all()

    items = []
    for r in resources:
        d = _resource_to_dict(r)
        d["availability"] = await get_resource_live_availability(db, r)
        items.append(d)
    return items


@router.get("/resources/logs")
@router.get("/api/resources/logs")
async def get_all_resources_logs(
    resource_id: Optional[int] = None,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Returns real-time availability and chronological booking logs for manager and users."""
    if resource_id:
        res = await db.get(Resource, resource_id)
        if not res:
            raise HTTPException(status_code=404, detail="Resource not found")
        data = await get_resource_logs_data(db, res)
        return [data]

    resources = (await db.execute(select(Resource).order_by(Resource.name.asc()))).scalars().all()
    results = []
    for r in resources:
        results.append(await get_resource_logs_data(db, r))
    return results


@router.get("/resources/{resource_id}/logs")
@router.get("/api/resources/{resource_id}/logs")
async def get_single_resource_logs(
    resource_id: int,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    res = await db.get(Resource, resource_id)
    if not res:
        raise HTTPException(status_code=404, detail="Resource not found")
    return await get_resource_logs_data(db, res)


@router.post("/resources/check-conflict")
@router.post("/api/resources/check-conflict")
async def api_check_conflict(
    body: ConflictCheckRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    start = to_naive_utc(body.start_time)
    end = to_naive_utc(body.end_time)
    has_conflict, message = await check_conflict(
        db, body.resource_id, start, end, body.exclude_request_id
    )
    alternatives = []
    if has_conflict:
        res = await db.get(Resource, body.resource_id)
        if res:
            alternatives = await find_alternatives(db, res, start, end)
    return {
        "conflict": has_conflict,
        "has_conflict": has_conflict,
        "conflict_details": message or "",
        "message": message or "Slot is available",
        "alternatives": alternatives,
    }


@router.get("/resources/suggest-alternatives")
@router.get("/api/resources/suggest-alternatives")
async def api_suggest_alternatives(
    start: datetime,
    end: datetime,
    type: Optional[str] = None,
    resource_id: Optional[int] = None,
    capacity: Optional[int] = None,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    start = to_naive_utc(start)
    end = to_naive_utc(end)
    res = None
    if resource_id:
        res = await db.get(Resource, resource_id)
    if not res:
        rtype = ResourceType[type.upper()] if type else ResourceType.CLASSROOM
        res = (await db.execute(select(Resource).where(Resource.type == rtype))).scalars().first()

    if not res:
        return {"alternatives": []}

    alts = await find_alternatives(db, res, start, end, capacity)
    return {"alternatives": alts}


@router.get("/resources/calendar")
@router.get("/api/resources/calendar")
async def global_calendar(
    start: Optional[datetime] = None,
    end: Optional[datetime] = None,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    now = datetime.utcnow()
    window_start = to_naive_utc(start) or (now - timedelta(days=7))
    window_end = to_naive_utc(end) or (now + timedelta(days=30))

    q = (
        select(Allocation)
        .options(
            selectinload(Allocation.resource),
            selectinload(Allocation.request).selectinload(ResourceRequest.requester),
        )
        .where(
            Allocation.status.in_([AllocationStatus.ALLOCATED, "APPROVED"]),
            Allocation.start_time >= window_start,
            Allocation.end_time <= window_end,
        )
    )
    allocs = (await db.execute(q)).scalars().all()

    return [
        {
            "id": a.id,
            "resource_id": a.resource_id,
            "resource_name": a.resource.name if a.resource else "Resource",
            "title": f"{a.resource.name if a.resource else 'Booked'}: {a.request.purpose if a.request and a.request.purpose else 'Reserved'}",
            "department": a.request.requester.department if a.request and a.request.requester else "SRM Campus",
            "start": to_naive_utc(a.start_time).isoformat(),
            "end": to_naive_utc(a.end_time).isoformat(),
            "status": "APPROVED",
            "color": "#4ade80",
        }
        for a in allocs
    ]


@router.get("/resources/{resource_id}/calendar")
@router.get("/api/resources/{resource_id}/calendar")
async def resource_calendar(
    resource_id: int,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    r = await db.get(Resource, resource_id)
    if not r:
        raise HTTPException(status_code=404, detail="Resource not found")

    now = datetime.utcnow()
    start_time = now - timedelta(days=7)
    end_time = now + timedelta(days=30)

    alloc_q = (
        select(Allocation)
        .where(
            Allocation.resource_id == resource_id,
            Allocation.status.in_([AllocationStatus.ALLOCATED, "APPROVED"]),
            Allocation.start_time >= start_time,
            Allocation.end_time <= end_time,
        )
    )
    allocs = (await db.execute(alloc_q)).scalars().all()

    avail_q = select(AvailabilityRule).where(AvailabilityRule.resource_id == resource_id)
    rules = (await db.execute(avail_q)).scalars().all()

    blackout_q = select(BlackoutPeriod).where(
        BlackoutPeriod.resource_id == resource_id,
        BlackoutPeriod.end_at >= now,
    )
    blackouts = (await db.execute(blackout_q)).scalars().all()

    return {
        "resource": _resource_to_dict(r),
        "bookings": [
            {
                "id": a.id,
                "start": to_naive_utc(a.start_time).isoformat(),
                "end": to_naive_utc(a.end_time).isoformat(),
                "status": "APPROVED",
                "color": "#4ade80",
            }
            for a in allocs
        ],
        "availability_rules": [
            {"day_of_week": ar.day_of_week, "start_time": ar.start_time, "end_time": ar.end_time}
            for ar in rules
        ],
        "blackout_periods": [
            {"start_at": to_naive_utc(bp.start_at).isoformat(), "end_at": to_naive_utc(bp.end_at).isoformat(), "reason": bp.reason, "color": "#9ca3af"}
            for bp in blackouts
        ],
    }


# ── Booking Requests ──────────────────────────────────────────────────────────

@router.post("/requests", status_code=201)
@router.post("/api/requests", status_code=201)
@router.post("/resources/requests", status_code=201)
@router.post("/api/resources/requests", status_code=201)
@router.post("/resources/book", status_code=201)
@router.post("/api/resources/book", status_code=201)
async def create_booking_request(
    body: RequestCreate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    start_time = to_naive_utc(body.start_time)
    end_time = to_naive_utc(body.end_time)

    # Run conflict engine check
    has_conflict, message = await check_conflict(db, body.resource_id, start_time, end_time)
    if has_conflict:
        res = await db.get(Resource, body.resource_id)
        alts = []
        if res:
            alts = await find_alternatives(db, res, start_time, end_time, body.expected_capacity)
        return {
            "conflict": True,
            "message": message,
            "alternatives": alts,
        }

    r = await db.get(Resource, body.resource_id)
    if not r:
        raise HTTPException(status_code=404, detail="Resource not found")

    req = ResourceRequest(
        requester_id=current_user.id,
        resource_id=body.resource_id,
        purpose=body.purpose,
        start_time=start_time,
        end_time=end_time,
        status=RequestStatus.PENDING,
    )
    db.add(req)
    await db.flush()

    # Notify all Resource Managers and Super Admins
    mgr_q = select(User).where(User.role.in_([UserRole.RESOURCE_MANAGER, UserRole.SUPER_ADMIN]))
    mgrs = (await db.execute(mgr_q)).scalars().all()
    user_dept = current_user.department or "SRM"

    for mgr in mgrs:
        await emit(
            event="booking.requested",
            payload={
                "id": req.id,
                "resource_name": r.name,
                "requester": current_user.name,
                "start_time": start_time.isoformat(),
                "end_time": end_time.isoformat(),
            },
            db=db,
            user_id=mgr.id,
            actor_id=current_user.id,
            title="New Booking Request",
            message=f"Request for {r.name} by {current_user.name} ({user_dept}) - {format_datetime_human(start_time)}",
            link="/resources",
            entity="ResourceRequest",
            entity_id=req.id,
        )

    await db.commit()
    await db.refresh(req)
    await emit("booking.updated", {"id": req.id, "status": "PENDING", "resource_name": r.name})

    return {
        "conflict": False,
        "id": req.id,
        "status": "PENDING",
        "message": "Booking request submitted successfully for approval.",
    }


@router.get("/requests")
@router.get("/api/requests")
@router.get("/api/resources/requests")
async def list_booking_requests(
    status: Optional[str] = None,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    q = (
        select(ResourceRequest)
        .options(
            selectinload(ResourceRequest.resource),
            selectinload(ResourceRequest.requester),
        )
    )

    role = current_user.role
    if role in (UserRole.STUDENT, UserRole.FACULTY):
        q = q.where(ResourceRequest.requester_id == current_user.id)
    # Resource Managers and Super Admins see all requests campus-wide

    if status and status.upper() != "ALL":
        try:
            q = q.where(ResourceRequest.status == RequestStatus[status.upper()])
        except KeyError:
            pass

    q = q.order_by(ResourceRequest.created_at.desc())
    requests = (await db.execute(q)).scalars().all()
    return [_request_to_dict(req) for req in requests]


@router.patch("/requests/{request_id}")
@router.patch("/api/requests/{request_id}")
@router.patch("/resources/requests/{request_id}")
@router.patch("/api/resources/requests/{request_id}")
@router.post("/requests/{request_id}/action")
@router.post("/api/requests/{request_id}/action")
@router.post("/resources/requests/{request_id}/action")
@router.post("/api/resources/requests/{request_id}/action")
@router.post("/resources/bookings/{request_id}/action")
@router.post("/api/resources/bookings/{request_id}/action")
@router.patch("/resources/bookings/{request_id}/action")
@router.patch("/api/resources/bookings/{request_id}/action")
async def action_booking_request(
    request_id: int,
    body: RequestAction,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    req = await db.get(
        ResourceRequest,
        request_id,
        options=[selectinload(ResourceRequest.resource), selectinload(ResourceRequest.requester)]
    )
    if not req:
        raise HTTPException(status_code=404, detail="Request not found")

    action = body.action.lower()

    # User cancellation
    if action == "cancel":
        if req.requester_id != current_user.id and current_user.role not in (UserRole.SUPER_ADMIN, UserRole.RESOURCE_MANAGER):
            raise HTTPException(status_code=403, detail="Forbidden: You can only cancel your own request")

        if req.status not in (RequestStatus.PENDING, RequestStatus.APPROVED, RequestStatus.ALLOCATED):
            raise HTTPException(status_code=409, detail=f"Cannot cancel a request with status {req.status}")

        req.status = RequestStatus.CANCELLED

        # Free allocation slot immediately (PRD 3.3 Acceptance Criterion 5)
        alloc = (await db.execute(
            select(Allocation).where(Allocation.request_id == req.id)
        )).scalar_one_or_none()
        if alloc:
            alloc.status = AllocationStatus.CANCELLED

        await emit(
            event="booking.updated",
            payload={"id": req.id, "status": "CANCELLED"},
            db=db,
            user_id=req.requester_id,
            actor_id=current_user.id,
            title="Booking Cancelled",
            message=f"Booking for {req.resource.name if req.resource else 'Resource'} was cancelled. Slot is now free.",
            entity="ResourceRequest",
            entity_id=req.id,
        )
        await db.commit()
        return {"status": "CANCELLED", "message": "Booking cancelled and slot freed immediately."}

    # Approvals / Rejections require Resource Manager or Admin
    if current_user.role not in (UserRole.RESOURCE_MANAGER, UserRole.SUPER_ADMIN):
        raise HTTPException(status_code=403, detail="Forbidden: Only Resource Managers or Admins can approve/reject")

    if req.status != RequestStatus.PENDING:
        raise HTTPException(status_code=409, detail=f"Request is no longer pending (current: {req.status})")

    if action == "approve":
        # ATOMIC RE-CHECK (PRD 3.2: Re-run conflict check inside transaction)
        start_time = to_naive_utc(req.start_time)
        end_time = to_naive_utc(req.end_time)
        has_conflict, message = await check_conflict(
            db, req.resource_id, start_time, end_time, exclude_request_id=req.id
        )
        if has_conflict:
            raise HTTPException(
                status_code=409,
                detail=f"Conflict detected: {message}"
            )

        req.status = RequestStatus.ALLOCATED
        req.approver_id = current_user.id
        req.remark = body.remark

        alloc = Allocation(
            request_id=req.id,
            resource_id=req.resource_id,
            start_time=start_time,
            end_time=end_time,
            status=AllocationStatus.ALLOCATED,
        )
        db.add(alloc)

        await emit(
            event="booking.approved",
            payload={"id": req.id, "resource_name": req.resource.name if req.resource else "Resource"},
            db=db,
            user_id=req.requester_id,
            actor_id=current_user.id,
            title="Booking Approved! 🎉",
            message=f"Your booking for {req.resource.name if req.resource else 'Resource'} has been confirmed ({format_datetime_human(start_time)}).",
            link="/resources",
            entity="ResourceRequest",
            entity_id=req.id,
        )

    elif action == "reject":
        req.status = RequestStatus.REJECTED
        req.approver_id = current_user.id
        req.remark = body.remark

        await emit(
            event="booking.rejected",
            payload={"id": req.id},
            db=db,
            user_id=req.requester_id,
            actor_id=current_user.id,
            title="Booking Request Declined",
            message=f"Booking for {req.resource.name if req.resource else 'Resource'} declined. Reason: {body.remark or 'No reason provided'}",
            link="/resources",
            entity="ResourceRequest",
            entity_id=req.id,
        )

    await db.commit()
    await emit("booking.updated", {"id": req.id, "status": req.status.value})
    return {"status": req.status.value, "id": req.id}

