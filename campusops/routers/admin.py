"""
Admin router — User management, roles, hostel blocks, categories, SLA rules, worker rosters, and audit logs.
Matching PRD Section 7.
"""
import csv
import io
import json
from datetime import datetime
from typing import List, Optional

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from pydantic import BaseModel
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from core.auth import get_current_user, hash_password, require_roles
from core.database import (
    AuditLog, Block, Category, ComplaintPriority, SlaRule, User, UserRole,
    Worker, get_db,
)
from core.events import emit

router = APIRouter(tags=["Admin"])

ADMIN_ROLES = (UserRole.SUPER_ADMIN, UserRole.HOSTEL_OFFICE)


# ── Schemas ───────────────────────────────────────────────────────────────────

class UserCreate(BaseModel):
    name: str
    email: str
    password: str
    role: UserRole = UserRole.STUDENT
    reg_no_or_staff_id: Optional[str] = None
    department: Optional[str] = None
    block_id: Optional[int] = None
    room_no: Optional[str] = None
    skill: Optional[str] = None


class UserUpdate(BaseModel):
    name: Optional[str] = None
    department: Optional[str] = None
    block_id: Optional[int] = None
    room_no: Optional[str] = None
    skill: Optional[str] = None
    is_active: Optional[bool] = None
    is_on_leave: Optional[bool] = None
    role: Optional[UserRole] = None


class SlaRuleCreate(BaseModel):
    category_id: Optional[int] = None
    priority: ComplaintPriority
    total_hours: float
    warden_hours: float = 12.0
    office_hours: float = 24.0


class SlaRuleUpdate(BaseModel):
    total_hours: Optional[float] = None
    warden_hours: Optional[float] = None
    office_hours: Optional[float] = None


class WorkerCreate(BaseModel):
    user_id: int
    skill_category_id: Optional[int] = None
    shift_json: Optional[str] = '{"mon_fri": "09:00-18:00"}'
    status: Optional[str] = "ACTIVE"


class WorkerUpdate(BaseModel):
    skill_category_id: Optional[int] = None
    shift_json: Optional[str] = None
    status: Optional[str] = None
    is_on_leave: Optional[bool] = None


# ── Users Management ──────────────────────────────────────────────────────────

@router.get("/admin/users")
@router.get("/api/admin/users")
async def list_users(
    role: Optional[str] = None,
    block_id: Optional[int] = None,
    search: Optional[str] = None,
    current_user: User = Depends(require_roles(*ADMIN_ROLES)),
    db: AsyncSession = Depends(get_db),
):
    q = select(User).options(selectinload(User.block))
    if role and role.upper() != "ALL":
        try:
            q = q.where(User.role == UserRole[role.upper()])
        except KeyError:
            pass

    if block_id:
        q = q.where(User.block_id == block_id)

    if search:
        s = f"%{search.strip()}%"
        q = q.where(or_(User.name.ilike(s), User.email.ilike(s), User.reg_no_or_staff_id.ilike(s)))

    q = q.order_by(User.name.asc())
    result = await db.execute(q)
    users = result.scalars().all()

    return [
        {
            "id": u.id,
            "name": u.name,
            "email": u.email,
            "role": u.role.value if hasattr(u.role, "value") else str(u.role),
            "department": u.department,
            "block_id": u.block_id,
            "block_name": u.block.name if u.block else None,
            "room_no": u.room_no,
            "reg_no": u.reg_no_or_staff_id,
            "skill": u.skill,
            "is_active": u.is_active,
            "is_on_leave": u.is_on_leave,
            "created_at": u.created_at.isoformat() if u.created_at else None,
        }
        for u in users
    ]


@router.post("/admin/users", status_code=201)
@router.post("/api/admin/users", status_code=201)
async def create_user(
    body: UserCreate,
    current_user: User = Depends(require_roles(UserRole.SUPER_ADMIN)),
    db: AsyncSession = Depends(get_db),
):
    existing = await db.execute(select(User).where(User.email == body.email.strip().lower()))
    if existing.scalar_one_or_none():
        raise HTTPException(status_code=409, detail="A user with this email already exists")

    u = User(
        name=body.name,
        email=body.email.strip().lower(),
        password_hash=hash_password(body.password),
        role=body.role,
        reg_no_or_staff_id=body.reg_no_or_staff_id,
        department=body.department,
        block_id=body.block_id,
        room_no=body.room_no,
        skill=body.skill,
        is_active=True,
    )
    db.add(u)
    await db.commit()
    await db.refresh(u)
    await emit("admin.user_created", {"id": u.id, "email": u.email}, db=db, actor_id=current_user.id, entity="User", entity_id=u.id)
    return {"ok": True, "id": u.id, "email": u.email}


@router.patch("/admin/users/{user_id}")
@router.patch("/api/admin/users/{user_id}")
async def update_user(
    user_id: int,
    body: UserUpdate,
    current_user: User = Depends(require_roles(UserRole.SUPER_ADMIN)),
    db: AsyncSession = Depends(get_db),
):
    u = await db.get(User, user_id)
    if not u:
        raise HTTPException(status_code=404, detail="User not found")

    for k, v in body.model_dump(exclude_unset=True).items():
        setattr(u, k, v)

    await db.commit()
    await emit("admin.user_updated", {"id": u.id, "role": u.role.value if hasattr(u.role, 'value') else str(u.role)}, db=db, actor_id=current_user.id, entity="User", entity_id=u.id)
    return {"ok": True, "id": u.id}


@router.patch("/admin/users/{user_id}/role")
@router.patch("/api/admin/users/{user_id}/role")
async def update_user_role(
    user_id: int,
    role: str = Query(...),
    current_user: User = Depends(require_roles(UserRole.SUPER_ADMIN)),
    db: AsyncSession = Depends(get_db),
):
    u = await db.get(User, user_id)
    if not u:
        raise HTTPException(status_code=404, detail="User not found")

    u.role = UserRole[role.upper()]
    await db.commit()
    return {"ok": True, "id": u.id, "role": u.role.value}


@router.post("/admin/users/import-csv")
@router.post("/api/admin/users/import-csv")
async def bulk_import_csv(
    file: UploadFile = File(...),
    current_user: User = Depends(require_roles(UserRole.SUPER_ADMIN)),
    db: AsyncSession = Depends(get_db),
):
    content = (await file.read()).decode("utf-8", errors="ignore")
    reader = csv.DictReader(io.StringIO(content))
    created = 0

    for row in reader:
        email = row.get("email", "").strip().lower()
        if not email:
            continue
        existing = (await db.execute(select(User).where(User.email == email))).scalar_one_or_none()
        if existing:
            continue

        u = User(
            name=row.get("name", "Student"),
            email=email,
            password_hash=hash_password(row.get("password", "Student@123")),
            role=UserRole.STUDENT,
            reg_no_or_staff_id=row.get("reg_no"),
            department=row.get("department", "B.Tech CSE"),
            room_no=row.get("room_no"),
            is_active=True,
        )
        db.add(u)
        created += 1

    await db.commit()
    return {"ok": True, "created_count": created}


# ── Roles Matrix ──────────────────────────────────────────────────────────────

@router.get("/admin/roles")
@router.get("/api/admin/roles")
async def get_roles_matrix(
    current_user: User = Depends(get_current_user),
):
    return {
        "roles": [r.value for r in UserRole],
        "matrix": {
            "STUDENT": {"can_raise_complaints": True, "can_book_study_rooms": True, "can_access_acadloop": True},
            "WARDEN": {"can_review_block_complaints": True, "block_isolation": True, "view_block_analytics": True},
            "HOSTEL_OFFICE": {"can_assign_workers": True, "view_all_complaints": True, "view_analytics": True},
            "WORKER": {"view_assigned_jobs": True, "start_complete_jobs": True},
            "FACULTY": {"can_book_labs_and_halls": True, "view_timetable": True},
            "RESOURCE_MANAGER": {"approve_resource_requests": True, "manage_blackouts": True},
            "SUPER_ADMIN": {"all_permissions": True, "system_admin": True},
        }
    }


# ── Hostel Blocks ─────────────────────────────────────────────────────────────

@router.get("/admin/blocks")
@router.get("/api/admin/blocks")
async def list_blocks(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(select(Block).options(selectinload(Block.warden)))
    return [
        {
            "id": b.id,
            "name": b.name,
            "warden_id": b.warden_id,
            "warden_name": b.warden.name if b.warden else None,
        }
        for b in result.scalars()
    ]


@router.post("/admin/blocks", status_code=201)
@router.post("/api/admin/blocks", status_code=201)
async def create_block(
    name: str = Query(...),
    warden_id: Optional[int] = Query(None),
    current_user: User = Depends(require_roles(UserRole.SUPER_ADMIN)),
    db: AsyncSession = Depends(get_db),
):
    b = Block(name=name, warden_id=warden_id)
    db.add(b)
    await db.commit()
    await db.refresh(b)
    return {"id": b.id, "name": b.name}


# ── Categories ────────────────────────────────────────────────────────────────

@router.get("/admin/categories")
@router.get("/api/admin/categories")
async def list_categories(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(select(Category))
    return [
        {
            "id": c.id,
            "name": c.name,
            "default_priority": c.default_priority.value if hasattr(c.default_priority, "value") else str(c.default_priority),
            "sla_hours": c.sla_hours,
        }
        for c in result.scalars()
    ]


@router.post("/admin/categories", status_code=201)
@router.post("/api/admin/categories", status_code=201)
async def create_category(
    name: str = Query(...),
    sla_hours: float = Query(24.0),
    priority: str = Query("MEDIUM"),
    current_user: User = Depends(require_roles(UserRole.SUPER_ADMIN)),
    db: AsyncSession = Depends(get_db),
):
    cat = Category(name=name, sla_hours=sla_hours, default_priority=ComplaintPriority[priority.upper()])
    db.add(cat)
    await db.commit()
    await db.refresh(cat)
    return {"id": cat.id, "name": cat.name}


# ── SLA Config (PRD Section 7.1 & 10) ─────────────────────────────────────────

@router.get("/admin/sla")
@router.get("/api/admin/sla")
@router.get("/admin/sla-rules")
@router.get("/api/admin/sla-rules")
async def list_sla_rules(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(select(SlaRule).options(selectinload(SlaRule.category)))
    rules = result.scalars().all()
    if not rules:
        # Default rules if empty
        return [
            {"id": 1, "priority": "EMERGENCY", "category_name": "All", "total_hours": 4.0, "warden_hours": 2.0, "office_hours": 2.0},
            {"id": 2, "priority": "HIGH", "category_name": "All", "total_hours": 24.0, "warden_hours": 12.0, "office_hours": 12.0},
            {"id": 3, "priority": "MEDIUM", "category_name": "All", "total_hours": 48.0, "warden_hours": 12.0, "office_hours": 24.0},
            {"id": 4, "priority": "LOW", "category_name": "All", "total_hours": 72.0, "warden_hours": 24.0, "office_hours": 36.0},
        ]

    return [
        {
            "id": r.id,
            "category_id": r.category_id,
            "category_name": r.category.name if r.category else "All Categories",
            "priority": r.priority.value if hasattr(r.priority, "value") else str(r.priority),
            "total_hours": r.total_hours,
            "warden_hours": r.warden_hours,
            "office_hours": r.office_hours,
        }
        for r in rules
    ]


@router.post("/admin/sla", status_code=201)
@router.post("/api/admin/sla", status_code=201)
async def create_sla_rule(
    body: SlaRuleCreate,
    current_user: User = Depends(require_roles(UserRole.SUPER_ADMIN)),
    db: AsyncSession = Depends(get_db),
):
    rule = SlaRule(
        category_id=body.category_id,
        priority=body.priority,
        total_hours=body.total_hours,
        warden_hours=body.warden_hours,
        office_hours=body.office_hours,
    )
    db.add(rule)
    await db.commit()
    await db.refresh(rule)
    return {"id": rule.id, "total_hours": rule.total_hours}


@router.patch("/admin/sla/{rule_id}")
@router.patch("/api/admin/sla/{rule_id}")
async def update_sla_rule(
    rule_id: int,
    body: SlaRuleUpdate,
    current_user: User = Depends(require_roles(UserRole.SUPER_ADMIN)),
    db: AsyncSession = Depends(get_db),
):
    rule = await db.get(SlaRule, rule_id)
    if not rule:
        # If not present in DB, insert default and update
        rule = SlaRule(
            id=rule_id,
            priority=ComplaintPriority.MEDIUM,
            total_hours=body.total_hours or 24.0,
            warden_hours=body.warden_hours or 12.0,
            office_hours=body.office_hours or 24.0,
        )
        db.add(rule)
    else:
        if body.total_hours is not None:
            rule.total_hours = body.total_hours
        if body.warden_hours is not None:
            rule.warden_hours = body.warden_hours
        if body.office_hours is not None:
            rule.office_hours = body.office_hours

    await db.commit()
    return {"ok": True, "id": rule.id, "total_hours": rule.total_hours}


# ── Worker Rosters & Status (PRD Section 7.1) ──────────────────────────────────

@router.get("/admin/workers")
@router.get("/api/admin/workers")
async def list_workers(
    skill: Optional[str] = None,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    q = select(User).where(User.role == UserRole.WORKER)
    if skill:
        q = q.where(User.skill.ilike(f"%{skill}%"))

    users = (await db.execute(q)).scalars().all()
    return [
        {
            "id": u.id,
            "user_id": u.id,
            "name": u.name,
            "email": u.email,
            "skill": u.skill or "General Maintenance",
            "phone": u.phone,
            "is_active": u.is_active,
            "is_on_leave": u.is_on_leave,
            "status": "ON_LEAVE" if u.is_on_leave else ("ACTIVE" if u.is_active else "INACTIVE"),
        }
        for u in users
    ]


@router.patch("/admin/workers/{worker_id}")
@router.patch("/api/admin/workers/{worker_id}")
@router.patch("/admin/workers/{worker_id}/toggle-leave")
@router.patch("/api/admin/workers/{worker_id}/toggle-leave")
async def update_worker_status(
    worker_id: int,
    body: WorkerUpdate,
    current_user: User = Depends(require_roles(*ADMIN_ROLES)),
    db: AsyncSession = Depends(get_db),
):
    u = await db.get(User, worker_id)
    if not u or u.role != UserRole.WORKER:
        raise HTTPException(status_code=404, detail="Worker not found")

    if body.is_on_leave is not None:
        u.is_on_leave = body.is_on_leave
    if body.status:
        u.is_on_leave = (body.status.upper() == "ON_LEAVE")
        u.is_active = (body.status.upper() != "INACTIVE")

    await db.commit()
    await emit("admin.worker_updated", {"id": u.id, "is_on_leave": u.is_on_leave}, db=db, actor_id=current_user.id, entity="User", entity_id=u.id)
    return {"ok": True, "id": u.id, "is_on_leave": u.is_on_leave}


# ── Audit Log (PRD Section 7.1) ───────────────────────────────────────────────

@router.get("/admin/audit")
@router.get("/api/admin/audit")
async def list_audit_logs(
    limit: int = 50,
    search: Optional[str] = None,
    current_user: User = Depends(require_roles(UserRole.SUPER_ADMIN)),
    db: AsyncSession = Depends(get_db),
):
    q = select(AuditLog).order_by(AuditLog.created_at.desc()).limit(limit)
    if search:
        s = f"%{search.strip()}%"
        q = q.where(or_(AuditLog.action.ilike(s), AuditLog.entity.ilike(s), AuditLog.detail.ilike(s)))

    logs = (await db.execute(q)).scalars().all()
    return [
        {
            "id": l.id,
            "actor_id": l.actor_id,
            "action": l.action,
            "entity": l.entity,
            "entity_id": l.entity_id,
            "detail": l.detail,
            "created_at": l.created_at.isoformat() if l.created_at else None,
        }
        for l in logs
    ]
