# 🏛️ SRM CampusOps + AcadLoop — Unified Campus Intelligence Platform

> **Category**: Institution Innovation & Smart Campus Management  
> **Target Ecosystem**: SRM Institute of Science and Technology (SRMIST, Kattankulathur)  
> **Architecture**: High-Performance Asynchronous FastAPI + Cyberpunk Vanilla CSS/JS SPA + Real-Time SRM Academia Scraper  

---

## 🌟 Executive Summary

Higher education institutions face immense operational friction across three disjointed silos:
1. **Hostel & Facility Maintenance**: Fragmented paper registers or delayed messaging without verifiable SLAs, worker tracking, or accountability.
2. **Resource Allocation & Campus Bookings**: Clashing room bookings, lack of real-time visibility into whether seminar halls, labs, or classrooms are free or occupied, double-booking disasters, and manual approval delays.
3. **Student Academic Life**: Frequent portal timeouts, complex CAPTCHAs, and scattered access to critical attendance thresholds (75% mandatory requirement) and academic records.

**SRM CampusOps + AcadLoop** is a unified, end-to-end smart campus operating system that solves these challenges in a single synchronized interface:
- **Autonomous Service Desk**: AI-assisted complaint logging with SLA breach escalations, live timeline tracking, and before/after verification.
- **Smart Resource Allocation & Booking**: Real-time room availability matrix, atomic double-booking prevention, intelligent alternative recommendation, manager approval pipeline, and full chronological room reservation logs.
- **AcadLoop Live Integration**: Real SRM Academia and Student Portal connection delivering live attendance, internal marks, and timetables without stale mock databases.
- **Unified Real-time Layer**: Server-Sent Events (SSE) dispatching live toasts, notification updates, and status changes across browser sessions instantly.

---

## 🏗️ System Architecture

```mermaid
graph TD
    subgraph ClientLayer ["🖥️ Frontend Client Layer"]
        UI["Cortex Campus Intelligence UI (HTML5 / Vanilla CSS3 / ES6+)"]
        SSE_Client["SSE Real-Time EventSource Listener"]
        SPA["Deep-Linking SPA Router & Modal Workspaces"]
    end

    subgraph APILayer ["⚡ Unified FastAPI Backend (:8000)"]
        AuthRouter["/auth (JWT httpOnly Cookie + RBAC)"]
        ComplaintsRouter["/complaints (Multi-Tier SLA Engine)"]
        ResourcesRouter["/resources (Live Availability & Conflict Engine)"]
        AnalyticsRouter["/analytics (Heatmaps, KPI Utilization & SLA)"]
        NotifRouter["/notifications & /api/events (SSE Real-time Stream)"]
        AcadLoopRouter["/acadloop (Scraper & Portal Client)"]
    end

    subgraph ServiceLayer ["⚙️ Core Engines & Microservices"]
        ConflictEngine["Atomic Conflict & Alternative Engine"]
        AvailabilityEngine["Real-Time Room Availability & Countdown Engine"]
        SlaChecker["Background SLA Checker (60s loop)"]
        ScraperCore["Academia Scraper (Selectolax / LXML / HTTPX)"]
        OcrSolver["TinyOCR Captcha Auto-Solver Service"]
    end

    subgraph StorageLayer ["💾 Persistent Data Layer"]
        DB[(SQLite / PostgreSQL via Async SQLAlchemy)]
        StaticAssets["Static File Storage & Uploads (/uploads)"]
    end

    subgraph ExternalLayer ["🌐 External SRM Services"]
        AcademiaPortal["SRM Academia Portal (academia.srmist.edu.in)"]
        StudentPortal["SRM Student Portal (sp.srmist.edu.in)"]
        VisionAI["Claude Vision / AI Inference API"]
    end

    UI -->|HTTP Requests| APILayer
    SSE_Client <-->|Real-Time Push (SSE)| NotifRouter
    APILayer --> ServiceLayer
    ServiceLayer --> StorageLayer
    AcadLoopRouter --> ScraperCore
    ScraperCore <-->|Live Scraping| AcademiaPortal
    ScraperCore <-->|Auto-Solved Captcha| StudentPortal
    ScraperCore --> OcrSolver
    ComplaintsRouter --> VisionAI
```

---

## 🛠️ Complete Technology Stack

| Layer | Technology | Purpose & Implementation |
|---|---|---|
| **Backend Framework** | **Python 3.11+ / FastAPI** | High-throughput asynchronous REST API with auto-generated Swagger/OpenAPI docs and dependency injection. |
| **ASGI Server** | **Uvicorn (Standard)** | Lightning-fast asynchronous server with reloader and background event loop execution. |
| **ORM & Database** | **SQLAlchemy 2.0 (Async) + SQLite / PostgreSQL** | Full async sessions (`AsyncSession`), transactional integrity, automated migrations, and schema modeling. |
| **Real-Time Layer** | **Server-Sent Events (SSE)** | Native persistent HTTP streaming (`text/event-stream`) delivering real-time notification toasts and status badges without heavy WebSocket overhead. |
| **Scraper Core** | **HTTPX (Async), Selectolax, BeautifulSoup4, LXML** | Zero-mock live scraping of SRM Academia and Student Portals with connection pooling and session persistence. |
| **Captcha Auto-Solver** | **TinyOCR Service / Python Decoders** | Automated solving of SRM Student Portal security CAPTCHAs for hands-free login. |
| **Rate Limiting & Security** | **SlowAPI, bcrypt, PyJWT, HMAC** | Protection against brute-force attacks, tamper-proof `X-Ratio-Sig` signing, and secure `httpOnly` JWT cookies. |
| **Frontend UI/UX** | **Vanilla HTML5, Modern CSS3, JavaScript (ES6+)** | Cyberpunk/glassmorphism dark interface, responsive modal workspaces, and zero external framework lock-in. |
| **Data Visualization** | **HTML5 Canvas, CSS Grid Heatmaps** | Custom 24x7 utilization peak heatmaps, SLA progress meters, and dynamic resource cards. |

---

## 🚀 Key Modules & Feature Highlights

### 1. 🏨 Hostel Service Desk & SLA Governance (CampusOps)
- **Role-Gated Workflow**:
  1. **Student**: Logs complaint with category, description, and up to 3 evidence images. Optional Claude Vision integration for auto-detecting category and priority.
  2. **Warden**: Reviews block-specific tickets, requests student info, or approves with operational remarks.
  3. **Hostel Office Admin**: Central review, cross-block dispatch, and assignment to specific skilled workers (Plumbing, Electrical, Carpentry, etc.).
  4. **Maintenance Worker**: Mobile-optimized status updates (`IN_PROGRESS` → `RESOLVED`) with mandatory completion proof photo.
  5. **Student Confirmation**: Student verifies the work, gives 1–5 star rating, and closes or reopens the ticket.
- **Proactive SLA Engine**:
  - Background checker sweeps open tickets every 60 seconds.
  - **80% SLA**: Warning notification sent to student and warden.
  - **100% SLA**: Automatic breach flagged on dashboard and notified to Hostel Office.
  - **150% SLA**: Urgent escalation notified directly to Super Admin for immediate intervention.

### 2. 🏛️ Smart Resource Allocation & Reservation Management
- **Live Room Availability Engine**:
  - Automatically computes whether any room, lab, or seminar hall is currently **`🟢 FREE`**, **`🔴 OCCUPIED`**, or **`🔧 MAINTENANCE`**.
  - Displays human-readable countdowns: e.g. `🟢 FREE until Tomorrow, 10:00 AM` or `🟢 FREE indefinitely (No upcoming reservations scheduled)`.
  - When occupied, shows exactly until what day and time it remains occupied, along with occupant and purpose metadata.
- **Atomic Conflict Prevention Engine**:
  - Enforces database-level transaction re-checks before allocation (`check_conflict`).
  - Completely prevents double-booking race conditions between simultaneous applicants.
- **Automated Alternative Suggestion Engine**:
  - If a requested slot is booked, automatically calculates:
    1. Equivalent free facilities of the same type ranked by capacity proximity.
    2. Nearest available free slots on the same resource (±3 hours or next 3 days).
- **Manager Approval & Room Logs Matrix**:
  - Automatic broadcast notification to all Resource Managers when a new booking request is submitted.
  - Dedicated Manager tab featuring:
    - **Pending Approvals Queue**: Requester name, department, time slot, purpose, and one-click `✓ Approve & Allocate` or `✕ Reject`.
    - **Room Availability & Booking Logs Matrix**: Live search/filter across all campus rooms with instant stat counters (`Total`, `Free`, `Occupied`).
    - **Chronological Reservation Audit Modal**: View the complete past, current, and upcoming reservation history for every room.

### 3. 🎓 Real-Time AcadLoop SRM Scraper
- **Direct SRM Server Connection**:
  - Connects live to `academia.srmist.edu.in` and `sp.srmist.edu.in`.
  - Never serves stale or mocked student profiles—fetches live from SRM servers.
- **Attendance & Margin Calculator**:
  - Calculates real-time total course hours, attended classes, and exact attendance percentage.
  - **75% Safety Calculator**: Computes exactly how many classes a student can safely skip or must attend to remain eligible for semester exams.
- **Internal Marks & CGPA Breakdown**:
  - Real-time tabular breakdown of Cycle Tests (CT-1, CT-2), Model Exams, Lab assessments, and assignments.
- **Live Timetable Grid**:
  - Days 1 to 5 timetable mapping with room numbers, course codes, and slot timings.
- **Automated CAPTCHA Solver**:
  - Deep-learning/OCR micro-engine to automatically solve portal CAPTCHAs without user frustration.

### 4. 📊 Analytics, Utilization & SLA Dashboard
- **Campus Utilization Metrics**:
  - Calculates percentage utilization for labs, seminar halls, and study areas.
- **Peak Hours Heatmap**:
  - 7-day x 12-hour (8:00 AM – 8:00 PM) density heatmap revealing peak traffic and idle slots across all facilities.
- **SLA Breach Monitoring**:
  - Category-wise resolution speeds, warden approval latency, and contractor performance scores.
- **Export Capabilities**:
  - One-click export to CSV for institutional audit and accreditation reporting.

### 5. 🔔 Real-Time Event Bus (Server-Sent Events)
- Sub-second notification delivery across connected sessions via native `EventSource`.
- Real-time updates for:
  - New booking requests dispatched to Manager.
  - Booking approvals/rejections notified to Requester.
  - Complaint status transitions (Warden approved, worker dispatched, task finished).
  - SLA breach warnings and escalations.

---

## 👥 Role-Based Access Control (RBAC) Matrix

| User Role | Service Desk Permissions | Resource Allocation Permissions | AcadLoop Access | Analytics & Admin Access |
|---|---|---|---|---|
| **Student** | Create ticket, view personal tickets, reply, close & rate | Browse resources, view availability, submit booking requests | Full live student data (Attendance, Marks, Timetable) | Personal dashboard only |
| **Faculty** | Create department maintenance requests | Book classrooms, labs, halls with priority scheduling | Faculty portal access | Departmental bookings |
| **Warden** | Approve/reject tickets for assigned hostel block, add remarks | View hostel study rooms and common facilities | N/A | Block-level SLA metrics |
| **Hostel Office** | Approve tickets, assign workers, monitor block SLAs | View campus allocations | N/A | Full hostel SLA and breach tracker |
| **Maintenance Worker** | View assigned jobs, mark In-Progress, upload proof, complete | N/A | N/A | Personal job history |
| **Resource Manager** | View facility maintenance tickets | Full approval/rejection authority, blackouts, operating rules, room logs | N/A | Facility utilization metrics & heatmaps |
| **Super Admin** | Full campus-wide ticket control & breach escalations | Full resource control & emergency overrides | System scraper diagnostics | Full user management, category CRUD, system export |

---

## 🔑 Demo Login Credentials

Pre-seeded accounts ready for live demonstration:

| Role | Email | Password | Assigned Scope |
|---|---|---|---|
| **Super Admin** | `admin@srmist.edu.in` | `Admin@123` | Institutional Campus Master |
| **Resource Manager** | `manager@srmist.edu.in` | `ResMgr@123` | Campus Facilities & Allocations |
| **Resource Manager 2** | `resmgr@srmist.edu.in` | `ResMgr@123` | Campus Facilities & Allocations |
| **Faculty Member** | `faculty@srmist.edu.in` | `Faculty@123` | Department of CSE |
| **Student Demo** | `student@srmist.edu.in` | `Student@123` | Student (Room 204, Block A) |
| **Student Demo 2** | `ra23110000@srmist.edu.in` | `Student@123` | Student (Room 205, Block A) |
| **Warden (Block A)** | `warden@srmist.edu.in` | `Warden@123` | Block A Hostel |
| **Hostel Office** | `office@srmist.edu.in` | `Office@123` | Central Hostel Administration |
| **Maintenance Worker** | `worker@srmist.edu.in` | `Worker@123` | Electrician (Estate Maintenance) |

---

## ⚡ Quick Start Guide

### 1. Prerequisites
- Python 3.10, 3.11, or 3.12 installed
- Git installed

### 2. Clone and Setup Environment
```bash
git clone <repository-url>
cd Dont/campusops
```

### 3. Install Dependencies
```bash
pip install -r requirements.txt
```

### 4. Initialize Database & Seed Demo Data
```bash
python seed.py
```
*Creates all tables, initial categories, hostel blocks, 15 campus resources, 30 historical complaints, 40 booking records, and SLA rules.*

### 5. Launch the Unified Server
```bash
uvicorn main:app --reload --host 127.0.0.1 --port 8000
```

### 6. Access the Application
- **Campus Intelligence Dashboard**: [http://127.0.0.1:8000](http://127.0.0.1:8000)
- **Interactive Swagger API Docs**: [http://127.0.0.1:8000/docs](http://127.0.0.1:8000/docs)
- **Alternative ReDoc API Docs**: [http://127.0.0.1:8000/redoc](http://127.0.0.1:8000/redoc)

---

## 🎬 5-Minute Live Presentation Script for Judges

| Time | Segment | Action / Demonstration | Key Judge Takeaway |
|---|---|---|---|
| **0:00 - 1:00** | **The Problem & Platform Overview** | Open dashboard (`http://127.0.0.1:8000`). Show Cyberpunk UI, live notifications bell, and quick persona switcher. | Complete institutional unification; not just a toy prototype. |
| **1:00 - 2:15** | **Smart Resource Booking & Conflict Engine** | Click **Resource Allocation & Booking**. Note the `🟢 FREE until...` badge on cards. Select **Classroom 202**, submit a booking. Switch to second user attempting same slot → show instant atomic conflict detection & automatic alternative ranking. | Atomic transactional integrity; solves real campus double-booking problems. |
| **2:15 - 3:15** | **Manager Approvals & Live Room Logs** | Log in as **Resource Manager** (`manager@srmist.edu.in`). View pending approval request with requester details. Click `✓ Approve & Allocate`. Switch to `📊 Room Availability & Booking Logs` subtab: demonstrate live status counter, search filter, and open `📜 Room History Logs` to show the full chronological audit trail. | Complete operational transparency for campus facility managers. |
| **3:15 - 4:15** | **Hostel Service Desk & SLA Lifecycle** | Switch to **Student** (`student@srmist.edu.in`). Submit complaint (`Electrical` / `Fan malfunction`). Show live timeline. Log in as **Warden** to approve → **Hostel Office** assigns worker → **Worker** marks complete with proof. Show SLA progress bar. | Transparent multi-tier accountability with automated escalation safeguards. |
| **4:15 - 5:00** | **AcadLoop Live Scraping & Conclusion** | Open **AcadLoop Workspace**. Enter SRM Net ID / password to fetch live attendance, 75% margin calculation, and timetable. Summarize tech stack and architectural strengths. | Direct real-world utility for 50,000+ SRM students and campus staff. |

---

## 🔒 Security & Reliability Architecture

1. **Authentication**: JWT tokens stored in encrypted `httpOnly`, `SameSite=Lax` cookies, preventing token theft via Cross-Site Scripting (XSS).
2. **Password Protection**: Passwords salted and hashed with `bcrypt`.
3. **Double-Booking Immunity**: High-concurrency conflict detection executed inside database transactions with explicit slot isolation.
4. **Rate Limiting**: Critical endpoints guarded by SlowAPI limiting abuse against portal scrapers and login forms.
5. **Request Integrity**: Internal scraper endpoints protected via HMAC cryptographic signatures (`X-Ratio-Sig`).
6. **Graceful Fallbacks**: Offline fallback modes ensuring zero interface crash even if external university portals experience downtime.

---

## 📂 Project Directory Structure

```
Dont/
├── campusops/                      # Main Application Server
│   ├── main.py                     # FastAPI entry point, SSE stream & SPA routing
│   ├── seed.py                     # Complete campus mock data seeder
│   ├── requirements.txt            # Python dependencies
│   ├── .env                        # Environment configurations
│   ├── campusops.db                # SQLite database (auto-generated)
│   ├── core/
│   │   ├── auth.py                 # JWT token management, cookie handling & RBAC
│   │   ├── database.py             # SQLAlchemy Async models & connection setup
│   │   └── events.py               # Server-Sent Events broker & notification dispatcher
│   ├── models/
│   │   └── schemas.py              # Pydantic schemas with strict validation
│   ├── routers/
│   │   ├── auth.py                 # Login, register, logout & user info
│   │   ├── complaints.py           # Multi-tier Service Desk & SLA workflow
│   │   ├── resources.py            # Live availability, conflict check, bookings & logs
│   │   ├── admin.py                # User roles, category management & worker rosters
│   │   ├── analytics.py            # Facility utilization, peak heatmaps & SLA tracker
│   │   ├── notifications.py        # User notifications & read receipt status
│   │   └── acadloop.py             # SRM Academia & Portal scraper bridge
│   ├── acadloop/                   # Standalone Scraper Engine
│   │   ├── core/                   # Academia client, Portal client & decoders
│   │   └── services/               # Attendance, Marks, Timetable & Profile parsers
│   └── static/                     # Bundled frontend production mirror
├── frontend/                       # Client Application
│   ├── index.html                  # Cyberpunk single-page dashboard & modal workspaces
│   ├── css/
│   │   └── cortex.css              # Glassmorphism dark design system & responsive layout
│   └── js/
│       ├── cortex-app.js           # Core application controller & modal managers
│       ├── api.js                  # CampusOps & AcadLoop client API bindings
│       └── tree.js                 # Interactive canvas visualization engine
└── README.md                       # Comprehensive Presentation Guide
```

---

## 🏆 Innovation & Impact Summary

| Dimension | Legacy Manual Process | SRM CampusOps + AcadLoop |
|---|---|---|
| **Hostel Maintenance** | Paper logbooks, 3–7 day delays, zero proof of completion | Mobile ticketing, live tracking, automated SLA breach escalations |
| **Room Reservations** | Physical approval letters, double-booked halls, uncertain availability | Live room availability pills (`🟢 FREE until...`), atomic conflict prevention, instant manager approvals |
| **Student Academics** | Clunky portal UI, manual attendance calculations, CAPTCHA fatigue | Zero-click attendance margin calculator, auto-solved CAPTCHAs, modern timetable view |
| **Administrative Visibility**| Departmental guesswork, no utilization data | 24x7 peak usage heatmaps, worker performance scores, and exportable CSV reports |

---

*Engineered with precision for the SRMIST Community.*
