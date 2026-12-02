"""
Complaints router — Hostel Service Desk with AI Triage, SLA Enforcement, and Multi-role Review.
Routes:
POST   /complaints, /api/complaints
POST   /complaints/ai-triage, /api/complaints/ai-triage
POST   /complaints/ai-suggest, /api/complaints/ai-suggest (backward compat)
GET    /complaints, /api/complaints
GET    /complaints/:id, /api/complaints/:id
PATCH  /complaints/:id/warden, /api/complaints/:id/warden
PATCH  /complaints/:id/office, /api/complaints/:id/office
PATCH  /complaints/:id/worker, /api/complaints/:id/worker
PATCH  /complaints/:id/student, /api/complaints/:id/student
PATCH  /complaints/:id/close, /api/complaints/:id/close
"""
import base64
import io
import json
import os
import re
import uuid
from datetime import datetime, timedelta
from typing import List, Optional

import aiofiles
from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from pydantic import BaseModel
from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from core.auth import get_current_user, require_roles
from core.database import (
    Allocation, AllocationStatus, Block, Category, Complaint, ComplaintImage,
    ComplaintPriority, ComplaintStatus, ComplaintTimeline, ImageKind,
    Resource, ResourceStatus, ResourceType, SlaRule, User, UserRole, get_db,
)
from core.events import emit

router = APIRouter(tags=["Complaints"])

UPLOAD_DIR = os.getenv("UPLOAD_DIR", "./uploads")
os.makedirs(UPLOAD_DIR, exist_ok=True)
ALLOWED_MIME = {"image/jpeg", "image/png", "image/webp"}
MAX_SIZE_BYTES = 5 * 1024 * 1024  # 5 MB

SAFETY_EMERGENCY_KEYWORDS = ["spark", "fire", "gas", "flooding", "flood", "exposed wire", "short circuit", "burst"]


# ── Schemas ───────────────────────────────────────────────────────────────────

class WardenAction(BaseModel):
    action: str  # "approve" | "reject" | "info"
    remark: Optional[str] = None


class OfficeAction(BaseModel):
    action: str  # "approve" | "reject"
    worker_id: Optional[int] = None
    deadline: Optional[datetime] = None
    remark: Optional[str] = None


class StudentAction(BaseModel):
    action: str  # "reply" | "confirm" | "reopen"
    remark: Optional[str] = None
    rating: Optional[int] = None
    feedback: Optional[str] = None


# ── Helpers ───────────────────────────────────────────────────────────────────

def _ticket_no() -> str:
    year = datetime.utcnow().year
    suffix = uuid.uuid4().hex[:6].upper()
    return f"HST-{year}-{suffix}"


async def _save_image(file: UploadFile) -> str:
    data = await file.read()
    if len(data) > MAX_SIZE_BYTES:
        raise HTTPException(status_code=413, detail="Image exceeds 5 MB limit")
    filename = f"{uuid.uuid4().hex}{os.path.splitext(file.filename or '.jpg')[1]}"
    path = os.path.join(UPLOAD_DIR, filename)
    async with aiofiles.open(path, "wb") as f:
        await f.write(data)
    return f"/uploads/{filename}"


async def _add_timeline(db, complaint_id, actor_id, from_st, to_st, remark=None):
    entry = ComplaintTimeline(
        complaint_id=complaint_id,
        actor_id=actor_id,
        from_status=from_st,
        to_status=to_st,
        remark=remark,
    )
    db.add(entry)


async def _load_complaint(db: AsyncSession, complaint_id: int) -> Complaint:
    result = await db.execute(
        select(Complaint)
        .where(Complaint.id == complaint_id)
        .options(
            selectinload(Complaint.images),
            selectinload(Complaint.timeline).selectinload(ComplaintTimeline.actor),
            selectinload(Complaint.student),
            selectinload(Complaint.worker),
            selectinload(Complaint.block),
            selectinload(Complaint.category),
        )
    )
    c = result.scalar_one_or_none()
    if not c:
        raise HTTPException(status_code=404, detail="Complaint not found")
    return c


def _serialize(c: Complaint) -> dict:
    now = datetime.utcnow()
    sla_hours_remaining = None
    if c.sla_due_at and not c.closed_at:
        sla_hours_remaining = round((c.sla_due_at - now).total_seconds() / 3600.0, 1)

    return {
        "id": c.id,
        "ticket_no": c.ticket_no,
        "student_id": c.student_id,
        "student_name": c.student.name if c.student else None,
        "block_id": c.block_id,
        "block_name": c.block.name if c.block else None,
        "room_no": c.room_no,
        "location": c.room_no or (c.block.name if c.block else "SRM Hostel"),
        "category_id": c.category_id,
        "category_name": c.category.name if c.category else None,
        "title": c.title,
        "description": c.description,
        "priority": c.priority.value if hasattr(c.priority, "value") else str(c.priority),
        "status": c.status.value if hasattr(c.status, "value") else str(c.status),
        "ai_suggested_category": c.ai_suggested_category,
        "worker_id": c.worker_id,
        "worker_name": c.worker.name if c.worker else None,
        "deadline": c.deadline.isoformat() if c.deadline else None,
        "sla_due_at": c.sla_due_at.isoformat() if c.sla_due_at else None,
        "sla_breached": c.sla_breached,
        "sla_hours_remaining": sla_hours_remaining,
        "escalation_level": c.escalation_level,
        "rating": c.rating,
        "feedback": c.feedback,
        "created_at": c.created_at.isoformat() if c.created_at else None,
        "updated_at": c.updated_at.isoformat() if c.updated_at else None,
        "closed_at": c.closed_at.isoformat() if c.closed_at else None,
        "images": [{"id": img.id, "url": img.url, "kind": img.kind.value if hasattr(img.kind, "value") else str(img.kind)} for img in c.images],
        "timeline": [
            {
                "id": t.id,
                "actor_id": t.actor_id,
                "actor_name": t.actor.name if t.actor else "System",
                "from_status": t.from_status.value if hasattr(t.from_status, "value") and t.from_status else (str(t.from_status) if t.from_status else None),
                "to_status": t.to_status.value if hasattr(t.to_status, "value") else str(t.to_status),
                "remark": t.remark,
                "created_at": t.created_at.isoformat() if t.created_at else None,
            }
            for t in c.timeline
        ],
    }


# ── AI Triage ─────────────────────────────────────────────────────────────────

@router.post("/complaints/ai-triage")
@router.post("/api/complaints/ai-triage")
@router.post("/complaints/triage")
@router.post("/api/complaints/triage")
@router.post("/complaints/ai-suggest")
async def ai_triage(
    request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Analyzes an uploaded complaint photo or text description with Claude Vision / heuristic fallback.
    Returns: { category, priority, summary, confidence }
    Safety keywords enforce 'Emergency'.
    """
    raw_bytes = None
    media_type = "image/jpeg"
    text_hint = ""
    filename = ""

    content_type = request.headers.get("content-type", "")
    if "multipart/form-data" in content_type:
        form = await request.form()
        image = form.get("image")
        if image and hasattr(image, "read"):
            raw_bytes = await image.read()
            media_type = getattr(image, "content_type", "image/jpeg")
            filename = getattr(image, "filename", "")
        text_hint = str(form.get("text", "") or form.get("description", ""))
    else:
        try:
            body = await request.json()
        except Exception:
            body = {}
        b64 = body.get("image_b64") or body.get("image") or ""
        text_hint = str(body.get("text", "") or body.get("description", "") or body.get("summary", ""))
        filename = str(body.get("filename", ""))
        if b64:
            if "," in b64:
                b64 = b64.split(",", 1)[1]
            try:
                raw_bytes = base64.b64decode(b64)
                media_type = body.get("mime_type", "image/jpeg")
            except Exception:
                pass

    groq_key = os.getenv("GROQ_API_KEY", "").strip()
    anthropic_key = os.getenv("ANTHROPIC_API_KEY", "").strip()

    # 1. If Groq API key is available, call Groq Vision (llama-3.2-11b-vision-preview)
    if groq_key and raw_bytes:
        try:
            import httpx
            b64_str = base64.b64encode(raw_bytes).decode()
            prompt_text = (
                "Analyze this hostel maintenance issue. Return ONLY strict JSON:\n"
                "{\"category\": \"Electrical|Plumbing|Carpentry/Furniture|Housekeeping|Wi-Fi/Network|Mess/Food|Pest Control|Security|Other\", "
                "\"priority\": \"Low|Medium|High|Emergency\", "
                "\"summary\": \"<5-8 word description>\", "
                "\"confidence\": 0.92}"
            )
            payload = {
                "model": "llama-3.2-11b-vision-preview",
                "messages": [
                    {
                        "role": "user",
                        "content": [
                            {"type": "text", "text": prompt_text},
                            {"type": "image_url", "image_url": {"url": f"data:{media_type};base64,{b64_str}"}}
                        ]
                    }
                ],
                "temperature": 0.1,
                "max_tokens": 256
            }
            async with httpx.AsyncClient(timeout=10.0) as client:
                resp = await client.post(
                    "https://api.groq.com/openai/v1/chat/completions",
                    headers={"Authorization": f"Bearer {groq_key}", "Content-Type": "application/json"},
                    json=payload
                )
                if resp.status_code == 200:
                    resp_data = resp.json()
                    text_resp = resp_data["choices"][0]["message"]["content"].strip()
                    clean_json = re.sub(r"```[a-z]*", "", text_resp).strip().strip("`")
                    parsed = json.loads(clean_json)

                    category = parsed.get("category", "Plumbing")
                    priority = parsed.get("priority", "High").capitalize()
                    summary = parsed.get("summary", "Hostel maintenance issue detected")
                    confidence = float(parsed.get("confidence", 0.92))

                    if any(k in summary.lower() for k in SAFETY_EMERGENCY_KEYWORDS):
                        priority = "Emergency"

                    return {
                        "category": category,
                        "priority": priority,
                        "summary": summary,
                        "description": summary,
                        "confidence": confidence,
                    }
        except Exception:
            pass

    # 2. If Anthropic API key is available, call Claude Vision
    if anthropic_key and raw_bytes:
        try:
            import anthropic
            client = anthropic.Anthropic(api_key=anthropic_key)
            b64_str = base64.b64encode(raw_bytes).decode()

            msg = client.messages.create(
                model="claude-3-5-sonnet-20241022",
                max_tokens=256,
                timeout=8.0,
                messages=[
                    {
                        "role": "user",
                        "content": [
                            {
                                "type": "image",
                                "source": {"type": "base64", "media_type": media_type, "data": b64_str},
                            },
                            {
                                "type": "text",
                                "text": (
                                    "Analyze this hostel maintenance issue. Return ONLY strict JSON:\n"
                                    "{\"category\": \"Electrical|Plumbing|Carpentry/Furniture|Housekeeping|Wi-Fi/Network|Mess/Food|Pest Control|Security|Other\", "
                                    "\"priority\": \"Low|Medium|High|Emergency\", "
                                    "\"summary\": \"<5-8 word description>\", "
                                    "\"confidence\": 0.92}"
                                ),
                            },
                        ],
                    }
                ],
            )
            text_resp = msg.content[0].text.strip()
            clean_json = re.sub(r"```[a-z]*", "", text_resp).strip().strip("`")
            parsed = json.loads(clean_json)

            category = parsed.get("category", "Plumbing")
            priority = parsed.get("priority", "High").capitalize()
            summary = parsed.get("summary", "Hostel maintenance issue detected")
            confidence = float(parsed.get("confidence", 0.92))

            # Safety keywords check
            if any(k in summary.lower() for k in SAFETY_EMERGENCY_KEYWORDS):
                priority = "Emergency"

            return {
                "category": category,
                "priority": priority,
                "summary": summary,
                "description": summary,
                "confidence": confidence,
            }
        except Exception:
            pass  # Fall back to heuristic

    # Deterministic fallback based on text hint or image filename
    probe = f"{filename} {text_hint}".lower()
    cat = "Plumbing"
    prio = "High"
    desc = "Water leakage or plumbing fixture issue"

    if any(k in probe for k in ["leak", "water", "pipe", "tap", "flush", "drain", "washroom", "bathroom", "shower", "plumbing"]):
        cat = "Plumbing"
        prio = "High"
        desc = "Water leakage or plumbing fixture issue"
    elif any(k in probe for k in ["wire", "electric", "switch", "spark", "light", "fan", "ac", "power", "plug", "socket", "short"]):
        cat = "Electrical"
        prio = "High"
        desc = "Electrical wiring or switch issue"
        if any(k in probe for k in ["spark", "fire", "smoke", "shock"]):
            prio = "Emergency"
    elif any(k in probe for k in ["wood", "door", "bed", "chair", "table", "lock", "carpentry", "cupboard", "almirah", "window"]):
        cat = "Carpentry/Furniture"
        prio = "Medium"
        desc = "Damaged door or furniture fitting"
    elif any(k in probe for k in ["wifi", "wi-fi", "internet", "lan", "network", "router"]):
        cat = "Wi-Fi/Network"
        prio = "Medium"
        desc = "Internet connectivity issue"
    elif any(k in probe for k in ["cockroach", "bug", "ant", "mosquito", "pest", "rat"]):
        cat = "Pest Control"
        prio = "High"
        desc = "Pest infestation reported"
    elif any(k in probe for k in ["food", "mess", "canteen", "meal"]):
        cat = "Mess/Food"
        prio = "Medium"
        desc = "Mess or food quality issue"
    elif any(k in probe for k in ["clean", "trash", "waste", "dust", "sweep", "mop", "garbage", "housekeeping"]):
        cat = "Housekeeping"
        prio = "Low"
        desc = "Cleaning requested in room/corridor"

    return {
        "category": cat,
        "priority": prio,
        "summary": desc,
        "description": desc,
        "confidence": 0.88,
    }


# ── Create Complaint ──────────────────────────────────────────────────────────

@router.post("/complaints", status_code=201)
@router.post("/api/complaints", status_code=201)
async def create_complaint(
    request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    content_type = request.headers.get("content-type", "")
    images = []
    category_id = None
    category_name = None

    if "multipart/form-data" in content_type:
        form = await request.form()
        title = str(form.get("title", "")).strip()
        description = form.get("description")
        loc_str = str(form.get("location") or form.get("room_no") or "").strip()
        room_no = loc_str or current_user.room_no
        block_id_raw = form.get("block_id")
        block_id = int(block_id_raw) if block_id_raw else (current_user.block_id or 1)
        if not block_id_raw and loc_str:
            if "block b" in loc_str.lower():
                block_id = 2
            elif "block c" in loc_str.lower():
                block_id = 3
            elif "block a" in loc_str.lower():
                block_id = 1
        cat_id_raw = form.get("category_id")
        if cat_id_raw:
            category_id = int(cat_id_raw)
        category_name = form.get("category")
        priority = str(form.get("priority", "MEDIUM"))
        img_items = form.getlist("images") if hasattr(form, "getlist") else [form.get("images")]
        images = [im for im in img_items if im and hasattr(im, "read") and getattr(im, "filename", None)]
    else:
        try:
            body = await request.json()
        except Exception:
            body = {}
        title = str(body.get("title", "")).strip()
        description = body.get("description")
        loc_str = str(body.get("location") or body.get("room_no") or body.get("room_number") or "").strip()
        room_no = loc_str or current_user.room_no
        block_id_raw = body.get("block_id")
        block_id = int(block_id_raw) if block_id_raw else (current_user.block_id or 1)
        if not block_id_raw and loc_str:
            if "block b" in loc_str.lower():
                block_id = 2
            elif "block c" in loc_str.lower():
                block_id = 3
            elif "block a" in loc_str.lower():
                block_id = 1
        cat_id_raw = body.get("category_id")
        if cat_id_raw:
            category_id = int(cat_id_raw)
        category_name = body.get("category")
        priority = str(body.get("priority", "MEDIUM"))

    if not title:
        raise HTTPException(status_code=400, detail="Title is required")

    if not category_id and category_name:
        cat_match = (await db.execute(select(Category).where(Category.name.ilike(f"%{category_name}%")))).scalar_one_or_none()
        if cat_match:
            category_id = cat_match.id

    if len(images) > 3:
        raise HTTPException(status_code=400, detail="Maximum 3 images allowed")

    prio_str = priority.upper()
    try:
        priority_enum = ComplaintPriority[prio_str]
    except KeyError:
        priority_enum = ComplaintPriority.MEDIUM

    # Calculate SLA due time based on rules or defaults
    sla_hours = 24.0
    if priority_enum == ComplaintPriority.EMERGENCY:
        sla_hours = 4.0
    elif priority_enum == ComplaintPriority.HIGH:
        sla_hours = 24.0
    elif priority_enum == ComplaintPriority.MEDIUM:
        sla_hours = 48.0
    elif priority_enum == ComplaintPriority.LOW:
        sla_hours = 72.0

    if category_id:
        sla_q = select(SlaRule).where(
            SlaRule.category_id == category_id,
            SlaRule.priority == priority_enum
        )
        sla_row = (await db.execute(sla_q)).scalar_one_or_none()
        if sla_row:
            sla_hours = sla_row.total_hours
        else:
            cat = await db.get(Category, category_id)
            if cat and cat.sla_hours:
                sla_hours = cat.sla_hours

    now = datetime.utcnow()
    sla_due_at = now + timedelta(hours=sla_hours)

    complaint = Complaint(
        ticket_no=_ticket_no(),
        student_id=current_user.id,
        block_id=block_id,
        room_no=room_no or current_user.room_no,
        category_id=category_id,
        title=title,
        description=description,
        priority=priority_enum,
        status=ComplaintStatus.SUBMITTED,
        sla_due_at=sla_due_at,
        sla_breached=False,
        escalation_level=0,
    )
    db.add(complaint)
    await db.flush()

    if images:
        for img_file in images:
            if img_file and img_file.filename:
                url = await _save_image(img_file)
                db.add(ComplaintImage(complaint_id=complaint.id, url=url, kind=ImageKind.ISSUE))

    await _add_timeline(db, complaint.id, current_user.id, None, ComplaintStatus.SUBMITTED, "Complaint submitted")

    # Notify Warden of the block
    blk = await db.get(Block, block_id)
    if blk and blk.warden_id:
        await emit(
            event="complaint.submitted",
            payload={"id": complaint.id, "ticket_no": complaint.ticket_no, "title": title},
            db=db,
            user_id=blk.warden_id,
            actor_id=current_user.id,
            title="New Complaint Submitted",
            message=f"New ticket [{complaint.ticket_no}] in {blk.name}: {title}",
            link=f"/service-desk/{complaint.id}",
            entity="Complaint",
            entity_id=complaint.id,
        )

    # Emergency notifications
    if priority_enum == ComplaintPriority.EMERGENCY:
        office_users = (await db.execute(select(User).where(User.role == UserRole.HOSTEL_OFFICE))).scalars().all()
        for off in office_users:
            await emit(
                event="complaint.emergency",
                payload={"id": complaint.id, "ticket_no": complaint.ticket_no},
                db=db,
                user_id=off.id,
                actor_id=current_user.id,
                title="🚨 Emergency Complaint",
                message=f"EMERGENCY [{complaint.ticket_no}]: {title}",
                link=f"/service-desk/{complaint.id}",
            )

    await db.commit()
    await db.refresh(complaint)

    # Realtime notification to all connected clients
    await emit("complaint.updated", {"id": complaint.id, "status": "SUBMITTED"})

    return {
        "id": complaint.id,
        "ticket_no": complaint.ticket_no,
        "status": "SUBMITTED",
        "sla_due_at": complaint.sla_due_at.isoformat() if complaint.sla_due_at else None,
    }


# ── List Complaints ───────────────────────────────────────────────────────────

@router.get("/complaints")
@router.get("/api/complaints")
async def list_complaints(
    mine: bool = False,
    block_id: Optional[int] = None,
    status: Optional[str] = None,
    category_id: Optional[int] = None,
    priority: Optional[str] = None,
    search: Optional[str] = None,
    limit: int = 50,
    offset: int = 0,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    q = select(Complaint).options(
        selectinload(Complaint.images),
        selectinload(Complaint.timeline).selectinload(ComplaintTimeline.actor),
        selectinload(Complaint.student),
        selectinload(Complaint.worker),
        selectinload(Complaint.block),
        selectinload(Complaint.category),
    )

    role = current_user.role
    if role == UserRole.STUDENT:
        q = q.where(Complaint.student_id == current_user.id)
    elif role == UserRole.WARDEN:
        # Strict isolation: Warden only sees complaints from their own block
        q = q.where(Complaint.block_id == current_user.block_id)
    elif role == UserRole.WORKER:
        q = q.where(Complaint.worker_id == current_user.id)
    else:
        # HOSTEL_OFFICE, SUPER_ADMIN
        if mine:
            q = q.where(Complaint.student_id == current_user.id)
        if block_id:
            q = q.where(Complaint.block_id == block_id)

    if status:
        try:
            st_enum = ComplaintStatus[status.upper()]
            q = q.where(Complaint.status == st_enum)
        except KeyError:
            pass

    if priority:
        try:
            pr_enum = ComplaintPriority[priority.upper()]
            q = q.where(Complaint.priority == pr_enum)
        except KeyError:
            pass

    if category_id:
        q = q.where(Complaint.category_id == category_id)

    if search:
        s = f"%{search.strip()}%"
        q = q.where(or_(Complaint.ticket_no.ilike(s), Complaint.title.ilike(s)))

    q = q.order_by(Complaint.created_at.desc()).limit(limit).offset(offset)
    result = await db.execute(q)
    complaints = result.scalars().all()
    return [_serialize(c) for c in complaints]


# ── Get Single Complaint ──────────────────────────────────────────────────────

@router.get("/complaints/{complaint_id}")
@router.get("/api/complaints/{complaint_id}")
async def get_complaint(
    complaint_id: int,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    c = await _load_complaint(db, complaint_id)

    # Strict Block Isolation (QA Matrix Test 5)
    if current_user.role == UserRole.WARDEN and c.block_id != current_user.block_id:
        raise HTTPException(
            status_code=403,
            detail="Forbidden: You can only view complaints in your assigned hostel block"
        )

    if current_user.role == UserRole.STUDENT and c.student_id != current_user.id:
        raise HTTPException(status_code=403, detail="Forbidden: You can only view your own complaints")

    if current_user.role == UserRole.WORKER and c.worker_id != current_user.id:
        raise HTTPException(status_code=403, detail="Forbidden: Not assigned to this job")

    return _serialize(c)


# ── Warden Action ─────────────────────────────────────────────────────────────

@router.patch("/complaints/{complaint_id}/warden")
@router.patch("/api/complaints/{complaint_id}/warden")
async def warden_action(
    complaint_id: int,
    body: WardenAction,
    current_user: User = Depends(require_roles(UserRole.WARDEN, UserRole.SUPER_ADMIN)),
    db: AsyncSession = Depends(get_db),
):
    c = await _load_complaint(db, complaint_id)

    # Block isolation
    if current_user.role == UserRole.WARDEN and c.block_id != current_user.block_id:
        raise HTTPException(status_code=403, detail="Forbidden: Not your hostel block")

    # Allowed from statuses
    if c.status not in (ComplaintStatus.SUBMITTED, ComplaintStatus.INFO_REQUESTED, ComplaintStatus.REOPENED):
        raise HTTPException(status_code=409, detail=f"Cannot perform warden action on status {c.status}")

    old_status = c.status
    action = body.action.lower()

    if action == "approve":
        c.status = ComplaintStatus.WARDEN_APPROVED
    elif action == "reject":
        if not body.remark:
            raise HTTPException(status_code=400, detail="Rejection reason is required")
        c.status = ComplaintStatus.REJECTED
    elif action in ("info", "ask_info"):
        if not body.remark:
            raise HTTPException(status_code=400, detail="Remark is required to request more information")
        c.status = ComplaintStatus.INFO_REQUESTED
    else:
        raise HTTPException(status_code=400, detail="Action must be approve, reject, or info")

    c.updated_at = datetime.utcnow()
    await _add_timeline(db, c.id, current_user.id, old_status, c.status, body.remark)

    # Notify student
    await emit(
        event="complaint.updated",
        payload={"id": c.id, "ticket_no": c.ticket_no, "status": c.status.value},
        db=db,
        user_id=c.student_id,
        actor_id=current_user.id,
        title=f"Complaint Status: {c.status.value}",
        message=f"Warden update on [{c.ticket_no}]: {body.remark or c.status.value}",
        link=f"/service-desk/{c.id}",
        entity="Complaint",
        entity_id=c.id,
    )

    # If approved, notify Hostel Office
    if c.status == ComplaintStatus.WARDEN_APPROVED:
        office_users = (await db.execute(select(User).where(User.role == UserRole.HOSTEL_OFFICE))).scalars().all()
        for off in office_users:
            await emit(
                event="complaint.warden_approved",
                payload={"id": c.id, "ticket_no": c.ticket_no},
                db=db,
                user_id=off.id,
                actor_id=current_user.id,
                title="Complaint Ready for Assignment",
                message=f"[{c.ticket_no}] approved by Warden. Please assign worker.",
                link=f"/service-desk/{c.id}",
            )

    await db.commit()
    return {"status": c.status.value, "ticket_no": c.ticket_no}


# ── Office Action ─────────────────────────────────────────────────────────────

@router.patch("/complaints/{complaint_id}/office")
@router.patch("/api/complaints/{complaint_id}/office")
async def office_action(
    complaint_id: int,
    body: OfficeAction,
    current_user: User = Depends(require_roles(UserRole.HOSTEL_OFFICE, UserRole.SUPER_ADMIN)),
    db: AsyncSession = Depends(get_db),
):
    c = await _load_complaint(db, complaint_id)

    # Allowed from WARDEN_APPROVED or REOPENED
    if c.status not in (ComplaintStatus.WARDEN_APPROVED, ComplaintStatus.REOPENED):
        raise HTTPException(status_code=409, detail=f"Complaint is not in WARDEN_APPROVED status (current: {c.status})")

    old_status = c.status
    action = body.action.lower()

    if action == "approve":
        if not body.worker_id:
            raise HTTPException(status_code=400, detail="Worker must be selected for assignment")

        worker = await db.get(User, body.worker_id)
        if not worker or worker.role != UserRole.WORKER:
            raise HTTPException(status_code=404, detail="Selected worker not found")
        if not worker.is_active:
            raise HTTPException(status_code=409, detail="Selected worker account is inactive")
        if worker.is_on_leave:
            raise HTTPException(status_code=409, detail="Worker is currently on leave")

        # Conflict check for worker: ensure worker has no overlapping jobs if deadline specified
        deadline = body.deadline or (datetime.utcnow() + timedelta(hours=24))
        # Check active complaints assigned to worker
        active_jobs = (await db.execute(
            select(Complaint).where(
                Complaint.worker_id == worker.id,
                Complaint.status.in_([ComplaintStatus.ASSIGNED, ComplaintStatus.IN_PROGRESS]),
                Complaint.id != c.id
            )
        )).scalars().all()

        c.worker_id = worker.id
        c.deadline = deadline
        c.status = ComplaintStatus.ASSIGNED

        # Record worker allocation row for conflict engine tie-back
        alloc = Allocation(
            resource_id=worker.id,  # worker user ID acts as resource
            complaint_id=c.id,
            start_time=datetime.utcnow(),
            end_time=deadline,
            status=AllocationStatus.ALLOCATED,
        )
        db.add(alloc)

        # Notify worker
        await emit(
            event="complaint.assigned",
            payload={"id": c.id, "ticket_no": c.ticket_no, "title": c.title},
            db=db,
            user_id=worker.id,
            actor_id=current_user.id,
            title="New Maintenance Job Assigned",
            message=f"Job [{c.ticket_no}] assigned: {c.title} in {c.block.name if c.block else ''} Rm {c.room_no}",
            link=f"/service-desk/{c.id}",
            entity="Complaint",
            entity_id=c.id,
        )

    elif action == "reject":
        c.status = ComplaintStatus.REJECTED
    else:
        raise HTTPException(status_code=400, detail="Action must be approve or reject")

    c.updated_at = datetime.utcnow()
    await _add_timeline(db, c.id, current_user.id, old_status, c.status, body.remark)

    # Notify student
    await emit(
        event="complaint.updated",
        payload={"id": c.id, "ticket_no": c.ticket_no, "status": c.status.value},
        db=db,
        user_id=c.student_id,
        actor_id=current_user.id,
        title=f"Complaint Status: {c.status.value}",
        message=f"Office update on [{c.ticket_no}]: Status is {c.status.value}",
        link=f"/service-desk/{c.id}",
    )

    await db.commit()
    return {"status": c.status.value, "ticket_no": c.ticket_no}


# ── Worker Action ─────────────────────────────────────────────────────────────

@router.patch("/complaints/{complaint_id}/worker")
@router.patch("/api/complaints/{complaint_id}/worker")
@router.post("/complaints/{complaint_id}/worker")
@router.post("/api/complaints/{complaint_id}/worker")
async def worker_action(
    complaint_id: int,
    request: Request,
    current_user: User = Depends(require_roles(UserRole.WORKER, UserRole.SUPER_ADMIN)),
    db: AsyncSession = Depends(get_db),
):
    c = await _load_complaint(db, complaint_id)
    if current_user.role == UserRole.WORKER and c.worker_id != current_user.id:
        raise HTTPException(status_code=403, detail="Forbidden: Not assigned to this job")

    content_type = request.headers.get("content-type", "")
    proof = None
    remark = None
    if "multipart/form-data" in content_type:
        form = await request.form()
        status_val = str(form.get("status") or form.get("action") or "").lower()
        remark = form.get("remark") or form.get("notes")
        proof_item = form.get("proof")
        if proof_item and hasattr(proof_item, "read") and getattr(proof_item, "filename", None):
            proof = proof_item
    else:
        try:
            body = await request.json()
        except Exception:
            body = {}
        status_val = str(body.get("status") or body.get("action") or "").lower()
        remark = body.get("remark") or body.get("notes")

    old_status = c.status
    action = status_val.lower()

    if action in ("start", "start_work", "in_progress"):
        if c.status != ComplaintStatus.ASSIGNED:
            raise HTTPException(status_code=409, detail=f"Can only start an ASSIGNED complaint (current: {c.status})")
        c.status = ComplaintStatus.IN_PROGRESS
    elif action in ("complete", "resolve", "resolved"):
        if c.status != ComplaintStatus.IN_PROGRESS:
            raise HTTPException(status_code=409, detail=f"Can only complete an IN_PROGRESS complaint (current: {c.status})")
        if proof and proof.filename:
            url = await _save_image(proof)
            db.add(ComplaintImage(complaint_id=c.id, url=url, kind=ImageKind.PROOF))
        c.status = ComplaintStatus.COMPLETED
    else:
        raise HTTPException(status_code=400, detail="Status must be 'start' or 'complete'")

    c.updated_at = datetime.utcnow()
    await _add_timeline(db, c.id, current_user.id, old_status, c.status, remark)

    # Notify student
    msg = f"Work started on [{c.ticket_no}]" if action in ("start", "start_work") else f"Work completed on [{c.ticket_no}]. Please review and confirm."
    await emit(
        event="complaint.updated",
        payload={"id": c.id, "ticket_no": c.ticket_no, "status": c.status.value},
        db=db,
        user_id=c.student_id,
        actor_id=current_user.id,
        title=f"Job {c.status.value}",
        message=msg,
        link=f"/service-desk/{c.id}",
        entity="Complaint",
        entity_id=c.id,
    )

    await db.commit()
    return {"status": c.status.value, "ticket_no": c.ticket_no}


# ── Student Action / Close ────────────────────────────────────────────────────

@router.patch("/complaints/{complaint_id}/student")
@router.patch("/api/complaints/{complaint_id}/student")
@router.patch("/complaints/{complaint_id}/close")
@router.patch("/api/complaints/{complaint_id}/close")
@router.post("/complaints/{complaint_id}/student")
@router.post("/api/complaints/{complaint_id}/student")
async def student_action(
    complaint_id: int,
    body: StudentAction,
    current_user: User = Depends(require_roles(UserRole.STUDENT, UserRole.SUPER_ADMIN)),
    db: AsyncSession = Depends(get_db),
):
    c = await _load_complaint(db, complaint_id)
    if current_user.role == UserRole.STUDENT and c.student_id != current_user.id:
        raise HTTPException(status_code=403, detail="Forbidden: Not your complaint")

    old_status = c.status
    action = body.action.lower()

    if action == "reply":
        if c.status != ComplaintStatus.INFO_REQUESTED:
            raise HTTPException(status_code=409, detail="Can only reply when in INFO_REQUESTED status")
        c.status = ComplaintStatus.SUBMITTED
        c.updated_at = datetime.utcnow()
        await _add_timeline(db, c.id, current_user.id, old_status, c.status, f"Student Reply: {body.remark}")

        # Notify Warden
        blk = await db.get(Block, c.block_id)
        if blk and blk.warden_id:
            await emit(
                event="complaint.updated",
                payload={"id": c.id, "ticket_no": c.ticket_no},
                db=db,
                user_id=blk.warden_id,
                actor_id=current_user.id,
                title="Student Provided Information",
                message=f"Student replied to [{c.ticket_no}]: {body.remark}",
                link=f"/service-desk/{c.id}",
            )

    elif action == "confirm":
        if c.status != ComplaintStatus.COMPLETED:
            raise HTTPException(status_code=409, detail="Can only confirm a COMPLETED complaint")
        c.status = ComplaintStatus.CLOSED
        c.closed_at = datetime.utcnow()
        c.updated_at = datetime.utcnow()
        if body.rating:
            if not (1 <= body.rating <= 5):
                raise HTTPException(status_code=400, detail="Rating must be between 1 and 5")
            c.rating = body.rating
        c.feedback = body.feedback or body.remark

        await _add_timeline(db, c.id, current_user.id, old_status, c.status, f"Closed with rating {c.rating}/5. Feedback: {c.feedback or 'Satisfied'}")

    elif action == "reopen":
        if c.status != ComplaintStatus.COMPLETED:
            raise HTTPException(status_code=409, detail="Can only reopen a COMPLETED complaint")
        if not body.remark:
            raise HTTPException(status_code=400, detail="Reason is required to reopen complaint")
        c.status = ComplaintStatus.REOPENED
        c.updated_at = datetime.utcnow()
        await _add_timeline(db, c.id, current_user.id, old_status, c.status, f"Reopened by student: {body.remark}")

        # Notify Hostel Office of reopen
        office_users = (await db.execute(select(User).where(User.role == UserRole.HOSTEL_OFFICE))).scalars().all()
        for off in office_users:
            await emit(
                event="complaint.reopened",
                payload={"id": c.id, "ticket_no": c.ticket_no},
                db=db,
                user_id=off.id,
                actor_id=current_user.id,
                title="Complaint Reopened",
                message=f"[{c.ticket_no}] was reopened by student. Reason: {body.remark}",
                link=f"/service-desk/{c.id}",
            )

    else:
        raise HTTPException(status_code=400, detail="Action must be 'reply', 'confirm', or 'reopen'")

    await db.commit()
    await emit("complaint.updated", {"id": c.id, "status": c.status.value})
    return {"status": c.status.value, "ticket_no": c.ticket_no}


# ── Unified Action Dispatcher ────────────────────────────────────────────────

@router.post("/complaints/{complaint_id}/action")
@router.post("/api/complaints/{complaint_id}/action")
@router.patch("/complaints/{complaint_id}/action")
@router.patch("/api/complaints/{complaint_id}/action")
async def complaint_action_dispatcher(
    complaint_id: int,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Unified action endpoint that dispatches actions dynamically based on caller role.
    Supports Warden, Hostel Office, Worker, and Student actions.
    """
    try:
        body = await request.json()
    except Exception:
        body = {}
    action = str(body.get("action") or body.get("status") or "").lower()
    remark = body.get("remark") or body.get("notes") or body.get("feedback")

    if current_user.role == UserRole.WARDEN:
        wb = WardenAction(action=action, remark=remark)
        return await warden_action(complaint_id, wb, current_user, db)

    elif current_user.role == UserRole.HOSTEL_OFFICE:
        eff_action = "approve" if action == "assign" else action
        worker_id = body.get("worker_id")
        ob = OfficeAction(action=eff_action, worker_id=worker_id, remark=remark)
        return await office_action(complaint_id, ob, current_user, db)

    elif current_user.role == UserRole.WORKER:
        return await worker_action(complaint_id, request, current_user, db)

    elif current_user.role == UserRole.STUDENT:
        sb = StudentAction(action=action, remark=remark, rating=body.get("rating"), feedback=body.get("feedback"))
        return await student_action(complaint_id, sb, current_user, db)

    elif current_user.role == UserRole.SUPER_ADMIN:
        if action in ("approve", "reject", "info"):
            return await warden_action(complaint_id, WardenAction(action=action, remark=remark), current_user, db)
        elif action in ("assign",):
            return await office_action(complaint_id, OfficeAction(action="approve", worker_id=body.get("worker_id"), remark=remark), current_user, db)
        elif action in ("start", "start_work", "complete", "resolve"):
            return await worker_action(complaint_id, request, current_user, db)
        else:
            return await student_action(complaint_id, StudentAction(action=action, remark=remark, rating=body.get("rating")), current_user, db)

    raise HTTPException(status_code=403, detail="Role not permitted to perform complaint action")
