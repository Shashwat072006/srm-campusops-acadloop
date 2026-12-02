"""
Database models and SQLAlchemy setup for CampusOps.
Uses SQLite (async via aiosqlite) — swap DATABASE_URL for PostgreSQL in prod.
"""
from datetime import datetime
from enum import Enum as PyEnum
import json

from sqlalchemy import (
    Boolean, Column, DateTime, Enum, Float, ForeignKey,
    Index, Integer, String, Text, UniqueConstraint, event
)
from sqlalchemy.orm import DeclarativeBase, relationship
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from dotenv import load_dotenv
import os

load_dotenv()
load_dotenv(os.path.join(os.path.dirname(__file__), '..', '.env'))

DB_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
raw_db_url = os.getenv("DATABASE_URL", "sqlite+aiosqlite:///./campusops.db")
if "sqlite" in raw_db_url and "./" in raw_db_url:
    db_abs_path = os.path.join(DB_DIR, raw_db_url.split("./", 1)[1]).replace("\\", "/")
    DATABASE_URL = f"sqlite+aiosqlite:///{db_abs_path}"
else:
    DATABASE_URL = raw_db_url

engine = create_async_engine(
    DATABASE_URL,
    echo=False,
    connect_args={"check_same_thread": False} if "sqlite" in DATABASE_URL else {}
)

AsyncSessionLocal = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)


class Base(DeclarativeBase):
    pass


# ─────────────────────────────── Enums ───────────────────────────────────────

class UserRole(str, PyEnum):
    STUDENT = "STUDENT"
    WARDEN = "WARDEN"
    HOSTEL_OFFICE = "HOSTEL_OFFICE"
    WORKER = "WORKER"
    FACULTY = "FACULTY"
    RESOURCE_MANAGER = "RESOURCE_MANAGER"
    SUPER_ADMIN = "SUPER_ADMIN"


class ComplaintStatus(str, PyEnum):
    SUBMITTED = "SUBMITTED"
    INFO_REQUESTED = "INFO_REQUESTED"
    WARDEN_APPROVED = "WARDEN_APPROVED"
    OFFICE_APPROVED = "OFFICE_APPROVED"
    ASSIGNED = "ASSIGNED"
    IN_PROGRESS = "IN_PROGRESS"
    COMPLETED = "COMPLETED"
    CLOSED = "CLOSED"
    REOPENED = "REOPENED"
    REJECTED = "REJECTED"


class ComplaintPriority(str, PyEnum):
    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"
    EMERGENCY = "EMERGENCY"


class ImageKind(str, PyEnum):
    ISSUE = "ISSUE"
    PROOF = "PROOF"


class ResourceStatus(str, PyEnum):
    ACTIVE = "ACTIVE"
    UNDER_MAINTENANCE = "UNDER_MAINTENANCE"


class ResourceType(str, PyEnum):
    CLASSROOM = "CLASSROOM"
    LAB = "LAB"
    SEMINAR_HALL = "SEMINAR_HALL"
    MEETING_ROOM = "MEETING_ROOM"
    STUDY_ROOM = "STUDY_ROOM"
    VEHICLE = "VEHICLE"
    EQUIPMENT = "EQUIPMENT"
    WORKER = "WORKER"


class RequestStatus(str, PyEnum):
    PENDING = "PENDING"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    ALLOCATED = "ALLOCATED"
    COMPLETED = "COMPLETED"
    CANCELLED = "CANCELLED"


class AllocationStatus(str, PyEnum):
    ALLOCATED = "ALLOCATED"
    COMPLETED = "COMPLETED"
    CANCELLED = "CANCELLED"


# ─────────────────────────────── Models ──────────────────────────────────────

class Block(Base):
    __tablename__ = "blocks"
    id = Column(Integer, primary_key=True)
    name = Column(String(100), unique=True, nullable=False)
    warden_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)

    warden = relationship("User", foreign_keys=[warden_id], back_populates="warden_block")
    complaints = relationship("Complaint", back_populates="block")


class User(Base):
    __tablename__ = "users"
    id = Column(Integer, primary_key=True)
    name = Column(String(200), nullable=False)
    email = Column(String(200), unique=True, nullable=False, index=True)
    password_hash = Column(String(300), nullable=False)
    role = Column(Enum(UserRole), nullable=False, default=UserRole.STUDENT)
    reg_no_or_staff_id = Column(String(50), nullable=True)
    phone = Column(String(20), nullable=True)
    block_id = Column(Integer, ForeignKey("blocks.id"), nullable=True)
    room_no = Column(String(20), nullable=True)
    department = Column(String(200), nullable=True)
    skill = Column(String(100), nullable=True)   # for WORKER: Electrical, Plumbing, etc.
    is_active = Column(Boolean, default=True)
    is_on_leave = Column(Boolean, default=False)
    created_at = Column(DateTime, default=datetime.utcnow)

    block = relationship("Block", foreign_keys=[block_id])
    warden_block = relationship("Block", foreign_keys=[Block.warden_id], back_populates="warden", uselist=False)
    complaints_raised = relationship("Complaint", foreign_keys="Complaint.student_id", back_populates="student")
    complaints_assigned = relationship("Complaint", foreign_keys="Complaint.worker_id", back_populates="worker")
    notifications = relationship("Notification", back_populates="user")
    requests_made = relationship("ResourceRequest", foreign_keys="ResourceRequest.requester_id", back_populates="requester")
    resources_owned = relationship("Resource", back_populates="owner")


class Category(Base):
    __tablename__ = "categories"
    id = Column(Integer, primary_key=True)
    name = Column(String(100), unique=True, nullable=False)
    default_priority = Column(Enum(ComplaintPriority), default=ComplaintPriority.MEDIUM)
    sla_hours = Column(Float, default=24.0)

    complaints = relationship("Complaint", back_populates="category")


class Complaint(Base):
    __tablename__ = "complaints"
    __table_args__ = (
        Index("ix_complaints_status_block", "status", "block_id"),
    )

    id = Column(Integer, primary_key=True)
    ticket_no = Column(String(30), unique=True, nullable=False, index=True)
    student_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    block_id = Column(Integer, ForeignKey("blocks.id"), nullable=False)
    room_no = Column(String(20), nullable=True)
    category_id = Column(Integer, ForeignKey("categories.id"), nullable=True)
    title = Column(String(300), nullable=False)
    description = Column(Text, nullable=True)
    priority = Column(Enum(ComplaintPriority), default=ComplaintPriority.MEDIUM)
    status = Column(Enum(ComplaintStatus), default=ComplaintStatus.SUBMITTED)
    ai_suggested_category = Column(String(100), nullable=True)
    worker_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    deadline = Column(DateTime, nullable=True)
    sla_due_at = Column(DateTime, nullable=True)
    sla_breached = Column(Boolean, default=False)
    escalation_level = Column(Integer, default=0)
    rating = Column(Integer, nullable=True)    # 1-5
    feedback = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    closed_at = Column(DateTime, nullable=True)

    student = relationship("User", foreign_keys=[student_id], back_populates="complaints_raised")
    worker = relationship("User", foreign_keys=[worker_id], back_populates="complaints_assigned")
    block = relationship("Block", back_populates="complaints")
    category = relationship("Category", back_populates="complaints")
    images = relationship("ComplaintImage", back_populates="complaint", cascade="all, delete-orphan")
    timeline = relationship("ComplaintTimeline", back_populates="complaint", cascade="all, delete-orphan",
                            order_by="ComplaintTimeline.created_at")


class ComplaintImage(Base):
    __tablename__ = "complaint_images"
    id = Column(Integer, primary_key=True)
    complaint_id = Column(Integer, ForeignKey("complaints.id"), nullable=False)
    url = Column(String(500), nullable=False)
    kind = Column(Enum(ImageKind), default=ImageKind.ISSUE)
    created_at = Column(DateTime, default=datetime.utcnow)

    complaint = relationship("Complaint", back_populates="images")


class ComplaintTimeline(Base):
    __tablename__ = "complaint_timeline"
    id = Column(Integer, primary_key=True)
    complaint_id = Column(Integer, ForeignKey("complaints.id"), nullable=False)
    actor_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    from_status = Column(Enum(ComplaintStatus), nullable=True)
    to_status = Column(Enum(ComplaintStatus), nullable=False)
    remark = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)

    complaint = relationship("Complaint", back_populates="timeline")
    actor = relationship("User")


# ── Resource Allocation ───────────────────────────────────────────────────────

class Resource(Base):
    __tablename__ = "resources"
    id = Column(Integer, primary_key=True)
    name = Column(String(200), nullable=False)
    type = Column(Enum(ResourceType), nullable=False)
    location = Column(String(300), nullable=True)
    capacity = Column(Integer, nullable=True)
    features_json = Column(Text, default="{}")   # JSON: {"ac": true, "projector": true}
    dept = Column(String(200), nullable=True)
    status = Column(Enum(ResourceStatus), default=ResourceStatus.ACTIVE)
    photo_url = Column(String(500), nullable=True)
    owner_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    skill = Column(String(100), nullable=True)   # for WORKER type: "Plumbing", "Electrical"
    created_at = Column(DateTime, default=datetime.utcnow)

    owner = relationship("User", back_populates="resources_owned")
    availability_rules = relationship("AvailabilityRule", back_populates="resource", cascade="all, delete-orphan")
    blackout_periods = relationship("BlackoutPeriod", back_populates="resource", cascade="all, delete-orphan")
    requests = relationship("ResourceRequest", back_populates="resource")
    allocations = relationship("Allocation", back_populates="resource")

    @property
    def features(self):
        try:
            return json.loads(self.features_json or "{}")
        except Exception:
            return {}


class AvailabilityRule(Base):
    """Weekly recurring availability windows."""
    __tablename__ = "availability_rules"
    id = Column(Integer, primary_key=True)
    resource_id = Column(Integer, ForeignKey("resources.id"), nullable=False)
    day_of_week = Column(Integer, nullable=False)   # 0=Mon ... 6=Sun
    start_time = Column(String(5), nullable=False)  # "08:00"
    end_time = Column(String(5), nullable=False)    # "20:00"

    resource = relationship("Resource", back_populates="availability_rules")


class BlackoutPeriod(Base):
    __tablename__ = "blackout_periods"
    id = Column(Integer, primary_key=True)
    resource_id = Column(Integer, ForeignKey("resources.id"), nullable=False)
    start_at = Column(DateTime, nullable=False)
    end_at = Column(DateTime, nullable=False)
    reason = Column(String(300), nullable=True)

    resource = relationship("Resource", back_populates="blackout_periods")


class ResourceRequest(Base):
    __tablename__ = "resource_requests"
    id = Column(Integer, primary_key=True)
    requester_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    resource_id = Column(Integer, ForeignKey("resources.id"), nullable=False)
    purpose = Column(Text, nullable=True)
    start_time = Column(DateTime, nullable=False)
    end_time = Column(DateTime, nullable=False)
    status = Column(Enum(RequestStatus), default=RequestStatus.PENDING)
    approver_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    remark = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)

    requester = relationship("User", foreign_keys=[requester_id], back_populates="requests_made")
    approver = relationship("User", foreign_keys=[approver_id])
    resource = relationship("Resource", back_populates="requests")
    allocation = relationship("Allocation", back_populates="request", uselist=False)


class Allocation(Base):
    __tablename__ = "allocations"
    __table_args__ = (
        Index("ix_allocations_res_time", "resource_id", "start_time", "end_time"),
    )

    id = Column(Integer, primary_key=True)
    request_id = Column(Integer, ForeignKey("resource_requests.id"), nullable=True)
    resource_id = Column(Integer, ForeignKey("resources.id"), nullable=False)
    complaint_id = Column(Integer, ForeignKey("complaints.id"), nullable=True)  # worker tie-back
    start_time = Column(DateTime, nullable=False)
    end_time = Column(DateTime, nullable=False)
    status = Column(Enum(AllocationStatus), default=AllocationStatus.ALLOCATED)

    request = relationship("ResourceRequest", back_populates="allocation")
    resource = relationship("Resource", back_populates="allocations")


# ── SLA Rules ─────────────────────────────────────────────────────────────────

class SlaRule(Base):
    __tablename__ = "sla_rules"
    id = Column(Integer, primary_key=True)
    category_id = Column(Integer, ForeignKey("categories.id"), nullable=True)
    priority = Column(Enum(ComplaintPriority), nullable=False)
    total_hours = Column(Float, default=24.0)
    warden_hours = Column(Float, default=12.0)
    office_hours = Column(Float, default=24.0)

    category = relationship("Category")


# ── Worker Rosters & Status ───────────────────────────────────────────────────

class Worker(Base):
    __tablename__ = "workers"
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    skill_category_id = Column(Integer, ForeignKey("categories.id"), nullable=True)
    shift_json = Column(Text, default='{"mon_fri": "09:00-18:00"}')
    status = Column(String(50), default="ACTIVE")  # ACTIVE, ON_LEAVE, INACTIVE
    created_at = Column(DateTime, default=datetime.utcnow)

    user = relationship("User")
    category = relationship("Category")


# ── AcadLoop Snapshots ────────────────────────────────────────────────────────

class AcademiaSnapshot(Base):
    __tablename__ = "academia_snapshots"
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    kind = Column(String(50), nullable=False)  # "attendance", "marks", "timetable", "full"
    payload_json = Column(Text, nullable=False)
    source_mode = Column(String(20), default="demo")  # demo, import, live
    synced_at = Column(DateTime, default=datetime.utcnow)

    user = relationship("User")


# ── Common ────────────────────────────────────────────────────────────────────

class Notification(Base):
    __tablename__ = "notifications"
    __table_args__ = (
        Index("ix_notifications_user_read", "user_id", "is_read"),
    )

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    type = Column(String(50), default="INFO")  # INFO, SLA_WARNING, ESCALATION, COMPLAINT, BOOKING, ACADEMIA
    title = Column(String(200), nullable=True)
    message = Column(Text, nullable=False)
    link = Column(String(300), nullable=True)
    is_read = Column(Boolean, default=False)
    created_at = Column(DateTime, default=datetime.utcnow)

    user = relationship("User", back_populates="notifications")


class AuditLog(Base):
    __tablename__ = "audit_logs"
    id = Column(Integer, primary_key=True)
    actor_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    action = Column(String(100), nullable=False)
    entity = Column(String(100), nullable=False)
    entity_id = Column(Integer, nullable=True)
    detail = Column(Text, nullable=True)
    meta_json = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)


# ── DB helpers ────────────────────────────────────────────────────────────────

async def get_db():
    async with AsyncSessionLocal() as session:
        yield session


from sqlalchemy import text

async def create_tables():
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

        # Safe column migrations for SQLite
        migrations = [
            "ALTER TABLE users ADD COLUMN is_on_leave BOOLEAN DEFAULT 0",
            "ALTER TABLE complaints ADD COLUMN sla_due_at DATETIME",
            "ALTER TABLE complaints ADD COLUMN sla_breached BOOLEAN DEFAULT 0",
            "ALTER TABLE complaints ADD COLUMN escalation_level INTEGER DEFAULT 0",
            "ALTER TABLE notifications ADD COLUMN type VARCHAR(50) DEFAULT 'INFO'",
            "ALTER TABLE notifications ADD COLUMN title VARCHAR(200)",
            "ALTER TABLE audit_logs ADD COLUMN meta_json TEXT",
        ]
        for m in migrations:
            try:
                await conn.execute(text(m))
            except Exception:
                pass  # column already exists
