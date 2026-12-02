"""
Seed script for SRM CampusOps Functional Completion PRD.
Populates:
- 3 Blocks (A, B, C)
- Demo users matching PRD Section 11:
    admin@srmist.edu.in, warden@srmist.edu.in, warden_b@srmist.edu.in,
    office@srmist.edu.in, worker@srmist.edu.in, student@srmist.edu.in,
    faculty@srmist.edu.in, manager@srmist.edu.in
- 15 Resources (Labs, Seminar Halls, Classrooms, Study Rooms, Vehicles, Projectors)
- 30 Historical Complaints (so analytics & SLA tracker have rich data)
- 40 Bookings/Allocations across the month (so heatmap is populated Mon-Sun x 8am-8pm)
- SLA rules per category and priority
- Worker rosters & records
- AcadLoop snapshots for student demo accounts
"""
import asyncio
import json
import random
from datetime import datetime, timedelta

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, delete

from core.database import (
    AcademiaSnapshot, Allocation, AllocationStatus, AvailabilityRule,
    BlackoutPeriod, Block, Category, Complaint, ComplaintImage,
    ComplaintPriority, ComplaintStatus, ComplaintTimeline, ImageKind,
    Notification, Resource, ResourceRequest, RequestStatus,
    ResourceStatus, ResourceType, SlaRule, User, UserRole, Worker,
    create_tables, AsyncSessionLocal,
)
from core.auth import hash_password

CATEGORIES = [
    ("Electrical", ComplaintPriority.HIGH, 12.0),
    ("Plumbing", ComplaintPriority.HIGH, 12.0),
    ("Carpentry/Furniture", ComplaintPriority.MEDIUM, 24.0),
    ("Housekeeping", ComplaintPriority.LOW, 48.0),
    ("Wi-Fi/Network", ComplaintPriority.MEDIUM, 24.0),
    ("Mess/Food", ComplaintPriority.MEDIUM, 24.0),
    ("Pest Control", ComplaintPriority.HIGH, 12.0),
    ("Laundry", ComplaintPriority.LOW, 48.0),
    ("Security", ComplaintPriority.HIGH, 4.0),
    ("Other", ComplaintPriority.MEDIUM, 24.0),
]

BLOCKS = ["A Block", "B Block", "C Block"]

RESOURCES = [
    ("Lab 101", ResourceType.LAB, "Tech Block A", 40, {"ac": True, "projectors": 20}),
    ("Lab 102", ResourceType.LAB, "Tech Block A", 40, {"ac": True, "projectors": 20}),
    ("Seminar Hall A", ResourceType.SEMINAR_HALL, "Admin Block", 200, {"ac": True, "projector": True, "mic": True}),
    ("Seminar Hall B", ResourceType.SEMINAR_HALL, "Admin Block", 150, {"ac": True, "projector": True}),
    ("Classroom 201", ResourceType.CLASSROOM, "Academic Block 2", 60, {"projector": False}),
    ("Classroom 202", ResourceType.CLASSROOM, "Academic Block 2", 60, {"projector": True}),
    ("Classroom 301", ResourceType.CLASSROOM, "Academic Block 3", 60, {"projector": True}),
    ("Meeting Room 1", ResourceType.MEETING_ROOM, "Admin Block", 15, {"ac": True, "whiteboard": True}),
    ("Study Room 1", ResourceType.STUDY_ROOM, "Hostel A Block", 10, {"ac": False}),
    ("Study Room 2", ResourceType.STUDY_ROOM, "Hostel B Block", 10, {"ac": False}),
    ("Projector P1", ResourceType.EQUIPMENT, "Equipment Room", None, {"portable": True}),
    ("Projector P2", ResourceType.EQUIPMENT, "Equipment Room", None, {"portable": True}),
    ("Van KA-01", ResourceType.VEHICLE, "Transport Office", None, {"seats": 12}),
    ("Lab Kit Set A", ResourceType.EQUIPMENT, "Store Room", None, {"type": "electronics"}),
    ("Conference Hall", ResourceType.SEMINAR_HALL, "Main Building", 300, {"ac": True, "stage": True}),
]


async def seed():
    await create_tables()
    async with AsyncSessionLocal() as db:
        print("[Seed] Initializing seed data...")

        # ── 1. Categories ─────────────────────────────────────────────────────
        cats = {}
        for name, priority, sla in CATEGORIES:
            existing = (await db.execute(select(Category).where(Category.name == name))).scalar_one_or_none()
            if not existing:
                existing = Category(name=name, default_priority=priority, sla_hours=sla)
                db.add(existing)
                await db.flush()
            cats[name] = existing.id

        # ── 2. SLA Rules ──────────────────────────────────────────────────────
        for cat_name, cat_id in cats.items():
            for prio in [ComplaintPriority.EMERGENCY, ComplaintPriority.HIGH, ComplaintPriority.MEDIUM, ComplaintPriority.LOW]:
                rule_ex = (await db.execute(
                    select(SlaRule).where(SlaRule.category_id == cat_id, SlaRule.priority == prio)
                )).scalar_one_or_none()
                if not rule_ex:
                    tot = 4.0 if prio == ComplaintPriority.EMERGENCY else (24.0 if prio == ComplaintPriority.HIGH else (48.0 if prio == ComplaintPriority.MEDIUM else 72.0))
                    db.add(SlaRule(category_id=cat_id, priority=prio, total_hours=tot, warden_hours=tot/2, office_hours=tot/2))
        await db.flush()

        # ── 3. Blocks ─────────────────────────────────────────────────────────
        blocks = {}
        for bname in BLOCKS:
            blk_ex = (await db.execute(select(Block).where(Block.name == bname))).scalar_one_or_none()
            if not blk_ex:
                blk_ex = Block(name=bname)
                db.add(blk_ex)
                await db.flush()
            blocks[bname] = blk_ex.id

        # ── 4. Key Demo Users ─────────────────────────────────────────────────
        demo_users_data = [
            ("Super Admin", "admin@srmist.edu.in", "Admin@123", UserRole.SUPER_ADMIN, "Administration", None, None),
            ("Hostel Office Admin", "office@srmist.edu.in", "Office@123", UserRole.HOSTEL_OFFICE, "Hostel Office", None, None),
            ("Hostel Office", "hosteloffice@srmist.edu.in", "Office@123", UserRole.HOSTEL_OFFICE, "Hostel Office", None, None),
            ("Warden Block A", "warden@srmist.edu.in", "Warden@123", UserRole.WARDEN, "Hostel Management", blocks["A Block"], None),
            ("Warden A", "warden1@srmist.edu.in", "Warden@123", UserRole.WARDEN, "Hostel Management", blocks["A Block"], None),
            ("Warden Block B", "warden_b@srmist.edu.in", "Warden@123", UserRole.WARDEN, "Hostel Management", blocks["B Block"], None),
            ("Student Demo", "student@srmist.edu.in", "Student@123", UserRole.STUDENT, "Computer Science", blocks["A Block"], "204"),
            ("Student Demo 2", "ra23110000@srmist.edu.in", "Student@123", UserRole.STUDENT, "Computer Science", blocks["A Block"], "205"),
            ("Worker Ramesh", "worker@srmist.edu.in", "Worker@123", UserRole.WORKER, "Estate Maintenance", None, "Electrical"),
            ("Worker Suresh", "worker1@srmist.edu.in", "Worker@123", UserRole.WORKER, "Estate Maintenance", None, "Electrical"),
            ("Worker Murugan", "worker_plumb@srmist.edu.in", "Worker@123", UserRole.WORKER, "Estate Maintenance", None, "Plumbing"),
            ("Faculty Demo", "faculty@srmist.edu.in", "Faculty@123", UserRole.FACULTY, "Dept of CSE", None, None),
            ("Faculty 1", "faculty1@srmist.edu.in", "Faculty@123", UserRole.FACULTY, "Dept of CSE", None, None),
            ("Resource Manager", "manager@srmist.edu.in", "ResMgr@123", UserRole.RESOURCE_MANAGER, "Campus Facilities", None, None),
            ("Resource Manager 1", "resmgr@srmist.edu.in", "ResMgr@123", UserRole.RESOURCE_MANAGER, "Campus Facilities", None, None),
        ]

        created_users = {}
        for name, email, pwd, role, dept, blk_id, skill_or_room in demo_users_data:
            u_ex = (await db.execute(select(User).where(User.email == email))).scalar_one_or_none()
            if not u_ex:
                u_ex = User(
                    name=name,
                    email=email,
                    password_hash=hash_password(pwd),
                    role=role,
                    department=dept,
                    block_id=blk_id,
                    room_no=skill_or_room if role == UserRole.STUDENT else None,
                    skill=skill_or_room if role == UserRole.WORKER else None,
                    is_active=True,
                    is_on_leave=False,
                )
                db.add(u_ex)
                await db.flush()
            created_users[email] = u_ex

        # Assign wardens to blocks
        blk_a = await db.get(Block, blocks["A Block"])
        blk_a.warden_id = created_users["warden@srmist.edu.in"].id
        blk_b = await db.get(Block, blocks["B Block"])
        blk_b.warden_id = created_users["warden_b@srmist.edu.in"].id
        await db.flush()

        # ── 5. Resources ──────────────────────────────────────────────────────
        manager_id = created_users["manager@srmist.edu.in"].id
        resource_ids = []
        for name, rtype, location, capacity, features in RESOURCES:
            r_ex = (await db.execute(select(Resource).where(Resource.name == name))).scalar_one_or_none()
            if not r_ex:
                r_ex = Resource(
                    name=name,
                    type=rtype,
                    location=location,
                    capacity=capacity,
                    features_json=json.dumps(features),
                    dept="Infrastructure",
                    status=ResourceStatus.ACTIVE,
                    owner_id=manager_id,
                )
                db.add(r_ex)
                await db.flush()

                # Default availability: Mon-Sun 8am-8pm
                for day in range(7):
                    db.add(AvailabilityRule(
                        resource_id=r_ex.id,
                        day_of_week=day,
                        start_time="08:00",
                        end_time="20:00",
                    ))
            resource_ids.append(r_ex.id)
        await db.flush()

        # ── 6. 30 Historical Complaints ───────────────────────────────────────
        complaint_count = len((await db.execute(select(Complaint))).scalars().all())
        if complaint_count < 25:
            cat_list = list(cats.keys())
            student_id = created_users["student@srmist.edu.in"].id
            worker_id = created_users["worker@srmist.edu.in"].id
            now = datetime.utcnow()

            for i in range(1, 31):
                prio = [ComplaintPriority.LOW, ComplaintPriority.MEDIUM, ComplaintPriority.HIGH, ComplaintPriority.EMERGENCY][i % 4]
                status = [
                    ComplaintStatus.SUBMITTED, ComplaintStatus.WARDEN_APPROVED, ComplaintStatus.ASSIGNED,
                    ComplaintStatus.IN_PROGRESS, ComplaintStatus.COMPLETED, ComplaintStatus.CLOSED,
                    ComplaintStatus.REJECTED, ComplaintStatus.INFO_REQUESTED
                ][i % 8]
                cat_n = cat_list[i % len(cat_list)]
                blk_id = blocks["A Block"] if i % 3 != 0 else blocks["B Block"]

                created_time = now - timedelta(days=random.randint(1, 20), hours=random.randint(1, 12))
                sla_due = created_time + timedelta(hours=24 if prio == ComplaintPriority.HIGH else 48)
                is_breached = (sla_due < now and status not in (ComplaintStatus.CLOSED, ComplaintStatus.REJECTED)) or (i % 6 == 0)

                c = Complaint(
                    ticket_no=f"HST-2026-{1000 + i}",
                    student_id=student_id,
                    block_id=blk_id,
                    room_no=f"20{i % 8 + 1}",
                    category_id=cats[cat_n],
                    title=f"{cat_n} Issue: Maintenance required in room 20{i % 8 + 1}",
                    description=f"Detailed report for {cat_n} in {BLOCKS[0 if blk_id == blocks['A Block'] else 1]}.",
                    priority=prio,
                    status=status,
                    worker_id=worker_id if status in (ComplaintStatus.ASSIGNED, ComplaintStatus.IN_PROGRESS, ComplaintStatus.COMPLETED, ComplaintStatus.CLOSED) else None,
                    sla_due_at=sla_due,
                    sla_breached=is_breached,
                    escalation_level=2 if is_breached else 0,
                    created_at=created_time,
                    closed_at=created_time + timedelta(hours=14) if status == ComplaintStatus.CLOSED else None,
                    rating=random.randint(3, 5) if status == ComplaintStatus.CLOSED else None,
                )
                db.add(c)
                await db.flush()

                db.add(ComplaintTimeline(
                    complaint_id=c.id,
                    actor_id=student_id,
                    from_status=None,
                    to_status=ComplaintStatus.SUBMITTED,
                    remark="Ticket submitted by student",
                    created_at=created_time,
                ))

        # ── 7. 40 Historical Allocations for Heatmap ──────────────────────────
        alloc_count = len((await db.execute(select(Allocation))).scalars().all())
        if alloc_count < 30:
            faculty_id = created_users["faculty@srmist.edu.in"].id
            now = datetime.utcnow()
            for i in range(1, 41):
                res_id = resource_ids[i % len(resource_ids)]
                day_offset = random.randint(-15, 10)
                hour = random.randint(8, 18)
                b_start = (now + timedelta(days=day_offset)).replace(hour=hour, minute=0, second=0, microsecond=0)
                b_end = b_start + timedelta(hours=2)

                req = ResourceRequest(
                    requester_id=faculty_id,
                    resource_id=res_id,
                    purpose=f"Academic Session #{i}: Seminar & Lab Practicals",
                    start_time=b_start,
                    end_time=b_end,
                    status=RequestStatus.ALLOCATED,
                    approver_id=manager_id,
                    remark="Approved for academic scheduling",
                    created_at=b_start - timedelta(days=2),
                )
                db.add(req)
                await db.flush()

                db.add(Allocation(
                    request_id=req.id,
                    resource_id=res_id,
                    start_time=b_start,
                    end_time=b_end,
                    status=AllocationStatus.ALLOCATED,
                ))

        # ── 8. AcadLoop Demo Snapshot ─────────────────────────────────────────
        from routers.acadloop import DEMO_COURSES, DEMO_MARKS, DEMO_TIMETABLE, compute_attendance_item
        normalized = {
            "attendance": [compute_attendance_item(c) for c in DEMO_COURSES],
            "marks": DEMO_MARKS,
            "timetable": DEMO_TIMETABLE,
            "syncedAt": datetime.utcnow().isoformat(),
            "mode": "demo",
        }
        for s_email in ["student@srmist.edu.in", "ra23110000@srmist.edu.in"]:
            u = created_users[s_email]
            snap_ex = (await db.execute(select(AcademiaSnapshot).where(AcademiaSnapshot.user_id == u.id))).scalar_one_or_none()
            if not snap_ex:
                db.add(AcademiaSnapshot(
                    user_id=u.id,
                    kind="full",
                    payload_json=json.dumps(normalized),
                    source_mode="demo",
                ))

        await db.commit()
        print("[Seed] Seed data successfully generated!")


if __name__ == "__main__":
    asyncio.run(seed())
