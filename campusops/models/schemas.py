"""
Pydantic schemas for CampusOps API.
Covers Auth, Complaints, Resources, Requests, Admin/Analytics.
"""
from __future__ import annotations
from datetime import datetime
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, EmailStr, field_validator

from core.database import (
    AllocationStatus, ComplaintPriority, ComplaintStatus, ImageKind,
    RequestStatus, ResourceStatus, ResourceType, UserRole
)


# ─────────────────────────────── Auth ────────────────────────────────────────

class RegisterRequest(BaseModel):
    name: str
    email: EmailStr
    password: str
    role: UserRole = UserRole.STUDENT
    reg_no_or_staff_id: Optional[str] = None
    phone: Optional[str] = None
    block_id: Optional[int] = None
    room_no: Optional[str] = None
    department: Optional[str] = None
    skill: Optional[str] = None  # for WORKER

    @field_validator("email")
    @classmethod
    def must_be_srm(cls, v: str) -> str:
        # Allow @srmist.edu.in OR @srmuniv.ac.in (covers both portals)
        allowed = ("@srmist.edu.in", "@srmuniv.ac.in", "@gmail.com")  # relax for dev
        if not any(v.lower().endswith(d) for d in allowed):
            raise ValueError("Only @srmist.edu.in emails are allowed")
        return v


class LoginRequest(BaseModel):
    email: EmailStr
    password: str


class UserOut(BaseModel):
    id: int
    name: str
    email: str
    role: UserRole
    reg_no_or_staff_id: Optional[str]
    phone: Optional[str]
    block_id: Optional[int]
    room_no: Optional[str]
    department: Optional[str]
    skill: Optional[str]
    created_at: datetime

    class Config:
        from_attributes = True


# ─────────────────────────────── Blocks ──────────────────────────────────────

class BlockOut(BaseModel):
    id: int
    name: str
    warden_id: Optional[int]

    class Config:
        from_attributes = True


# ─────────────────────────────── Categories ──────────────────────────────────

class CategoryOut(BaseModel):
    id: int
    name: str
    default_priority: ComplaintPriority
    sla_hours: float

    class Config:
        from_attributes = True


# ─────────────────────────────── Complaints ──────────────────────────────────

class TimelineEntry(BaseModel):
    id: int
    actor_id: int
    actor_name: Optional[str] = None
    from_status: Optional[ComplaintStatus]
    to_status: ComplaintStatus
    remark: Optional[str]
    created_at: datetime

    class Config:
        from_attributes = True


class ImageOut(BaseModel):
    id: int
    url: str
    kind: ImageKind

    class Config:
        from_attributes = True


class ComplaintOut(BaseModel):
    id: int
    ticket_no: str
    student_id: int
    block_id: int
    block_name: Optional[str] = None
    room_no: Optional[str]
    category_id: Optional[int]
    category_name: Optional[str] = None
    title: str
    description: Optional[str]
    priority: ComplaintPriority
    status: ComplaintStatus
    ai_suggested_category: Optional[str]
    worker_id: Optional[int]
    worker_name: Optional[str] = None
    deadline: Optional[datetime]
    rating: Optional[int]
    feedback: Optional[str]
    created_at: datetime
    updated_at: datetime
    closed_at: Optional[datetime]
    images: List[ImageOut] = []
    timeline: List[TimelineEntry] = []

    class Config:
        from_attributes = True


class WardenActionRequest(BaseModel):
    action: str   # "approve" | "reject" | "info"
    remark: Optional[str] = None


class OfficeActionRequest(BaseModel):
    action: str   # "approve" | "reject"
    remark: Optional[str] = None
    worker_id: Optional[int] = None
    deadline: Optional[datetime] = None


class WorkerUpdateRequest(BaseModel):
    status: str   # "start" | "complete"
    remark: Optional[str] = None
    # proof image handled via multipart


class CloseRequest(BaseModel):
    action: str   # "confirm" | "reopen"
    rating: Optional[int] = None   # 1-5
    remark: Optional[str] = None


class AISuggestResponse(BaseModel):
    category: str
    priority: ComplaintPriority
    description: str
    confidence: Optional[float] = None


# ─────────────────────────────── Resources ───────────────────────────────────

class ResourceCreate(BaseModel):
    name: str
    type: ResourceType
    location: Optional[str] = None
    capacity: Optional[int] = None
    features: Optional[Dict[str, Any]] = None
    dept: Optional[str] = None
    skill: Optional[str] = None   # WORKER resources


class ResourceOut(BaseModel):
    id: int
    name: str
    type: ResourceType
    location: Optional[str]
    capacity: Optional[int]
    features_json: Optional[str]
    dept: Optional[str]
    status: ResourceStatus
    photo_url: Optional[str]
    owner_id: Optional[int]
    skill: Optional[str]
    created_at: datetime

    class Config:
        from_attributes = True


class AvailabilityRuleIn(BaseModel):
    day_of_week: int    # 0=Mon...6=Sun
    start_time: str     # "08:00"
    end_time: str       # "20:00"


class BlackoutIn(BaseModel):
    start_at: datetime
    end_at: datetime
    reason: Optional[str] = None


# ─────────────────────────────── Resource Requests ───────────────────────────

class RequestCreate(BaseModel):
    resource_id: int
    purpose: Optional[str] = None
    start_time: datetime
    end_time: datetime


class RequestOut(BaseModel):
    id: int
    requester_id: int
    resource_id: int
    resource_name: Optional[str] = None
    purpose: Optional[str]
    start_time: datetime
    end_time: datetime
    status: RequestStatus
    approver_id: Optional[int]
    remark: Optional[str]
    created_at: datetime

    class Config:
        from_attributes = True


class RequestAction(BaseModel):
    action: str   # "approve" | "reject"
    remark: Optional[str] = None


# ─────────────────────────────── Analytics ───────────────────────────────────

class UtilizationItem(BaseModel):
    resource_id: int
    resource_name: str
    booked_hours: float
    available_hours: float
    utilization_pct: float


class ComplaintAnalytics(BaseModel):
    total: int
    by_category: Dict[str, int]
    by_block: Dict[str, int]
    by_status: Dict[str, int]
    avg_resolution_hours: Optional[float]
    sla_breaches: int


# ─────────────────────────────── Notifications ───────────────────────────────

class NotificationOut(BaseModel):
    id: int
    message: str
    link: Optional[str]
    is_read: bool
    created_at: datetime

    class Config:
        from_attributes = True


# ─────────────────────────────── AcadLoop (existing) ─────────────────────────
# Re-export the existing schemas so the merged main.py can still import them

class Credentials(BaseModel):
    username: str
    password: Optional[str] = None
    cookies: Optional[dict] = None
    captcha: Optional[str] = None
    cdigest: Optional[str] = None


class LoginCredentials(BaseModel):
    username: str
    password: str
    cookies: Optional[dict] = None
    captcha: Optional[str] = None
    cdigest: Optional[str] = None


class PortalCredentials(BaseModel):
    username: Optional[str] = None
    password: Optional[str] = None
    cookies: Optional[dict] = None
    captcha: Optional[str] = None
    cdigest: Optional[str] = None
    telemetry: Optional[str] = None
