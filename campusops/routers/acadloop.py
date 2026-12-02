"""
AcadLoop Router — Real SRM Student Portal Integration
======================================================
Connects to https://sp.srmist.edu.in using the student's own SRM net ID and
password. Credentials are NEVER persisted — they are used once to obtain a
session cookie, which is stored server-side (in-memory, TTL 30 min) keyed by
user_id. All academic data is fetched live from SRM servers for real.

Endpoints:
  GET/POST /acadloop/portal/captcha  → fetch login page + captcha image
  POST     /acadloop/portal/login    → login with SRM creds + captcha & fetch live data
  POST     /acadloop/sync            → sync endpoint called by CampusOps frontend
  GET      /acadloop/portal/status   → is session alive?
  POST     /acadloop/portal/logout   → destroy session
  GET      /acadloop/attendance      → live attendance + exact bunk calculator
  GET      /acadloop/marks           → live internal marks
  GET      /acadloop/timetable       → live timetable
  GET      /acadloop/profile         → live profile (name, regNo, dept …)
  GET      /acadloop/data            → all of the above merged
  POST     /acadloop/snapshot/save   → save live data as snapshot
  DELETE   /acadloop/data            → clear stored snapshot + session
"""
import asyncio
import json
import math
import secrets
import time
from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from core.auth import get_current_user
from core.database import AcademiaSnapshot, User, get_db
from core.events import emit

# Real SRM Student Portal clients
from acadloop.core.portal_client import PortalSession, PortalClient
from acadloop.services.portal_attendance_service import PortalAttendanceService
from acadloop.services.portal_marks_service import PortalMarksService
from acadloop.services.portal_timetable_service import PortalTimetableService
from acadloop.services.portal_profile_service import PortalProfileService

router = APIRouter(tags=["AcadLoop"])

# In-memory session store
# Maps user_id → {client, cookies, expires_at, logged_in_at, profile}
_SESSIONS: dict = {}
SESSION_TTL = 1800  # seconds (30 mins)

# Pending (pre-login) sessions waiting for captcha submission
_PENDING_SESSIONS: dict = {}


def _get_live_client(user_id: int) -> Optional[PortalClient]:
    """Return an active PortalClient or None if session missing/expired."""
    entry = _SESSIONS.get(user_id)
    if not entry:
        return None
    if time.time() > entry["expires_at"]:
        _SESSIONS.pop(user_id, None)
        return None
    # Refresh TTL on access
    entry["expires_at"] = time.time() + SESSION_TTL
    return entry["client"]


def _store_session(user_id: int, cookies: dict, profile: Optional[dict] = None):
    _SESSIONS[user_id] = {
        "client": PortalClient(cookies=cookies),
        "cookies": cookies,
        "expires_at": time.time() + SESSION_TTL,
        "logged_in_at": datetime.utcnow().isoformat(),
        "profile": profile,
    }


def _destroy_session(user_id: int):
    _SESSIONS.pop(user_id, None)
    _PENDING_SESSIONS.pop(user_id, None)


def _require_session(user_id: int) -> PortalClient:
    client = _get_live_client(user_id)
    if not client:
        raise HTTPException(
            status_code=401,
            detail={
                "reason": "not_logged_in",
                "message": "No active SRM portal session. Please enter your SRM NetID and password to connect live.",
            },
        )
    return client


# ── Bunk Calculation Formula (PRD 5.2 & 6.2) ──────────────────────────────────

def compute_attendance_item(c: dict) -> dict:
    """Apply exact bunk/needed formulas to a raw course attendance dict."""
    conducted = int(c.get("conducted", 0) or 0)
    absent = int(c.get("absent", 0) or 0)
    attended_raw = c.get("attended") if c.get("attended") is not None else c.get("present")
    if attended_raw is not None:
        attended = int(attended_raw)
    else:
        attended = max(0, conducted - absent)

    pct_raw = c.get("percent") if c.get("percent") is not None else c.get("percentage")
    if pct_raw is not None:
        try:
            pct = float(pct_raw)
        except (ValueError, TypeError):
            pct = round((attended / conducted * 100), 1) if conducted > 0 else 100.0
    else:
        pct = round((attended / conducted * 100), 1) if conducted > 0 else 100.0

    if pct >= 75.0:
        bunkable = math.floor((attended - 0.75 * conducted) / 0.75) if conducted > 0 else 0
        needed = 0
        status = "safe"
        bunk_advice = (
            f"You can skip {bunkable} more class{'es' if bunkable != 1 else ''}"
            if bunkable > 0
            else "On track — cannot skip without dropping below 75%"
        )
    else:
        bunkable = 0
        needed = math.ceil((0.75 * conducted - attended) / 0.25) if conducted > 0 else 0
        status = "warning" if pct >= 65.0 else "critical"
        bunk_advice = f"Attend next {needed} class{'es' if needed != 1 else ''} to reach 75%"

    course_name = c.get("course") or c.get("title") or c.get("name") or "Course"
    course_code = c.get("code") or c.get("course_code") or c.get("courseCode") or "—"

    return {
        "course": course_name,
        "title": course_name,
        "code": course_code,
        "course_code": course_code,
        "category": c.get("category") or c.get("type") or "Theory",
        "slot": c.get("slot", ""),
        "faculty": c.get("faculty", ""),
        "conducted": conducted,
        "attended": attended,
        "absent": absent,
        "percent": pct,
        "percentage": pct,
        "status": status,
        "bunkable": max(0, bunkable),
        "needed": max(0, needed),
        "bunk_advice": bunk_advice,
        "advice": bunk_advice,
    }


def format_marks_item(m: dict) -> dict:
    """Format a single marks item with both AcadLoop and SRM Portal keys."""
    course = m.get("course") or m.get("title") or "Course"
    code = m.get("code") or m.get("courseCode") or ""
    total = m.get("total") if m.get("total") is not None else m.get("totalMarkGot")
    max_total = m.get("max_total") or m.get("totalMaxMarks") or 100

    assessments = m.get("assessments") or m.get("tests") or []
    tests = []
    for t in assessments:
        t_name = t.get("name") or t.get("title") or "Assessment"
        t_scored = t.get("scored") if t.get("scored") is not None else t.get("marks")
        t_max = t.get("max") if t.get("max") is not None else t.get("total")
        tests.append({
            "name": t_name,
            "title": t_name,
            "scored": t_scored,
            "marks": t_scored,
            "max": t_max,
            "total": t_max,
        })

    return {
        "course": course,
        "title": course,
        "code": code,
        "courseCode": code,
        "type": m.get("type", "Theory"),
        "total": total,
        "totalMarkGot": total,
        "max_total": max_total,
        "totalMaxMarks": max_total,
        "tests": tests,
        "assessments": tests,
    }


# ── Live Fetch and Sync Routine ───────────────────────────────────────────────

async def _fetch_all_live_portal_data(
    client: PortalClient,
    current_user: User,
    db: AsyncSession,
) -> dict:
    """
    Fetches real-time academic records directly from SRM Student Portal:
    Profile, Attendance, Internal Marks, and Timetable.
    Updates the current user profile in the database and persists a snapshot.
    """
    now = datetime.utcnow().isoformat()

    async def _fetch_profile():
        try:
            html = await client.get_profile_html()
            return PortalProfileService.parse(html) if html else None
        except Exception:
            return None

    async def _fetch_att():
        try:
            html = await client.get_attendance_html()
            if html:
                raw, m = PortalAttendanceService.parse(html)
                return [compute_attendance_item(c) for c in raw], m, html
        except Exception:
            pass
        return [], [], None

    async def _fetch_tt():
        try:
            html = await client.get_timetable_html()
            if html:
                sched, cmap = PortalTimetableService.parse(html)
                flat = []
                for day_name, slots in sched.items():
                    for time_slot, entry in slots.items():
                        flat.append({"day": day_name, "slot": time_slot, **entry})
                return flat, sched, cmap
        except Exception:
            pass
        return [], {}, {}

    profile_task = asyncio.create_task(_fetch_profile())
    att_task = asyncio.create_task(_fetch_att())
    tt_task = asyncio.create_task(_fetch_tt())

    profile = await profile_task
    courses, monthly, att_html = await att_task
    timetable_list, schedule, course_map = await tt_task

    # Fetch marks using the attendance HTML (if available) to merge course codes
    raw_marks = await client.get_marks_data(att_html=att_html)
    marks = [format_marks_item(m) for m in (raw_marks or [])]

    # Update User Profile in DB with real SRM credentials (PRD: show profile given by SRM)
    if profile:
        updated = False
        if profile.get("name") and profile["name"] != current_user.name:
            current_user.name = profile["name"]
            updated = True
        if profile.get("regNo") and profile["regNo"] != current_user.reg_no_or_staff_id:
            current_user.reg_no_or_staff_id = profile["regNo"]
            updated = True
        if profile.get("dept") and profile["dept"] != current_user.department:
            current_user.department = profile["dept"]
            updated = True
        if updated:
            db.add(current_user)

    # Persist live snapshot
    payload = {
        "attendance": courses,
        "courses": courses,
        "marks": marks,
        "timetable": timetable_list,
        "schedule": schedule,
        "profile": profile,
        "monthly": monthly,
        "syncedAt": now,
        "mode": "live",
    }

    snap = AcademiaSnapshot(
        user_id=current_user.id,
        kind="full",
        payload_json=json.dumps(payload),
        source_mode="live",
    )
    db.add(snap)

    # Low attendance alert check
    low = [c for c in courses if c.get("percent", 100) < 75.0]
    if low:
        names = ", ".join(c["course"] for c in low)
        await emit(
            event="attendance.warning",
            payload={"low_courses": low},
            db=db,
            user_id=current_user.id,
            title="⚠️ Low Attendance Alert",
            message=f"Attendance below 75% in: {names}. Review bunk planner.",
            link="/acadloop/attendance",
            entity="AcademiaSnapshot",
        )

    await db.commit()

    return {
        "ok": True,
        "success": True,
        "source": "live",
        "profile": profile,
        "courses": courses,
        "attendance": courses,
        "monthly": monthly,
        "marks": marks,
        "timetable": timetable_list,
        "schedule": schedule,
        "synced_at": now,
    }


# ── Portal Login & Captcha Flow ───────────────────────────────────────────────

@router.get("/acadloop/portal/captcha")
@router.post("/acadloop/portal/captcha")
@router.get("/api/acadloop/portal/captcha")
@router.post("/api/acadloop/portal/captcha")
async def get_captcha(current_user: User = Depends(get_current_user)):
    """
    Loads fresh captcha from https://sp.srmist.edu.in.
    Returns captcha image data-URL and session token so the client can submit it.
    """
    session = PortalSession()
    try:
        result = await session.load_captcha()
    except Exception as e:
        raise HTTPException(status_code=503, detail=f"SRM Student Portal unavailable: {e}")

    sid = secrets.token_hex(8)
    _PENDING_SESSIONS[sid] = session
    _PENDING_SESSIONS[current_user.id] = session

    # Keep memory clean
    if len(_PENDING_SESSIONS) > 50:
        for k in list(_PENDING_SESSIONS.keys())[:15]:
            _PENDING_SESSIONS.pop(k, None)

    return {
        "ok": True,
        "session": sid,
        "cdigest": sid,
        "captcha_image": result.get("captcha_image"),
        "image": result.get("captcha_image"),
        "captcha_text_exposed": result.get("captcha_text_exposed"),
        "captcha_required": True,
    }


class PortalLoginBody(BaseModel):
    username: str
    password: str
    captcha: Optional[str] = ""
    cdigest: Optional[str] = None


@router.post("/acadloop/portal/login")
@router.post("/api/acadloop/portal/login")
async def portal_login(
    body: PortalLoginBody,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Authenticate with the SRM Student Portal using student NetID + password.
    Credentials are NEVER stored. On success, session cookies are kept in-memory
    and all real SRM academic data is immediately retrieved and returned.
    """
    session = None
    if body.cdigest:
        session = _PENDING_SESSIONS.pop(body.cdigest, None)
    if not session:
        session = _PENDING_SESSIONS.pop(current_user.id, None)
    if not session:
        session = PortalSession()
        await session.load_captcha()

    netid = body.username.strip().split("@")[0]
    password = body.password or ""
    captcha_val = (body.captcha or "").strip()

    if not captcha_val and session.exposed_captcha_text:
        captcha_val = session.exposed_captcha_text

    result = await session.login(
        username=netid,
        password=password,
        captcha=captcha_val,
    )

    if not result.get("ok"):
        reason = result.get("reason", "login_failed")
        message = result.get("message", "Login failed")

        fresh_session = PortalSession()
        fresh_info = {}
        try:
            fresh_info = await fresh_session.load_captcha()
        except Exception:
            pass
        new_sid = secrets.token_hex(8)
        _PENDING_SESSIONS[new_sid] = fresh_session
        _PENDING_SESSIONS[current_user.id] = fresh_session

        detail = {
            "ok": False,
            "reason": reason,
            "message": message,
            "cdigest": new_sid,
            "captcha_image": fresh_info.get("captcha_image"),
        }
        if reason == "wrong_captcha":
            raise HTTPException(status_code=422, detail=detail)
        if reason == "account_locked":
            raise HTTPException(status_code=403, detail=detail)
        raise HTTPException(status_code=401, detail=detail)

    # Successful login: store session client
    client = PortalClient(cookies=result.get("cookies", {}))
    _store_session(current_user.id, result.get("cookies", {}))

    # Fetch live data directly from SRM servers
    data = await _fetch_all_live_portal_data(client, current_user, db)
    return data


# ── Unified Sync Endpoint (matching Frontend CAMPUSOPS_API.syncAcadLoop) ──────

class SyncBody(BaseModel):
    username: Optional[str] = None
    password: Optional[str] = None
    captcha: Optional[str] = ""
    cdigest: Optional[str] = None


@router.post("/acadloop/sync")
@router.post("/api/acadloop/sync")
async def sync_acadloop(
    body: Optional[SyncBody] = None,
    mode: str = Query("live"),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Sync endpoint called by the CampusOps frontend.
    When mode='live' and credentials provided, authenticates to SRM servers,
    fetches live data, and returns real SRM profile, attendance, marks, and timetable.
    """
    if mode == "live" or (body and body.username and body.password):
        if not body or not body.username or not body.password:
            # Check if user already has an active session
            client = _get_live_client(current_user.id)
            if client:
                data = await _fetch_all_live_portal_data(client, current_user, db)
                return data
            raise HTTPException(
                status_code=400,
                detail="NetID and password are required to connect to SRM Student Portal live.",
            )

        # Authenticate live
        login_body = PortalLoginBody(
            username=body.username,
            password=body.password,
            captcha=body.captcha or "",
            cdigest=body.cdigest,
        )
        return await portal_login(login_body, current_user, db)

    # If demo mode is requested, inform student that real SRM portal login is required
    raise HTTPException(
        status_code=400,
        detail="Please enter your SRM NetID and password to connect live to the SRM database.",
    )


@router.get("/acadloop/portal/status")
@router.get("/api/acadloop/portal/status")
async def portal_status(current_user: User = Depends(get_current_user)):
    """Returns whether the user currently has an active SRM portal session."""
    client = _get_live_client(current_user.id)
    if not client:
        return {"logged_in": False}
    entry = _SESSIONS.get(current_user.id, {})
    expires_in = max(0, int(entry.get("expires_at", 0) - time.time()))
    return {
        "logged_in": True,
        "logged_in_at": entry.get("logged_in_at"),
        "expires_in_seconds": expires_in,
        "profile": entry.get("profile"),
    }


@router.post("/acadloop/portal/logout")
@router.post("/api/acadloop/portal/logout")
async def portal_logout(current_user: User = Depends(get_current_user)):
    """Destroys the in-memory session cookie immediately."""
    _destroy_session(current_user.id)
    return {"ok": True, "message": "Portal session ended."}


# ── Live Academic Data Endpoints ──────────────────────────────────────────────

@router.get("/acadloop/profile")
@router.get("/api/acadloop/profile")
async def get_profile(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Fetch and return the student's personal profile from SRM portal."""
    client = _get_live_client(current_user.id)
    if client:
        html = await client.get_profile_html()
        if html:
            profile = PortalProfileService.parse(html)
            if profile:
                return {"ok": True, "source": "live", "profile": profile}

    # Snapshot fallback (only if previously synced live)
    snap = (await db.execute(
        select(AcademiaSnapshot)
        .where(AcademiaSnapshot.user_id == current_user.id)
        .order_by(AcademiaSnapshot.synced_at.desc())
    )).scalars().first()

    if snap:
        try:
            payload = json.loads(snap.payload_json)
            profile = payload.get("profile")
            if profile:
                return {"ok": True, "source": snap.source_mode, "profile": profile}
        except Exception:
            pass

    raise HTTPException(
        status_code=401,
        detail="No active SRM portal session. Please connect live using your SRM NetID and password.",
    )


@router.get("/acadloop/attendance")
@router.get("/api/acadloop/attendance")
async def get_attendance(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Fetch live attendance from SRM portal and apply the bunk calculator.
    Falls back to the user's real saved snapshot if the live session expired.
    """
    client = _get_live_client(current_user.id)

    if client:
        html = await client.get_attendance_html()
        if html:
            raw_courses, monthly = PortalAttendanceService.parse(html)
            courses = [compute_attendance_item(c) for c in raw_courses]
            return {
                "ok": True,
                "source": "live",
                "courses": courses,
                "attendance": courses,
                "monthly": monthly,
                "synced_at": datetime.utcnow().isoformat(),
            }

    # Snapshot fallback
    snap = (await db.execute(
        select(AcademiaSnapshot)
        .where(AcademiaSnapshot.user_id == current_user.id)
        .order_by(AcademiaSnapshot.synced_at.desc())
    )).scalars().first()

    if snap:
        try:
            payload = json.loads(snap.payload_json)
            courses = payload.get("attendance", []) or payload.get("courses", [])
            return {
                "ok": True,
                "source": snap.source_mode or "snapshot",
                "courses": courses,
                "attendance": courses,
                "monthly": payload.get("monthly", []),
                "synced_at": snap.synced_at.isoformat(),
            }
        except Exception:
            pass

    raise HTTPException(
        status_code=401,
        detail="No active SRM portal session. Please enter your SRM NetID and password to connect live.",
    )


@router.get("/acadloop/marks")
@router.get("/api/acadloop/marks")
async def get_marks(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Fetch live internal marks directly from SRM portal."""
    client = _get_live_client(current_user.id)

    if client:
        att_html = await client.get_attendance_html()
        raw_marks = await client.get_marks_data(att_html=att_html)
        if raw_marks is not None:
            marks = [format_marks_item(m) for m in raw_marks]
            return {
                "ok": True,
                "source": "live",
                "marks": marks,
                "synced_at": datetime.utcnow().isoformat(),
            }

    # Snapshot fallback
    snap = (await db.execute(
        select(AcademiaSnapshot)
        .where(AcademiaSnapshot.user_id == current_user.id)
        .order_by(AcademiaSnapshot.synced_at.desc())
    )).scalars().first()

    if snap:
        try:
            payload = json.loads(snap.payload_json)
            marks = payload.get("marks", [])
            return {
                "ok": True,
                "source": snap.source_mode or "snapshot",
                "marks": marks,
                "synced_at": snap.synced_at.isoformat(),
            }
        except Exception:
            pass

    raise HTTPException(
        status_code=401,
        detail="No active SRM portal session. Please enter your SRM NetID and password to connect live.",
    )


@router.get("/acadloop/timetable")
@router.get("/api/acadloop/timetable")
async def get_timetable(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Fetch live timetable from SRM portal."""
    client = _get_live_client(current_user.id)

    if client:
        html = await client.get_timetable_html()
        if html:
            schedule, course_map = PortalTimetableService.parse(html)
            timetable_list = []
            for day_name, slots in schedule.items():
                for time_slot, entry in slots.items():
                    timetable_list.append({"day": day_name, "slot": time_slot, **entry})
            return {
                "ok": True,
                "source": "live",
                "timetable": timetable_list,
                "schedule": schedule,
                "course_map": course_map,
                "synced_at": datetime.utcnow().isoformat(),
            }

    # Snapshot fallback
    snap = (await db.execute(
        select(AcademiaSnapshot)
        .where(AcademiaSnapshot.user_id == current_user.id)
        .order_by(AcademiaSnapshot.synced_at.desc())
    )).scalars().first()

    if snap:
        try:
            payload = json.loads(snap.payload_json)
            return {
                "ok": True,
                "source": snap.source_mode or "snapshot",
                "timetable": payload.get("timetable", []),
                "schedule": payload.get("schedule", {}),
                "synced_at": snap.synced_at.isoformat(),
            }
        except Exception:
            pass

    raise HTTPException(
        status_code=401,
        detail="No active SRM portal session. Please enter your SRM NetID and password to connect live.",
    )


@router.get("/acadloop/data")
@router.get("/api/acadloop/data")
async def get_acadloop_data(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Aggregated endpoint — returns profile, attendance, marks, and timetable
    in one call. Uses the live SRM session if available, otherwise the last
    saved snapshot.
    """
    client = _get_live_client(current_user.id)
    if client:
        return await _fetch_all_live_portal_data(client, current_user, db)

    # Snapshot fallback
    snap = (await db.execute(
        select(AcademiaSnapshot)
        .where(AcademiaSnapshot.user_id == current_user.id)
        .order_by(AcademiaSnapshot.synced_at.desc())
    )).scalars().first()

    if snap:
        try:
            payload = json.loads(snap.payload_json)
            return {
                "ok": True,
                "source": snap.source_mode or "snapshot",
                "logged_in": False,
                "profile": payload.get("profile"),
                "attendance": payload.get("attendance", []),
                "courses": payload.get("courses", []),
                "monthly": payload.get("monthly", []),
                "marks": payload.get("marks", []),
                "timetable": payload.get("timetable", []),
                "schedule": payload.get("schedule", {}),
                "synced_at": snap.synced_at.isoformat(),
            }
        except Exception:
            pass

    return {
        "ok": False,
        "logged_in": False,
        "source": "none",
        "message": "No active SRM portal session or saved data. Please connect live.",
        "profile": None,
        "attendance": [],
        "courses": [],
        "monthly": [],
        "marks": [],
        "timetable": [],
        "schedule": {},
    }


@router.delete("/acadloop/data")
@router.delete("/api/acadloop/data")
async def delete_acadloop_data(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Destroys the in-memory session and clears all stored snapshots."""
    _destroy_session(current_user.id)
    await db.execute(
        delete(AcademiaSnapshot).where(AcademiaSnapshot.user_id == current_user.id)
    )
    await db.commit()
    return {"ok": True, "message": "Portal session ended and all academic data cleared."}


@router.post("/acadloop/snapshot/save")
@router.post("/api/acadloop/snapshot/save")
async def save_snapshot(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Forces a live fetch from the SRM portal session and persists it as a snapshot.
    """
    client = _require_session(current_user.id)
    data = await _fetch_all_live_portal_data(client, current_user, db)
    return {
        "ok": True,
        "message": "Snapshot saved successfully from live SRM servers.",
        "synced_at": data.get("synced_at"),
        "profile": data.get("profile"),
        "courses_saved": len(data.get("courses", [])),
        "marks_subjects": len(data.get("marks", [])),
        "timetable_slots": len(data.get("timetable", [])),
    }
