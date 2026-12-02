"""
SRM CampusOps + AcadLoop — Merged FastAPI Backend
=================================================
Module 1: CampusOps  — Hostel Service Desk + Smart Resource Allocation
Module 2: AcadLoop   — SRM Academia scraper (attendance, marks, timetable)

Runs on: uvicorn main:app --reload
"""

import asyncio
import base64
import hashlib
import hmac
import json
import logging
import os
import secrets
import time
from contextlib import asynccontextmanager
from datetime import datetime
from typing import Any, Dict, List, Optional

import httpx
import uvicorn
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Request, Depends
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from slowapi import Limiter, _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from slowapi.util import get_remote_address

load_dotenv()
load_dotenv(os.path.join(os.path.dirname(__file__), ".env"))

# ── logging ───────────────────────────────────────────────────────────────────
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpcore").setLevel(logging.WARNING)

from sqlalchemy import select
from core.database import (
    create_tables, User, UserRole, Complaint, ComplaintStatus, AsyncSessionLocal,
)
from core.auth import get_current_user, get_current_user_optional
from core.events import subscribe, emit

# ── AcadLoop imports ──────────────────────────────────────────────────────────
# These mirror the existing acad-loop codebase structure.
try:
    from acadloop.core.academia_client import AcademiaClient
    from acadloop.core.portal_client import PortalClient, PortalSession
    from acadloop.services.marks_service import MarksService
    from acadloop.services.profile_service import ProfileService
    from acadloop.services.course_service import CourseService
    from acadloop.services.attendance_service import AttendanceService
    from acadloop.services.timetable_service import TimetableService
    from acadloop.services.portal_attendance_service import PortalAttendanceService
    from acadloop.services.portal_marks_service import PortalMarksService
    from acadloop.services.portal_timetable_service import PortalTimetableService
    from acadloop.services.portal_profile_service import PortalProfileService
    ACADLOOP_ENABLED = True
except ImportError:
    ACADLOOP_ENABLED = False
    print("[WARN] AcadLoop modules not found — scraper endpoints disabled.")

from models.schemas import Credentials, LoginCredentials, PortalCredentials, UserOut

# ── CampusOps routers ─────────────────────────────────────────────────────────
from routers.auth import router as auth_router
from routers.complaints import router as complaints_router
from routers.resources import router as resources_router
from routers.admin import router as admin_router
from routers.analytics import router as analytics_router
from routers.notifications import router as notifications_router
from routers.acadloop import router as acadloop_router


# ─────────────────────────────────────────────────────────────────────────────
# App lifespan with SLA checker loop (PRD Section 2.4)
# ─────────────────────────────────────────────────────────────────────────────

async def _sla_background_checker():
    """Checks open complaints every 60s for 80% warning, 100% breach, 150% escalation."""
    while True:
        try:
            await asyncio.sleep(60)
            async with AsyncSessionLocal() as db:
                now = datetime.utcnow()
                q = select(Complaint).where(
                    Complaint.status.not_in([ComplaintStatus.CLOSED, ComplaintStatus.REJECTED]),
                    Complaint.sla_due_at.is_not(None)
                )
                complaints = (await db.execute(q)).scalars().all()
                for c in complaints:
                    if not c.sla_due_at or not c.created_at:
                        continue
                    total_sec = (c.sla_due_at - c.created_at).total_seconds()
                    if total_sec <= 0:
                        continue
                    elapsed_sec = (now - c.created_at).total_seconds()
                    ratio = elapsed_sec / total_sec

                    # 150% elapsed -> Super Admin escalation
                    if ratio >= 1.5 and c.escalation_level < 3:
                        c.escalation_level = 3
                        c.sla_breached = True
                        admins = (await db.execute(select(User).where(User.role == UserRole.SUPER_ADMIN))).scalars().all()
                        for adm in admins:
                            await emit(
                                event="sla.escalated",
                                payload={"ticket_no": c.ticket_no, "ratio": ratio},
                                db=db,
                                user_id=adm.id,
                                notif_type="ESCALATION",
                                title="🚨 150% SLA Overdue Escalation",
                                message=f"Ticket [{c.ticket_no}] is 150% overdue! Immediate intervention required.",
                                link=f"/service-desk/{c.id}",
                            )

                    # 100% elapsed -> breach notification to Office Admin
                    elif ratio >= 1.0 and c.escalation_level < 2:
                        c.escalation_level = 2
                        c.sla_breached = True
                        offices = (await db.execute(select(User).where(User.role == UserRole.HOSTEL_OFFICE))).scalars().all()
                        for off in offices:
                            await emit(
                                event="sla.breached",
                                payload={"ticket_no": c.ticket_no},
                                db=db,
                                user_id=off.id,
                                notif_type="ESCALATION",
                                title="⚠️ SLA Breached",
                                message=f"Ticket [{c.ticket_no}] has breached its SLA deadline.",
                                link=f"/service-desk/{c.id}",
                            )

                    # 80% elapsed -> warning notification to owner
                    elif ratio >= 0.8 and c.escalation_level < 1:
                        c.escalation_level = 1
                        target_id = c.worker_id or c.student_id
                        await emit(
                            event="sla.warning",
                            payload={"ticket_no": c.ticket_no},
                            db=db,
                            user_id=target_id,
                            notif_type="SLA_WARNING",
                            title="⏳ 80% SLA Deadline Warning",
                            message=f"Ticket [{c.ticket_no}] has reached 80% of its allotted resolution time.",
                            link=f"/service-desk/{c.id}",
                        )

                await db.commit()
        except asyncio.CancelledError:
            break
        except Exception:
            pass


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Initialise CampusOps DB tables (creates if missing)
    await create_tables()
    print("[CampusOps] Database tables ready.")

    # Start SLA background checker
    sla_task = asyncio.create_task(_sla_background_checker())

    # Shared http client for AcadLoop
    app.state.http_client = httpx.AsyncClient(timeout=10.0)
    yield
    sla_task.cancel()
    await app.state.http_client.aclose()


# ─────────────────────────────────────────────────────────────────────────────
# Rate limiter
# ─────────────────────────────────────────────────────────────────────────────

def get_rate_limit_key(request: Request):
    return request.headers.get("CF-Connecting-IP") or get_remote_address(request)


limiter = Limiter(key_func=get_rate_limit_key)

# ─────────────────────────────────────────────────────────────────────────────
# FastAPI app
# ─────────────────────────────────────────────────────────────────────────────

_docs_enabled = os.getenv("ENV") == "development"

app = FastAPI(
    title="SRM CampusOps + AcadLoop API",
    version="3.0.0",
    description="Hostel Service Desk, Smart Resource Allocation, and Academia Scraper",
    lifespan=lifespan,
    docs_url="/docs" if _docs_enabled else None,
    redoc_url="/redoc" if _docs_enabled else None,
    openapi_url="/openapi.json" if _docs_enabled else None,
)

app.state.limiter = limiter


@app.exception_handler(RateLimitExceeded)
async def rate_limit_handler(request: Request, exc: RateLimitExceeded):
    return JSONResponse(status_code=429, content={"detail": "Too many requests. Slow down."})


# ── CORS ──────────────────────────────────────────────────────────────────────
_allowed_origins_env = os.getenv(
    "ALLOWED_ORIGINS",
    "http://localhost:3000,http://localhost:3001,https://acad-loop.vercel.app"
)
_extra_origins = [o.strip() for o in _allowed_origins_env.split(",") if o.strip()]

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "https://acad-loop.vercel.app",
        "https://getratiod.lol",
        "https://www.getratiod.lol",
        "https://api.getratiod.lol",
        *_extra_origins,
        "http://localhost:3000",
        "http://localhost:3001",
        "http://localhost:9002",
        "http://localhost:5500",
        "http://127.0.0.1:5500",
        "http://localhost:8000",
        "http://127.0.0.1:8000",
        "http://localhost:5173",
        "http://127.0.0.1:5173",
    ],
    allow_origin_regex=r"^https?://(localhost|127\.0\.0\.1)(:\d+)?$",
    allow_credentials=True,   # needed for httpOnly cookie auth
    allow_methods=["*"],
    allow_headers=["*"],
    max_age=86400,
)

app.add_middleware(GZipMiddleware, minimum_size=1000)

# ── Static files (uploaded images) ───────────────────────────────────────────
UPLOAD_DIR = os.getenv("UPLOAD_DIR", "./uploads")
os.makedirs(UPLOAD_DIR, exist_ok=True)
app.mount("/uploads", StaticFiles(directory=UPLOAD_DIR), name="uploads")

# ── Frontend static assets ───────────────────────────────────────────────────
FRONTEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "frontend"))
if os.path.exists(FRONTEND_DIR):
    css_dir = os.path.join(FRONTEND_DIR, "css")
    js_dir = os.path.join(FRONTEND_DIR, "js")
    images_dir = os.path.join(FRONTEND_DIR, "images")
    if os.path.exists(css_dir):
        app.mount("/css", StaticFiles(directory=css_dir), name="frontend-css")
    if os.path.exists(js_dir):
        app.mount("/js", StaticFiles(directory=js_dir), name="frontend-js")
    if os.path.exists(images_dir):
        app.mount("/images", StaticFiles(directory=images_dir), name="frontend-images")
    app.mount("/app", StaticFiles(directory=FRONTEND_DIR, html=True), name="frontend-app")

# ── HMAC security middleware (AcadLoop legacy) ────────────────────────────────
HMAC_SECRET = os.getenv("HMAC_SECRET", "")


def _verify_hmac(sig_header: str, body: bytes) -> bool:
    if not HMAC_SECRET:
        return True
    try:
        parts = dict(p.split("=", 1) for p in sig_header.split(","))
        timestamp = int(parts["t"])
        received = parts["v1"]
        if abs(time.time() - timestamp) > 300:
            return False
        body_hash = hashlib.sha256(body).hexdigest()
        message = f"{timestamp}.{body_hash}".encode()
        expected = hmac.new(HMAC_SECRET.encode(), message, hashlib.sha256).hexdigest()
        return hmac.compare_digest(received, expected)
    except Exception:
        return False


@app.middleware("http")
async def security_middleware(request: Request, call_next):
    # Skip OPTIONS (CORS pre-flight) and CampusOps routes (they use JWT)
    if request.method == "OPTIONS":
        return await call_next(request)

    campusops_prefixes = ("/auth/", "/complaints", "/resources", "/requests",
                          "/admin/", "/analytics/", "/notifications/", "/uploads/")
    if any(request.url.path.startswith(p) for p in campusops_prefixes):
        return await call_next(request)

    if os.getenv("ENV") == "development":
        return await call_next(request)

    if request.url.path in ("/feedback", "/version", "/api/announcements"):
        return await call_next(request)

    body = await request.body()

    async def receive():
        return {"type": "http.request", "body": body}

    request._receive = receive

    sig = request.headers.get("X-Ratio-Sig", "")
    if not _verify_hmac(sig, body):
        return PlainTextResponse(status_code=403, content="forbidden")

    return await call_next(request)


# ── HTML SPA Middleware for browser deep links (QA Test 13) ───────────────────
@app.middleware("http")
async def spa_html_middleware(request: Request, call_next):
    # Intercept browser page requests that expect HTML
    accept = request.headers.get("accept", "")
    path = request.url.path
    if "text/html" in accept and request.method == "GET":
        # Don't intercept API endpoints explicitly under /api/, static assets, docs, or downloads with format=csv
        if not path.startswith(("/api/", "/css/", "/js/", "/images/", "/uploads/", "/docs", "/redoc", "/openapi.json")) and "format=csv" not in str(request.query_params):
            if path != "/" and path != "":
                index_file = os.path.join(FRONTEND_DIR, "index.html")
                if os.path.exists(index_file):
                    from fastapi.responses import FileResponse
                    return FileResponse(index_file)
    return await call_next(request)


# ─────────────────────────────────────────────────────────────────────────────
# CampusOps routers
# ─────────────────────────────────────────────────────────────────────────────

app.include_router(auth_router)
app.include_router(complaints_router)
app.include_router(resources_router)
app.include_router(admin_router)
app.include_router(analytics_router)
app.include_router(notifications_router)
app.include_router(acadloop_router)

# Also mount under /api (PRD Section 1.3: REST under /api/*)
app.include_router(auth_router, prefix="/api")
app.include_router(complaints_router, prefix="/api")
app.include_router(resources_router, prefix="/api")
app.include_router(admin_router, prefix="/api")
app.include_router(analytics_router, prefix="/api")
app.include_router(notifications_router, prefix="/api")
app.include_router(acadloop_router, prefix="/api")

@app.get("/me", response_model=UserOut, tags=["Auth"])
@app.get("/api/me", response_model=UserOut, tags=["Auth"])
async def get_me(current_user: User = Depends(get_current_user)):
    return current_user


# ── Server-Sent Events (SSE) stream (PRD 1.4 & 5.3) ──────────────────────────
from fastapi.responses import StreamingResponse

@app.get("/api/events", tags=["Realtime"])
@app.get("/events", tags=["Realtime"])
async def sse_events(current_user: Optional[User] = Depends(get_current_user_optional)):
    user_id = current_user.id if current_user else None
    return StreamingResponse(
        subscribe(user_id=user_id),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


# ─────────────────────────────────────────────────────────────────────────────
# Common endpoints
# ─────────────────────────────────────────────────────────────────────────────

@app.get("/")
async def root():
    index_file = os.path.join(FRONTEND_DIR, "index.html")
    if os.path.exists(index_file):
        from fastapi.responses import FileResponse
        return FileResponse(index_file)
    return {"status": "ok", "service": "SRM CampusOps + AcadLoop", "docs": "/docs"}


@app.get("/version")
async def get_version():
    return {"version": "3.0.0", "modules": ["campusops", "acadloop" if ACADLOOP_ENABLED else "acadloop-disabled"]}


@app.get("/health")
async def health():
    return {"status": "ok", "time": datetime.utcnow().isoformat()}


@app.post("/feedback")
@limiter.limit("3/minute")
async def submit_feedback(request: Request):
    webhook_url = os.getenv("DISCORD_WEBHOOK", "")
    if not webhook_url:
        raise HTTPException(status_code=500, detail="Not configured")
    body = await request.json()
    async with httpx.AsyncClient() as client:
        res = await client.post(webhook_url, json=body, timeout=8.0)
    if not res.is_success:
        raise HTTPException(status_code=502, detail="Failed to deliver")
    return {"ok": True}


# ─────────────────────────────────────────────────────────────────────────────
# AcadLoop — TinyOCR captcha solver
# ─────────────────────────────────────────────────────────────────────────────

TINYOCR_URL = os.getenv("TINYOCR_URL", "http://127.0.0.1:8080")
TINYOCR_API_KEY = os.getenv("TINYOCR_API_KEY", "")
_ocr_client: httpx.AsyncClient | None = None


async def _get_ocr_client() -> httpx.AsyncClient:
    global _ocr_client
    if _ocr_client is None or _ocr_client.is_closed:
        headers = {}
        if TINYOCR_API_KEY:
            headers["x-api-key"] = TINYOCR_API_KEY
        _ocr_client = httpx.AsyncClient(base_url=TINYOCR_URL, headers=headers, timeout=3.0)
    return _ocr_client


async def _solve_captcha_bytes(image_bytes: bytes) -> tuple[bool, str, int]:
    try:
        ocr = await _get_ocr_client()
        resp = await ocr.post("/predict", content=image_bytes, headers={"content-type": "image/png"})
        if resp.status_code == 200:
            return True, resp.json().get("text", ""), 200
        return False, f"TinyOCR error ({resp.status_code})", resp.status_code
    except Exception as e:
        return False, f"TinyOCR failed: {e}", 503


async def _solve_captcha_url(image_url: str) -> str | None:
    try:
        async with httpx.AsyncClient(timeout=5.0) as dl:
            img_resp = await dl.get(image_url)
            if img_resp.status_code != 200:
                return None
        ok, text, _ = await _solve_captcha_bytes(img_resp.content)
        return text if ok else None
    except Exception:
        return None


def _get_now():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S.%f")[:-3] + " IST"


@app.post("/captcha/solve")
@limiter.limit("15/minute")
async def solve_captcha_endpoint(request: Request):
    image_bytes = None
    content_type = request.headers.get("content-type", "")

    if "application/json" in content_type:
        body = await request.json()
        raw_img = body.get("image") or body.get("image_b64")
        img_url = body.get("image_url")
        if raw_img:
            if "," in raw_img:
                raw_img = raw_img.split(",", 1)[1]
            image_bytes = base64.b64decode(raw_img)
        elif img_url:
            async with httpx.AsyncClient(timeout=5.0) as dl:
                r = await dl.get(img_url)
                image_bytes = r.content if r.status_code == 200 else None
    else:
        image_bytes = await request.body()

    if not image_bytes:
        raise HTTPException(status_code=400, detail="No image provided")

    ok, text, code = await _solve_captcha_bytes(image_bytes)
    img_b64 = f"data:image/png;base64,{base64.b64encode(image_bytes).decode()}"

    if not ok:
        return JSONResponse(status_code=max(code, 400), content={"success": False, "error": text, "image": img_b64, "text": ""})

    return {"success": True, "text": text, "image": img_b64}


@app.get("/pyq-proxy")
async def pyq_proxy(path: str, q: str = None, limit: int = None, cursor: str = None):
    target_url = f"https://srm-pyq-api.onrender.com{path}"
    params = {k: v for k, v in {"q": q, "limit": limit, "cursor": cursor}.items() if v is not None}
    async with httpx.AsyncClient() as client:
        try:
            response = await client.get(target_url, params=params, timeout=10.0)
            return JSONResponse(status_code=response.status_code, content=response.json())
        except Exception as e:
            raise HTTPException(status_code=500, detail="Failed to fetch from PYQ API")


# ─────────────────────────────────────────────────────────────────────────────
# AcadLoop — Academia scraper endpoints (only if modules available)
# ─────────────────────────────────────────────────────────────────────────────

_portal_captcha_sessions: dict = {}

if ACADLOOP_ENABLED:

    @app.post("/refresh")
    @limiter.limit("3/minute")
    async def refresh_data(creds: Credentials, request: Request):
        start_total = time.time()
        print(f"[API] Incoming REFRESH request for: {creds.username}", flush=True)
        try:
            if not creds.cookies and not creds.password:
                raise HTTPException(status_code=401, detail={"type": "SESSION_EXPIRED"})

            client = AcademiaClient(creds.username, creds.password, creds.cookies)
            if not creds.cookies:
                await client.authenticate(creds.captcha, creds.cdigest)

            res_prof, res_g1, res_g2, res_att = await asyncio.gather(
                client.get_profile_html(),
                client.get_grid_html("Batch_1"),
                client.get_grid_html("batch_2"),
                client.get_attendance_html()
            )
            profile_html = res_prof if isinstance(res_prof, str) else None
            g1_html = res_g1 if isinstance(res_g1, str) else None
            g2_html = res_g2 if isinstance(res_g2, str) else None
            att_html = res_att if isinstance(res_att, str) else None

            session_dead = (profile_html is None or profile_html == "CONCURRENT_ERROR") and \
                           (att_html is None or att_html == "CONCURRENT_ERROR")

            if session_dead and creds.password:
                print(f"  -> [AUTH] Re-authenticating...", flush=True)
                try:
                    await client.authenticate(creds.captcha, creds.cdigest)
                    res_prof, res_g1, res_g2, res_att = await asyncio.gather(
                        client.get_profile_html(), client.get_grid_html("Batch_1"),
                        client.get_grid_html("batch_2"), client.get_attendance_html()
                    )
                    profile_html = res_prof if isinstance(res_prof, str) else None
                    g1_html = res_g1 if isinstance(res_g1, str) else None
                    g2_html = res_g2 if isinstance(res_g2, str) else None
                    att_html = res_att if isinstance(res_att, str) else None
                    session_dead = (profile_html is None or profile_html == "CONCURRENT_ERROR") and \
                                   (att_html is None or att_html == "CONCURRENT_ERROR")
                except Exception as e:
                    err_msg = str(e)
                    if "Invalid credentials" in err_msg:
                        raise HTTPException(status_code=401, detail="Invalid Credentials")
                    raise HTTPException(status_code=503, detail="Academia unavailable")

            if session_dead:
                if not creds.password:
                    raise HTTPException(status_code=401, detail={"type": "SESSION_EXPIRED"})
                raise HTTPException(status_code=503, detail="Academia returned no data.")

            attendance = AttendanceService.parse_attendance(att_html)
            marks = MarksService.parse_test_performance(att_html)
            profile = ProfileService.parse_student_profile(profile_html) if profile_html else None
            courses = CourseService.get_course_map(profile_html) if profile_html else None

            schedule = None
            if profile and courses:
                raw_batch = str(profile.get("batch", "1")).strip()
                actual_batch = raw_batch.split("/")[-1].strip() if "/" in raw_batch else raw_batch
                profile["batch"] = actual_batch
                grid_html = g1_html if actual_batch == "1" else g2_html
                if grid_html:
                    schedule = TimetableService.parse_unified_grid(grid_html, courses)

            current_cookies = {c.name: c.value for c in client.session_handler.client.cookies.jar}
            print(f"[API] Refresh completed in {time.time() - start_total:.2f}s", flush=True)
            res_data = {"success": True, "attendance": attendance, "marks": marks, "cookies": current_cookies}
            if profile:
                res_data["profile"] = profile
            if courses:
                res_data["courses"] = courses
            if schedule:
                res_data["schedule"] = schedule
            return res_data

        except (httpx.NetworkError, httpx.TimeoutException) as e:
            raise HTTPException(status_code=503, detail="Academia server is unreachable.")
        except HTTPException:
            raise
        except Exception as e:
            err_msg = str(e)
            try:
                err_data = json.loads(err_msg)
                if isinstance(err_data, dict) and err_data.get("type") == "CAPTCHA_REQUIRED":
                    raise HTTPException(status_code=401, detail=err_data)
            except Exception:
                pass
            raise HTTPException(status_code=500, detail="Something went wrong.")

    @app.post("/login")
    @limiter.limit("5/minute")
    async def login_academia(creds: LoginCredentials, request: Request):
        start_total = time.time()
        print(f"[API] Incoming login request for: {creds.username}", flush=True)
        try:
            client = AcademiaClient(creds.username, creds.password, creds.cookies)
            if not creds.cookies:
                await client.authenticate(creds.captcha, creds.cdigest)

            res_prof, res_g1, res_g2, res_att = await asyncio.gather(
                client.get_profile_html(), client.get_grid_html("Batch_1"),
                client.get_grid_html("batch_2"), client.get_attendance_html()
            )
            profile_html = res_prof if isinstance(res_prof, str) else None
            g1_html = res_g1 if isinstance(res_g1, str) else None
            g2_html = res_g2 if isinstance(res_g2, str) else None
            att_html = res_att if isinstance(res_att, str) else None

            if not profile_html:
                raise HTTPException(status_code=503, detail="Academia is not fully operational yet.")

            profile = ProfileService.parse_student_profile(profile_html)
            course_map = CourseService.get_course_map(profile_html)
            raw_batch = str(profile.get("batch", "1")).strip()
            actual_batch = raw_batch.split("/")[-1].strip() if "/" in raw_batch else raw_batch
            profile["batch"] = actual_batch
            grid_html = g1_html if actual_batch == "1" else g2_html
            attendance = AttendanceService.parse_attendance(att_html)
            marks = MarksService.parse_test_performance(att_html)
            schedule = {}
            if grid_html:
                schedule = TimetableService.parse_unified_grid(grid_html, course_map)
            current_cookies = {c.name: c.value for c in client.session_handler.client.cookies.jar}
            print(f"[API] Login completed in {time.time() - start_total:.2f}s", flush=True)
            return {
                "success": True, "profile": profile, "attendance": attendance,
                "marks": marks, "schedule": schedule, "courses": course_map,
                "cookies": current_cookies,
            }
        except (httpx.NetworkError, httpx.TimeoutException):
            raise HTTPException(status_code=503, detail="Academia server unreachable.")
        except HTTPException:
            raise
        except Exception as e:
            err_msg = str(e)
            try:
                err_data = json.loads(err_msg)
                if isinstance(err_data, dict) and err_data.get("type") == "CAPTCHA_REQUIRED":
                    raise HTTPException(status_code=401, detail=err_data)
            except Exception:
                pass
            raise HTTPException(status_code=401, detail="Invalid Credentials")

    @app.post("/portal/captcha")
    @limiter.limit("15/minute")
    async def portal_captcha(request: Request):
        session = PortalSession()
        try:
            info = await session.load_captcha()
        except Exception as e:
            raise HTTPException(status_code=503, detail="Portal unavailable.")
        sid = secrets.token_hex(8)
        _portal_captcha_sessions[sid] = session
        if len(_portal_captcha_sessions) > 50:
            for k in list(_portal_captcha_sessions.keys())[:15]:
                old = _portal_captcha_sessions.pop(k, None)
                if old and hasattr(old, "client"):
                    try:
                        asyncio.create_task(old.client.aclose())
                    except Exception:
                        pass
        return {"session": sid, "cdigest": sid, "image": info.get("captcha_image"),
                "captcha_image": info.get("captcha_image"), **info}

    @app.post("/portal/login")
    @limiter.limit("15/minute")
    async def portal_login(creds: PortalCredentials, request: Request):
        if creds.cookies:
            client = PortalClient(creds.cookies)
            att_html, marks, tt_html, prof_html = await asyncio.gather(
                client.get_attendance_html(), client.get_marks_data(),
                client.get_timetable_html(), client.get_profile_html()
            )
            if att_html is None:
                raise HTTPException(status_code=401, detail={"type": "SESSION_EXPIRED"})
            courses, monthly = await asyncio.to_thread(PortalAttendanceService.parse, att_html)
            schedule, course_map = PortalTimetableService.parse(tt_html) if tt_html else ({}, {})
            profile = PortalProfileService.parse(prof_html) if prof_html else None
            res = {
                "success": True, "isPortal": True, "attendance": courses, "monthly": monthly,
                "cookies": {c.name: c.value for c in client.client.cookies.jar},
            }
            if marks: res["marks"] = marks
            if schedule: res["schedule"] = schedule
            if course_map: res["courses"] = course_map
            if profile: res["profile"] = profile
            return res

        session = _portal_captcha_sessions.pop(creds.cdigest, None) if creds.cdigest else None
        if not session:
            session = PortalSession()
            try:
                await session.load_captcha()
            except Exception:
                raise HTTPException(status_code=503, detail="Portal unavailable.")

        netid = (creds.username or "").strip().split("@")[0]
        password = creds.password or ""
        captcha_val = creds.captcha
        ocr_attempts = 0
        login_res = None

        if not captcha_val:
            while ocr_attempts < 4:
                ocr_attempts += 1
                try:
                    if not hasattr(session, "captcha_bytes") or not session.captcha_bytes:
                        await session.load_captcha()
                    ok, solved, _ = await _solve_captcha_bytes(session.captcha_bytes)
                    if not ok or not solved:
                        break
                    res = await session.login(netid, password, solved, telemetry=creds.telemetry)
                    if res.get("ok"):
                        captcha_val = solved
                        login_res = res
                        break
                    if res.get("reason") in ["invalid_credentials", "account_locked"]:
                        login_res = res
                        break
                    elif res.get("reason") == "wrong_captcha":
                        session = PortalSession()
                        await session.load_captcha()
                    else:
                        login_res = res
                        break
                except (httpx.HTTPError, httpx.RequestError):
                    raise HTTPException(status_code=503, detail="Student Portal unreachable.")
                except Exception:
                    break

        if not login_res and captcha_val:
            try:
                login_res = await session.login(netid, password, captcha_val, telemetry=creds.telemetry)
            except Exception:
                raise HTTPException(status_code=401, detail={"type": "INVALID_CREDENTIALS"})

        if not login_res or not login_res.get("ok"):
            reason = login_res.get("reason", "wrong_captcha") if login_res else "wrong_captcha"
            msg = login_res.get("message") if login_res else None
            fresh_session = PortalSession()
            fresh_info = {}
            try:
                fresh_info = await fresh_session.load_captcha()
            except Exception:
                pass
            new_sid = secrets.token_hex(8)
            _portal_captcha_sessions[new_sid] = fresh_session

            detail = {
                "type": reason.upper(), "message": msg or "Login failed.",
                "cdigest": new_sid, "image": fresh_info.get("captcha_image"),
                "captcha_image": fresh_info.get("captcha_image")
            }
            raise HTTPException(status_code=401, detail=detail)

        client = PortalClient(login_res["cookies"])
        try:
            att_html, marks, tt_html, prof_html = await asyncio.gather(
                client.get_attendance_html(), client.get_marks_data(),
                client.get_timetable_html(), client.get_profile_html()
            )
        except Exception:
            att_html, marks, tt_html, prof_html = None, [], None, None

        courses, monthly = await asyncio.to_thread(PortalAttendanceService.parse, att_html) \
            if att_html else ([], [])
        schedule, course_map = PortalTimetableService.parse(tt_html) if tt_html else ({}, {})
        profile = PortalProfileService.parse(prof_html) if prof_html else None

        out = {
            "success": True, "isPortal": True, "attendance": courses, "monthly": monthly,
            "cookies": {c.name: c.value for c in client.client.cookies.jar},
        }
        if marks: out["marks"] = marks
        if schedule: out["schedule"] = schedule
        if course_map: out["courses"] = course_map
        if profile: out["profile"] = profile
        return out

    @app.post("/portal/refresh")
    @limiter.limit("60/minute")
    async def portal_refresh(creds: PortalCredentials, request: Request):
        if not creds.cookies:
            raise HTTPException(status_code=401, detail={"type": "SESSION_EXPIRED"})
        client = PortalClient(creds.cookies)
        att_html, marks = await asyncio.gather(
            client.get_attendance_html(), client.get_marks_data()
        )
        if att_html is None:
            if creds.username and creds.password:
                netid = (creds.username or "").strip().split("@")[0]
                for _ in range(4):
                    session = PortalSession()
                    try:
                        await session.load_captcha()
                        ok, solved, _ = await _solve_captcha_bytes(session.captcha_bytes)
                        if not ok or not solved:
                            await session.client.aclose()
                            break
                        res = await session.login(netid, creds.password, solved)
                        if res.get("ok"):
                            client = PortalClient(res["cookies"])
                            att_html, marks = await asyncio.gather(
                                client.get_attendance_html(), client.get_marks_data()
                            )
                            await session.client.aclose()
                            break
                        await session.client.aclose()
                        if res.get("reason") in ["invalid_credentials", "account_locked"]:
                            break
                    except Exception:
                        try:
                            await session.client.aclose()
                        except Exception:
                            pass
        if att_html is None:
            raise HTTPException(status_code=401, detail={"type": "SESSION_EXPIRED"})

        courses, monthly = await asyncio.to_thread(PortalAttendanceService.parse, att_html)
        res = {
            "success": True, "isPortal": True, "attendance": courses, "monthly": monthly,
            "cookies": {c.name: c.value for c in client.client.cookies.jar},
        }
        if marks:
            res["marks"] = marks
        return res


# ── Announcements (AcadLoop legacy) ──────────────────────────────────────────

_announcements_cache = {
    "latest": {"id": None, "text": "", "image_url": None, "files": [], "created_at": None},
    "history": [], "last_fetched": 0,
}


@app.get("/api/announcements")
async def get_announcements():
    now = time.time()
    if now - _announcements_cache["last_fetched"] < 30 and _announcements_cache["latest"]["id"]:
        return _announcements_cache

    bot_token = os.getenv("DISCORD_BOT_TOKEN", "")
    channel_id = os.getenv("DISCORD_CHANNEL_ID", "")
    if not bot_token or not channel_id:
        return _announcements_cache

    try:
        async with httpx.AsyncClient() as client:
            res = await client.get(
                f"https://discord.com/api/v10/channels/{channel_id}/messages?limit=10",
                headers={"Authorization": f"Bot {bot_token}"}, timeout=5.0
            )
            if res.status_code == 200:
                msgs = res.json()
                if msgs:
                    history = []
                    for msg in msgs:
                        content = msg.get("content", "")
                        attachments = msg.get("attachments", [])
                        image_url = None
                        files = []
                        for att in attachments:
                            if "image" in att.get("content_type", ""):
                                image_url = att.get("url")
                            else:
                                files.append({"name": att.get("filename"), "url": att.get("url")})
                        history.append({
                            "id": msg.get("id"), "text": content, "image_url": image_url,
                            "files": files, "created_at": msg.get("timestamp"),
                        })
                    _announcements_cache["latest"] = history[0]
                    _announcements_cache["history"] = history
                    _announcements_cache["last_fetched"] = now
    except Exception:
        pass

    return _announcements_cache


# ── SPA Catch-all Route (PRD 1.1 & QA Test 13: Refresh mid-flow) ──────────────
from fastapi.responses import FileResponse

@app.get("/{full_path:path}", include_in_schema=False)
async def catch_all_spa(full_path: str):
    # Exclude API endpoints, static uploads, and documentation
    api_prefixes = ("api/", "docs", "redoc", "openapi.json", "captcha/", "uploads/")
    if any(full_path.startswith(p) for p in api_prefixes):
        raise HTTPException(status_code=404, detail="API route not found")

    # If the exact file exists in frontend, serve it
    direct_file = os.path.join(FRONTEND_DIR, full_path)
    if os.path.isfile(direct_file):
        return FileResponse(direct_file)

    # Otherwise return index.html for single-page app client routing
    index_file = os.path.join(FRONTEND_DIR, "index.html")
    if os.path.exists(index_file):
        return FileResponse(index_file)

    raise HTTPException(status_code=404, detail="Page not found")


# ─────────────────────────────────────────────────────────────────────────────
if __name__ == "__main__":
    uvicorn.run("main:app", host="0.0.0.0", port=8000, reload=True)
