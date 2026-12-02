/**
 * CampusOps CORTEX — Complete Application Controller
 * Fully wired to FastAPI backend matching SRM CampusOps PRD specifications.
 */

// ── Application State ───────────────────────────────────── //
let _currentUser = null;
let _categories  = [];
let _blocks      = [];
let _workers     = [];
let _sseSource   = null;
let _currentTabState = {};

// ── Initialization & Auth Gate ──────────────────────────── //
async function initApp() {
  if (typeof window.initEnvironmentEngine === 'function') {
    window.initEnvironmentEngine();
  }
  try {
    _currentUser = await CAMPUSOPS_API.me();
    updateNavAvatar();
    await loadMeta();
    updateCardLocks();
    loadNotificationBadge();
    initSSE();
    wireEventListeners();

    // Route to initial URL path or deep link
    const path = window.location.pathname + window.location.search;
    navigateToRoute(path || '/', false);
  } catch (_) {
    // Unauthenticated user
    _currentUser = null;
    updateNavAvatar();
    updateCardLocks();
    wireEventListeners();
    const pathname = window.location.pathname;
    if (pathname && pathname !== '/' && !pathname.startsWith('/login')) {
      showLoginModal(pathname + window.location.search);
    }
  }
}

function updateNavAvatar() {
  const avatarEl = document.getElementById('global-profile-avatar');
  const rolePill = document.getElementById('nav-role-pill');
  if (avatarEl) {
    avatarEl.textContent = _currentUser ? (_currentUser.name || 'U')[0].toUpperCase() : '?';
    avatarEl.title = _currentUser ? `${_currentUser.name} (${_currentUser.role})` : 'Click to Sign In';
    avatarEl.onclick = () => {
      if (_currentUser) {
        navigateToRoute('/account');
      } else {
        showLoginModal();
      }
    };
  }
  if (rolePill) {
    rolePill.textContent = _currentUser ? _currentUser.role : 'GUEST';
    rolePill.style.color = _currentUser ? '#8fba4e' : '#9ca3af';
  }
}

async function loadMeta() {
  try {
    [_categories, _blocks, _workers] = await Promise.all([
      CAMPUSOPS_API.getCategories(),
      CAMPUSOPS_API.getBlocks(),
      CAMPUSOPS_API.getWorkers(),
    ]);
  } catch (_) {}
}

// ── Realtime SSE Connection (Module 4 & Cross-Module) ───── //
function initSSE() {
  if (_sseSource) {
    try { _sseSource.close(); } catch (_) {}
  }
  try {
    _sseSource = new EventSource(`${CAMPUSOPS_API.base}/api/events`);
    
    _sseSource.onmessage = (event) => {
      try {
        const data = JSON.parse(event.data);
        handleLiveEvent(data);
      } catch (_) {}
    };

    _sseSource.addEventListener('notification.new', (event) => {
      try {
        const data = JSON.parse(event.data);
        handleLiveEvent({ event: 'notification.new', payload: data });
      } catch (_) {}
    });

    _sseSource.addEventListener('complaint.updated', (event) => {
      try {
        const data = JSON.parse(event.data);
        handleLiveEvent({ event: 'complaint.updated', payload: data });
      } catch (_) {}
    });

    _sseSource.addEventListener('booking.updated', (event) => {
      try {
        const data = JSON.parse(event.data);
        handleLiveEvent({ event: 'booking.updated', payload: data });
      } catch (_) {}
    });

    _sseSource.addEventListener('sla.warning', (event) => {
      try {
        const data = JSON.parse(event.data);
        handleLiveEvent({ event: 'sla.warning', payload: data });
      } catch (_) {}
    });
  } catch (err) {
    console.warn('SSE connection failed:', err);
  }
}

function handleLiveEvent(msg) {
  const ev = msg.event;
  const payload = msg.payload || {};

  if (ev === 'notification.new') {
    loadNotificationBadge();
    showToast(`🔔 ${payload.title || 'New Notification'}: ${payload.message || ''}`, 'info');
    if (isWorkspaceVisible('ws-notifications')) {
      loadNotificationsList();
    }
  } else if (ev === 'complaint.updated') {
    if (isWorkspaceVisible('ws-complaints')) {
      loadComplaintsList();
      loadReviewQueue();
    }
    updateCardBadges();
  } else if (ev === 'booking.updated') {
    if (isWorkspaceVisible('ws-resources')) {
      loadPendingRequests();
      loadManagerApprovals();
      renderResourceCalendar();
    }
    updateCardBadges();
  } else if (ev === 'sla.warning') {
    showToast(`⚠️ SLA Alert: Ticket ${payload.ticket_no || ''} SLA warning!`, 'warning');
    updateCardBadges();
  }
}

// ── Client-Side Router & Deep Links (Section 1.1 & 9) ──── //
function navigateToRoute(route, push = true) {
  if (!route) route = '/';
  
  // Clean route
  const [pathPart, queryPart] = route.split('?');
  const params = new URLSearchParams(queryPart || '');

  // Auth Guard (Section 1.2)
  if (!_currentUser && pathPart !== '/' && pathPart !== '/login' && pathPart !== '/register') {
    showLoginModal(route);
    return;
  }

  // Update browser history
  if (push && window.location.pathname + window.location.search !== route) {
    window.history.pushState({ route }, '', route);
  }

  // Route Dispatcher
  if (pathPart === '/' || pathPart === '/home') {
    closeAllWorkspaces();
    navigateToPage('home');
    updateCardBadges();
    return;
  }

  if (pathPart === '/login') {
    showLoginModal();
    return;
  }

  // Service Desk Routes
  if (pathPart.startsWith('/service-desk')) {
    openWorkspace('ws-complaints');
    if (pathPart === '/service-desk/new') {
      switchComplaintsTab('new');
      if (params.get('focus') === 'ai') {
        const fileIn = document.getElementById('complaint-photo-input');
        if (fileIn) fileIn.focus();
        showToast('Attach a photo for instant Claude AI Triage suggestion', 'info');
      }
    } else if (pathPart === '/service-desk/timeline') {
      switchComplaintsTab('timeline');
    } else if (pathPart === '/service-desk/queue') {
      switchComplaintsTab('queue');
    } else if (pathPart.match(/^\/service-desk\/\d+$/)) {
      const ticketId = parseInt(pathPart.split('/')[2]);
      switchComplaintsTab('timeline');
      showComplaintDetail(ticketId);
    } else {
      switchComplaintsTab('list');
      if (params.get('filter')) {
        const sel = document.getElementById('complaints-filter-status');
        if (sel) sel.value = params.get('filter').toUpperCase();
        loadComplaintsList();
      }
    }
    return;
  }

  // Resource Booking Routes
  if (pathPart.startsWith('/resources')) {
    openWorkspace('ws-resources');
    if (pathPart === '/resources/calendar') {
      switchResourcesTab('calendar');
    } else if (pathPart === '/resources/requests') {
      switchResourcesTab('requests');
    } else if (pathPart === '/resources/manage') {
      switchResourcesTab('manage');
    } else if (pathPart === '/resources/book') {
      switchResourcesTab('book');
      if (params.get('demo') === 'conflict') {
        prefillConflictDemo();
      } else if (params.get('view') === 'alternatives') {
        prefillConflictDemo(true);
      }
    } else {
      switchResourcesTab('browse');
    }
    return;
  }

  // Analytics Routes
  if (pathPart.startsWith('/analytics')) {
    openWorkspace('ws-analytics');
    if (pathPart === '/analytics/utilization') {
      switchAnalyticsTab('utilization');
    } else if (pathPart === '/analytics/heatmap') {
      switchAnalyticsTab('heatmap');
    } else if (pathPart === '/analytics/sla') {
      switchAnalyticsTab('sla');
    } else {
      switchAnalyticsTab('overview');
    }
    return;
  }

  // Notifications Routes
  if (pathPart.startsWith('/notifications')) {
    openWorkspace('ws-notifications');
    const filter = params.get('filter') || 'all';
    filterNotifications(filter);
    if (params.get('action') === 'mark-all') {
      markAllNotificationsRead();
    }
    return;
  }

  // AcadLoop Routes
  if (pathPart.startsWith('/acadloop') || pathPart === '/marks' || pathPart === '/timetable') {
    openWorkspace('ws-acadloop');
    if (pathPart === '/acadloop/attendance') {
      switchAcadLoopTab('attendance');
    } else if (pathPart === '/acadloop/marks' || pathPart === '/marks') {
      switchAcadLoopTab('marks');
    } else if (pathPart === '/acadloop/timetable' || pathPart === '/timetable') {
      switchAcadLoopTab('timetable');
    } else if (pathPart === '/acadloop/profile') {
      switchAcadLoopTab('profile');
    } else {
      switchAcadLoopTab('sync');
    }
    return;
  }

  // Admin Routes
  if (pathPart.startsWith('/admin')) {
    // Role protection for Admin (Section 1.2 & 7)
    if (_currentUser && !['SUPER_ADMIN', 'HOSTEL_OFFICE'].includes(_currentUser.role)) {
      showToast('Requires Super Admin or Office role', 'error');
      navigateToRoute('/', true);
      return;
    }
    openWorkspace('ws-admin');
    if (pathPart === '/admin/roles') {
      switchAdminTab('roles');
    } else if (pathPart === '/admin/blocks') {
      switchAdminTab('blocks');
    } else if (pathPart === '/admin/categories') {
      switchAdminTab('categories');
    } else if (pathPart === '/admin/sla') {
      switchAdminTab('sla');
    } else if (pathPart === '/admin/workers') {
      switchAdminTab('workers');
    } else if (pathPart === '/admin/audit') {
      switchAdminTab('audit');
    } else {
      switchAdminTab('users');
    }
    return;
  }

  // Account Route
  if (pathPart === '/account') {
    openWorkspace('ws-account');
    return;
  }

  // Fallback
  navigateToPage('home');
}

window.addEventListener('popstate', () => {
  navigateToRoute(window.location.pathname + window.location.search, false);
});

// ── Campus Modules Dictionary & Agent Side Panel ─────────── //
const CAMPUS_MODULES = {
  '/service-desk': {
    agentKey: 'research',
    appleId: 'apple-research',
    icon: '🎫',
    name: 'Hostel Service Desk',
    badgeText: 'SERVICE DESK ROOT',
    color: '#ff4d4d',
    status: 'LIVE',
    desc: 'Submit, track, and resolve hostel maintenance complaints with AI photo triage, worker assignment, and SLA enforcement.',
    tags: [
      { label: 'AI Triage', route: '/service-desk/new?focus=ai' },
      { label: 'Photo Upload', route: '/service-desk/new' },
      { label: 'Timeline', route: '/service-desk/timeline' },
      { label: 'Review Queue', route: '/service-desk/queue' }
    ],
    activities: [
      { text: 'Electrical issue reported in Block A Room 204', time: '5m ago' },
      { text: 'Ticket HST-2026-00005 Closed ⭐⭐⭐⭐⭐', time: '1h ago' },
      { text: 'Worker assigned to plumbing maintenance', time: '2h ago' }
    ],
    actionText: 'Open Service Desk Workspace →'
  },
  '/resources': {
    agentKey: 'analyze',
    appleId: 'apple-analyze',
    icon: '🏛️',
    name: 'Smart Resource Allocation',
    badgeText: 'RESOURCE ROOT',
    color: '#c084fc',
    status: 'LIVE',
    desc: 'Book labs, seminar halls, auditoriums, and vehicles with instant conflict detection, alternatives generator, and approval workflow.',
    tags: [
      { label: 'Conflict Detection', route: '/resources/book?demo=conflict' },
      { label: 'Calendar', route: '/resources/calendar' },
      { label: 'Alternatives', route: '/resources/book?view=alternatives' },
      { label: 'Pending Requests', route: '/resources/requests' }
    ],
    activities: [
      { text: 'Seminar Hall 1 reserved for Tech Talk', time: '15m ago' },
      { text: 'Lab conflict detected & alternative suggested', time: '40m ago' },
      { text: 'Bus Booking #VB-102 approved by Manager', time: '3h ago' }
    ],
    actionText: 'Open Booking Panel →'
  },
  '/acadloop': {
    agentKey: 'strategize',
    appleId: 'apple-strategize',
    icon: '🎓',
    name: 'SRM Academia Live Sync',
    badgeText: 'ACADLOOP ROOT',
    color: '#818cf8',
    status: 'LIVE',
    desc: 'Live authenticated connection to SRM Academia and Student Portal (sp.srmist.edu.in). Attendance tracking, bunk margin, internal marks, and timetable.',
    tags: [
      { label: 'Live Portal Sync', route: '/acadloop' },
      { label: 'Attendance %', route: '/acadloop/attendance' },
      { label: 'Internal Marks', route: '/acadloop/marks' },
      { label: 'Timetable', route: '/acadloop/timetable' }
    ],
    activities: [
      { text: 'Real server connection to sp.srmist.edu.in', time: 'Active' },
      { text: 'Live captcha verification stream enabled', time: 'Live' },
      { text: 'Course attendance calculated: 85.4% average', time: 'Synced' }
    ],
    actionText: 'Open AcadLoop Sync →'
  },
  '/acadloop/attendance': {
    agentKey: 'attendance',
    appleId: 'apple-attendance',
    icon: '📈',
    name: 'Attendance & Bunk Calculator',
    badgeText: 'ACADEMIC INTEL',
    color: '#a3e635',
    status: 'LIVE',
    desc: 'Course-wise attendance tracking, minimum 75% margin calculation, bunks remaining, and required classes to reach target attendance.',
    tags: [
      { label: 'Bunk Calculator', route: '/acadloop/attendance' },
      { label: '75% Eligibility', route: '/acadloop/attendance' },
      { label: 'Course Breakdown', route: '/acadloop/attendance' },
      { label: 'Portal Sync', route: '/acadloop' }
    ],
    activities: [
      { text: 'Attendance calculated across all registered courses', time: 'Active' },
      { text: 'Safe bunks calculated for 75% eligibility threshold', time: 'Live' },
      { text: 'Course-wise hours conducted & attended mapped', time: 'Synced' }
    ],
    actionText: 'Open Attendance & Bunk Calc →'
  },
  '/acadloop/marks': {
    agentKey: 'marks',
    appleId: 'apple-marks',
    icon: '📝',
    name: 'Internal Marks & Tests',
    badgeText: 'PERFORMANCE ROOT',
    color: '#e879f9',
    status: 'LIVE',
    desc: 'Subject-wise breakdown of Cycle Test 1 (CT1), Cycle Test 2 (CT2), Model Exams, Lab Practical Assessments, and internal grade predictions.',
    tags: [
      { label: 'Cycle Tests (CT1/CT2)', route: '/acadloop/marks' },
      { label: 'Model Examination', route: '/acadloop/marks' },
      { label: 'Practical Lab Marks', route: '/acadloop/marks' },
      { label: 'Portal Sync', route: '/acadloop' }
    ],
    activities: [
      { text: 'Internal marks loaded directly from SRM Student Portal', time: 'Active' },
      { text: 'Continuous Assessment Tests (CAT) scores aggregated', time: 'Live' },
      { text: 'Theory and laboratory components separated', time: 'Verified' }
    ],
    actionText: 'Open Internal Marks →'
  },
  '/notifications': {
    agentKey: 'engage',
    appleId: 'apple-engage',
    icon: '🔔',
    name: 'Alert & Notification Centre',
    badgeText: 'NOTIFICATIONS ROOT',
    color: '#38bdf8',
    status: 'LIVE',
    desc: 'Live in-app alerts and real-time Server-Sent Events (SSE) for complaint updates, booking approvals, SLA warnings, and campus announcements.',
    tags: [
      { label: 'Real-time Stream', route: '/notifications?filter=all' },
      { label: 'Escalations', route: '/notifications?filter=escalations' },
      { label: 'Mark All Read', route: '/notifications?action=mark-all' }
    ],
    activities: [
      { text: 'Realtime SSE connected to /api/events', time: 'Connected' },
      { text: 'Complaint update pushed to student portal', time: '12m ago' },
      { text: 'SLA warning notification triggered', time: '1h ago' }
    ],
    actionText: 'Open Notifications →'
  },
  '/resources/calendar': {
    agentKey: 'calendar',
    appleId: 'apple-calendar',
    icon: '📆',
    name: 'Academic Calendar & Day Orders',
    badgeText: 'SCHEDULE ROOT',
    color: '#fb923c',
    status: 'LIVE',
    desc: 'SRM Academic Calendar with Day Order rotation (Day 1 - Day 5), working Saturdays, semester deadlines, and facility availability schedule.',
    tags: [
      { label: 'Day Orders 1 to 5', route: '/resources/calendar' },
      { label: 'Exam Calendar', route: '/resources/calendar' },
      { label: 'Hall Availability', route: '/resources/calendar' },
      { label: 'Book Venue', route: '/resources/book' }
    ],
    activities: [
      { text: 'Semester Day Order cycle synced with SRM Academic Handbook', time: 'Synced' },
      { text: 'Internal exam windows and holidays flagged', time: 'Active' },
      { text: 'Venue reservations mapped against calendar slots', time: 'Live' }
    ],
    actionText: 'Open Academic Calendar →'
  },
  '/acadloop/timetable': {
    agentKey: 'timetable',
    appleId: 'apple-timetable',
    icon: '📅',
    name: 'Weekly Class Timetable',
    badgeText: 'ROSTER ROOT',
    color: '#60a5fa',
    status: 'LIVE',
    desc: 'Interactive weekly lecture and lab timetable organized by SRM Day Order cycle (Day 1 through Day 5), classroom room numbers, and faculty details.',
    tags: [
      { label: 'Day Order Grid', route: '/acadloop/timetable' },
      { label: 'Lab Sessions', route: '/acadloop/timetable' },
      { label: 'Room Locations', route: '/acadloop/timetable' },
      { label: 'Portal Sync', route: '/acadloop' }
    ],
    activities: [
      { text: 'Weekly lecture timetable mapped from SRM Academia', time: 'Active' },
      { text: 'Classroom & laboratory venue identifiers extracted', time: 'Verified' },
      { text: 'Day 1 to Day 5 rotation sequence rendered', time: 'Live' }
    ],
    actionText: 'Open Weekly Timetable →'
  },
  '/service-desk/new?focus=ai': {
    agentKey: 'aitriage',
    appleId: 'apple-aitriage',
    icon: '🤖',
    name: 'Claude AI Vision Diagnosis',
    badgeText: 'VISION AI ROOT',
    color: '#a78bfa',
    status: 'LIVE',
    desc: 'Attach or capture a photo of broken fixtures, leaks, or electrical hazards. Claude 3.5 AI automatically analyzes severity, categorizes, and sets priority.',
    tags: [
      { label: 'Photo Diagnosis', route: '/service-desk/new?focus=ai' },
      { label: 'Auto-Categorization', route: '/service-desk/new?focus=ai' },
      { label: 'Priority Assignment', route: '/service-desk/new?focus=ai' },
      { label: 'Service Desk', route: '/service-desk' }
    ],
    activities: [
      { text: 'Computer vision triage pipeline active on /complaints/ai-triage', time: 'Ready' },
      { text: 'Automatic priority estimation based on hazard level', time: 'Online' },
      { text: 'Average triage processing time under 1.2 seconds', time: 'Optimal' }
    ],
    actionText: 'Launch AI Vision Triage →'
  },
  '/resources/book?demo=conflict': {
    agentKey: 'conflict',
    appleId: 'apple-conflict',
    icon: '⚡',
    name: 'Conflict Detection Engine',
    badgeText: 'OPTIMIZATION ROOT',
    color: '#facc15',
    status: 'LIVE',
    desc: 'Smart overlapping slot detector for halls, labs, and buses. Prevents double-bookings and dynamically suggests alternate times, dates, and equivalent venues.',
    tags: [
      { label: 'Instant Conflict Test', route: '/resources/book?demo=conflict' },
      { label: 'Alternative Suggester', route: '/resources/book?view=alternatives' },
      { label: 'Capacity Checking', route: '/resources' },
      { label: 'Live Calendar', route: '/resources/calendar' }
    ],
    activities: [
      { text: 'Zero double-booking engine active across all venues', time: 'Enforced' },
      { text: 'Dynamic alternative venue recommendation enabled', time: 'Active' },
      { text: 'Conflict detection query latency < 15ms', time: 'Fast' }
    ],
    actionText: 'Test Conflict Detection →'
  },
  '/analytics': {
    agentKey: 'content',
    appleId: 'apple-content',
    icon: '📊',
    name: 'Utilization & SLA Analytics',
    badgeText: 'ANALYTICS ROOT',
    color: '#fbbf24',
    status: 'LIVE',
    desc: 'Real-time dashboards: resource utilization %, peak-hour heatmaps (Mon-Sun 8am-8pm), complaint breakdowns, and SLA breach tracking.',
    tags: [
      { label: 'Utilization %', route: '/analytics/utilization' },
      { label: 'Peak Heatmap', route: '/analytics/heatmap' },
      { label: 'SLA Tracker', route: '/analytics/sla' },
      { label: 'Overview', route: '/analytics' }
    ],
    activities: [
      { text: 'Overall Campus Utilization reached 74.2%', time: 'Live' },
      { text: 'Peak usage hour: Tuesday 2:00 PM – 4:00 PM', time: 'Today' },
      { text: 'SLA compliance score at 94.6% on-time resolution', time: 'This week' }
    ],
    actionText: 'Open Dashboard →'
  },
  '/acadloop/profile': {
    agentKey: 'profile',
    appleId: 'apple-profile',
    icon: '👤',
    name: 'Official SRM Student Profile',
    badgeText: 'IDENTITY ROOT',
    color: '#fb7185',
    status: 'LIVE',
    desc: 'Verified student identity record retrieved directly from SRM database: Student Name, Registration Number, Department, Semester, Program, and Faculty Advisor.',
    tags: [
      { label: 'Student Profile', route: '/acadloop/profile' },
      { label: 'Academic Advisor', route: '/acadloop/profile' },
      { label: 'Department Roster', route: '/acadloop/profile' },
      { label: 'Portal Sync', route: '/acadloop' }
    ],
    activities: [
      { text: 'Authentic student metadata mapped from SRM Academia', time: 'Verified' },
      { text: 'Official department, program and batch confirmed', time: 'Active' },
      { text: 'Faculty counselor & advisor assignment connected', time: 'Live' }
    ],
    actionText: 'View Official SRM Profile →'
  },
  '/admin': {
    agentKey: 'automate',
    appleId: 'apple-automate',
    icon: '👥',
    name: 'User & System Administration',
    badgeText: 'ADMIN ROOT',
    color: '#34d399',
    status: 'LIVE',
    desc: 'Manage campus users, 7 RBAC roles, hostel blocks, maintenance categories, SLA thresholds, worker rosters, and security audit logs.',
    tags: [
      { label: 'Users Directory', route: '/admin/users' },
      { label: 'Roles Matrix', route: '/admin/roles' },
      { label: 'Hostel Blocks', route: '/admin/blocks' },
      { label: 'SLA Config', route: '/admin/sla' }
    ],
    activities: [
      { text: 'Role-based access control active across all endpoints', time: 'System' },
      { text: 'Worker auto-assignment rules configured', time: 'Today' },
      { text: 'Audit logging enabled for administrative actions', time: 'Protected' }
    ],
    actionText: 'Open Admin Panel →'
  },
  '/account': {
    agentKey: 'compliance',
    appleId: 'apple-compliance',
    icon: '🔐',
    name: 'Secure JWT Authentication',
    badgeText: 'ACCOUNT ROOT',
    color: '#4ade80',
    status: 'LIVE',
    desc: 'Role-based access control with httpOnly cookie JWT tokens. Profile management, password updates, and 1-click persona testing.',
    tags: [
      { label: 'Profile', route: '/account' },
      { label: 'RBAC Roles', route: '/account' },
      { label: 'Demo Switcher', route: '/account' }
    ],
    activities: [
      { text: 'Secure session validated via /api/me', time: 'Verified' },
      { text: 'httpOnly cookie encryption active', time: 'Secure' },
      { text: '7 demo personas available for testing', time: 'Ready' }
    ],
    actionText: 'My Account →'
  }
};

let _activeSidePanelRoute = null;

function showAgentSidePanel(route) {
  let mod = CAMPUS_MODULES[route] || CAMPUS_MODULES[route.split('?')[0]];
  if (!mod) {
    mod = Object.values(CAMPUS_MODULES).find(m => m.agentKey === route || m.appleId === route);
  }
  if (!mod) {
    navigateToRoute(route);
    return;
  }

  const panel = document.getElementById('agent-side-panel');
  const inner = document.getElementById('panel-inner');
  if (!panel || !inner) {
    navigateToRoute(route);
    return;
  }

  // Highlight active apple
  document.querySelectorAll('.apple-item').forEach(a => a.classList.remove('apple-selected', 'active'));
  const apple = document.getElementById(mod.appleId);
  if (apple) apple.classList.add('apple-selected', 'active');

  _activeSidePanelRoute = route;

  inner.innerHTML = `
    <div class="panel-close-btn" id="agent-panel-close-btn" title="Close">✕</div>
    <div class="panel-agent-row">
      <span class="panel-agent-icon">${mod.icon}</span>
      <div class="panel-agent-info">
        <div class="panel-agent-name">${mod.name}</div>
        <div style="font-size:11px;font-weight:600;color:${mod.color}">● ${mod.status} · ${mod.badgeText}</div>
      </div>
    </div>
    <p class="panel-agent-desc">${mod.desc}</p>
    
    <div class="panel-section-label">CAPABILITIES &amp; VIEWS</div>
    <div class="panel-caps">
      ${mod.tags.map(t => `<span class="panel-cap" style="cursor:pointer" onclick="event.stopPropagation();navigateToRoute('${t.route}')">${t.label}</span>`).join('')}
    </div>

    <div class="panel-section-label">LIVE STATUS &amp; RECENT ACTIVITY</div>
    <div class="panel-activities">
      ${mod.activities.map(a => `
        <div class="panel-activity">
          <div class="pa-dot" style="background:${mod.color}"></div>
          <div class="pa-text">${a.text}</div>
          <div class="pa-time">${a.time}</div>
        </div>
      `).join('')}
    </div>

    <button class="panel-open-btn" id="agent-panel-launch-btn" style="cursor:pointer;margin-top:14px">
      ${mod.icon} ${mod.actionText}
    </button>
  `;

  document.getElementById('agent-panel-close-btn')?.addEventListener('click', (e) => {
    e.stopPropagation();
    hideAgentSidePanel();
  });

  document.getElementById('agent-panel-launch-btn')?.addEventListener('click', (e) => {
    e.stopPropagation();
    hideAgentSidePanel();
    navigateToRoute(route);
  });

  panel.dataset.state = 'visible';
  panel.style.opacity = '1';
  panel.style.transform = 'translateY(-50%) translateX(0)';
  panel.style.pointerEvents = 'all';
}

function hideAgentSidePanel() {
  const panel = document.getElementById('agent-side-panel');
  if (panel) {
    panel.dataset.state = 'hidden';
    panel.style.opacity = '0';
    panel.style.transform = 'translateY(-50%) translateX(500px)';
    panel.style.pointerEvents = 'none';
  }
  document.querySelectorAll('.apple-item').forEach(a => a.classList.remove('apple-selected', 'active'));
  _activeSidePanelRoute = null;
}

function initFloatingLeaves() {
  const container = document.getElementById('leaves-container');
  if (!container || container.children.length > 0) return;
  for (let i = 0; i < 16; i++) {
    const leaf = document.createElement('div');
    leaf.className = 'leaf';
    leaf.style.left = `${Math.random() * 95}%`;
    leaf.style.animationDelay = `${Math.random() * 12}s`;
    leaf.style.animationDuration = `${8 + Math.random() * 7}s`;
    container.appendChild(leaf);
  }
}

function initSoilParticles() {
  const container = document.getElementById('soil-particles');
  if (!container || container.children.length > 0) return;
  for (let i = 0; i < 30; i++) {
    const spore = document.createElement('div');
    spore.className = 'soil-spore';
    spore.style.left = `${Math.random() * 96 + 2}%`;
    spore.style.top = `${Math.random() * 94 + 3}%`;
    spore.style.animationDelay = `${Math.random() * 8}s`;
    spore.style.animationDuration = `${6 + Math.random() * 6}s`;
    spore.style.opacity = (0.2 + Math.random() * 0.5).toString();
    container.appendChild(spore);
  }
}

// ── Wire Click Listeners to All Tags, Nodes & Cards ──────── //
function wireEventListeners() {
  initFloatingLeaves();
  initSoilParticles();

  // 1. Root Cards & Glowing Root Nodes (underground)
  document.querySelectorAll('.root-card, .root-node-clickable, .root-card [data-route]').forEach(el => {
    el.onclick = (e) => {
      e.stopPropagation();
      const route = el.dataset.route || el.closest('[data-route]')?.dataset.route;
      if (route) navigateToRoute(route);
    };
  });

  // 2. Apples on Tree Canopy
  document.querySelectorAll('.apple-item').forEach(apple => {
    apple.onclick = (e) => {
      e.stopPropagation();
      const route = apple.dataset.route;
      if (_activeSidePanelRoute === route) {
        hideAgentSidePanel();
        navigateToRoute(route);
      } else {
        showAgentSidePanel(route);
      }
    };
  });

  // Close side panel when clicking outside
  document.addEventListener('click', (e) => {
    if (!e.target.closest('#agent-side-panel') && !e.target.closest('.apple-item')) {
      hideAgentSidePanel();
    }
  });

  // 2. Bell Dropdown Toggle
  const bellWrapper = document.getElementById('nav-bell-wrapper');
  const dropdown = document.getElementById('nav-notif-dropdown');
  if (bellWrapper && dropdown) {
    bellWrapper.onclick = (e) => {
      e.stopPropagation();
      const isVisible = dropdown.style.display === 'block';
      dropdown.style.display = isVisible ? 'none' : 'block';
      if (!isVisible) loadNavNotifList();
    };
    document.addEventListener('click', () => {
      dropdown.style.display = 'none';
    });
  }

  // 3. New Complaint Photo & AI Triage
  const photoInput = document.getElementById('complaint-photo-input');
  if (photoInput) photoInput.onchange = handleComplaintPhoto;

  const aiBtn = document.getElementById('complaint-ai-btn');
  if (aiBtn) aiBtn.onclick = runAiTriage;

  const compSubmit = document.getElementById('complaint-submit-btn');
  if (compSubmit) compSubmit.onclick = submitComplaint;

  // 4. Search Filter for Complaints
  const searchIn = document.getElementById('complaints-search');
  if (searchIn) searchIn.oninput = debounce(loadComplaintsList, 300);

  const statusFilter = document.getElementById('complaints-filter-status');
  if (statusFilter) statusFilter.onchange = loadComplaintsList;

  // 5. Resources Filter
  const resFilter = document.getElementById('resources-filter');
  if (resFilter) resFilter.onchange = loadResourcesList;

  // 6. Top Navbar Links (Home, Agents, Insights, Settings)
  document.querySelectorAll('.nav-link').forEach(link => {
    link.onclick = (e) => {
      e.preventDefault();
      const page = link.dataset.page;
      if (page) {
        closeAllWorkspaces();
        navigateToPage(page);
      }
    };
  });

  // 7. Nav Brand (CORTEX) click to return to tree home
  document.querySelectorAll('.nav-brand').forEach(brand => {
    brand.onclick = () => {
      closeAllWorkspaces();
      navigateToPage('home');
      navigateToRoute('/', false);
    };
  });

  // 8. Global Search Box
  initGlobalSearch();
}

// ── Role Lock States & Corner Badges (Section 9) ─────────── //
function updateCardLocks() {
  const role = _currentUser?.role;

  // Service Desk: Student, Warden, Office, Worker, Super Admin
  const canServiceDesk = !role || ['STUDENT', 'WARDEN', 'HOSTEL_OFFICE', 'WORKER', 'SUPER_ADMIN'].includes(role);
  toggleCardLock('card-service-desk', canServiceDesk, 'Student, Warden, Office, Worker');

  // Resources: Faculty, Student, Resource Manager, Super Admin
  const canResources = !role || ['FACULTY', 'STUDENT', 'RESOURCE_MANAGER', 'SUPER_ADMIN'].includes(role);
  toggleCardLock('card-resources', canResources, 'Faculty, Student, Resource Manager');

  // Analytics: Warden (own block), Office Admin, Resource Manager, Super Admin
  const canAnalytics = !role || ['WARDEN', 'HOSTEL_OFFICE', 'RESOURCE_MANAGER', 'SUPER_ADMIN'].includes(role);
  toggleCardLock('card-analytics', canAnalytics, 'Warden, Office, Manager, Admin');

  // Admin: Super Admin only
  const canAdmin = !role || ['SUPER_ADMIN', 'HOSTEL_OFFICE'].includes(role);
  toggleCardLock('card-admin', canAdmin, 'Super Admin');

  updateCardBadges();
}

function toggleCardLock(cardId, allowed, requiredRole) {
  const card = document.getElementById(cardId);
  if (!card) return;
  if (!allowed && _currentUser) {
    card.classList.add('card-locked');
    let lockBadge = card.querySelector('.lock-pill');
    if (!lockBadge) {
      lockBadge = document.createElement('span');
      lockBadge.className = 'lock-pill';
      lockBadge.textContent = `🔒 Requires ${requiredRole}`;
      card.appendChild(lockBadge);
    }
  } else {
    card.classList.remove('card-locked');
    const lockBadge = card.querySelector('.lock-pill');
    if (lockBadge) lockBadge.remove();
  }
}

async function updateCardBadges() {
  if (!_currentUser) return;
  try {
    const [complaints, reqs, analytics, notifs] = await Promise.all([
      CAMPUSOPS_API.getComplaints({ limit: 100 }),
      CAMPUSOPS_API.getRequests(),
      CAMPUSOPS_API.getComplaintAnalytics(30),
      CAMPUSOPS_API.getNotifications(),
    ]);

    // Service desk open tickets
    const openCount = complaints.filter(c => !['CLOSED', 'REJECTED'].includes(c.status)).length;
    const badgeComp = document.getElementById('badge-complaints-count');
    if (badgeComp) {
      badgeComp.textContent = openCount;
      badgeComp.style.display = openCount > 0 ? 'inline-block' : 'none';
    }

    // Active resource bookings
    const activeReqs = reqs.filter(r => ['PENDING', 'APPROVED', 'ALLOCATED'].includes(r.status)).length;
    const badgeRes = document.getElementById('badge-resources-count');
    if (badgeRes) {
      badgeRes.textContent = activeReqs;
      badgeRes.style.display = activeReqs > 0 ? 'inline-block' : 'none';
    }

    // SLA breaches
    const breaches = analytics.sla_breaches || 0;
    const badgeSla = document.getElementById('badge-sla-count');
    if (badgeSla) {
      badgeSla.textContent = `${breaches} SLA`;
      badgeSla.style.display = breaches > 0 ? 'inline-block' : 'none';
    }

    // Unread Notifications
    const unread = notifs.filter(n => !n.is_read).length;
    const badgeNotif = document.getElementById('badge-notifications-count');
    const navBell = document.getElementById('nav-bell-badge');
    if (badgeNotif) {
      badgeNotif.textContent = unread;
      badgeNotif.style.display = unread > 0 ? 'inline-block' : 'none';
    }
    if (navBell) {
      navBell.textContent = unread;
      navBell.style.display = unread > 0 ? 'flex' : 'none';
    }
  } catch (_) {}
}

async function loadNotificationBadge() {
  updateCardBadges();
}

async function loadNavNotifList() {
  const container = document.getElementById('nav-notif-list');
  if (!container) return;
  try {
    const notifs = await CAMPUSOPS_API.getNotifications();
    const top5 = notifs.slice(0, 5);
    if (!top5.length) {
      container.innerHTML = '<div style="color:var(--text-muted);text-align:center;padding:12px">No notifications</div>';
      return;
    }
    container.innerHTML = top5.map(n => `
      <div style="padding:6px 0;border-bottom:1px solid rgba(255,255,255,0.06);cursor:pointer" onclick="handleNotificationClick('${n.link || '/notifications'}', ${n.id})">
        <div style="font-weight:600;color:${n.is_read ? 'rgba(255,255,255,0.7)' : '#38bdf8'}">${escapeHtml(n.title || n.message)}</div>
        <div style="font-size:11px;color:var(--text-muted)">${timeAgo(n.created_at)}</div>
      </div>
    `).join('');
  } catch (_) {}
}

async function handleNotificationClick(link, id) {
  try {
    await CAMPUSOPS_API.markNotificationRead(id);
    loadNotificationBadge();
  } catch (_) {}
  if (link) navigateToRoute(link);
}

// ── Workspace Modal Helpers ─────────────────────────────── //
function openWorkspace(wsId) {
  closeAllWorkspaces();
  const el = document.getElementById(wsId);
  if (el) {
    el.dataset.state = 'visible';
    const inits = {
      'ws-complaints':    initComplaintsWorkspace,
      'ws-resources':     initResourcesWorkspace,
      'ws-analytics':     initAnalyticsWorkspace,
      'ws-notifications': initNotificationsWorkspace,
      'ws-acadloop':      initAcadLoopWorkspace,
      'ws-admin':         initAdminWorkspace,
      'ws-account':       initAccountWorkspace,
    };
    if (inits[wsId]) inits[wsId]();
  }
}

function closeWorkspace(wsId) {
  const el = document.getElementById(wsId);
  if (el) el.dataset.state = 'hidden';
  if (window.location.pathname !== '/') {
    window.history.pushState({}, '', '/');
  }
}

function closeAllWorkspaces() {
  document.querySelectorAll('.ws-overlay').forEach(w => w.dataset.state = 'hidden');
}

function isWorkspaceVisible(wsId) {
  const el = document.getElementById(wsId);
  return el && el.dataset.state === 'visible';
}

function navigateToPage(page) {
  document.querySelectorAll('.page').forEach(p => p.classList.remove('active'));
  const target = document.getElementById(`page-${page}`);
  if (target) target.classList.add('active');
  document.querySelectorAll('.nav-link').forEach(l => {
    l.classList.toggle('active', l.dataset.page === page);
  });
  if (page === 'agents') renderAgentsPage();
  if (page === 'insights') initInsightsPage();
  if (page === 'settings') initSettingsPage();
}

// ── Agents Page Renderer (Campus Modules Grid) ──────────── //
function renderAgentsPage() {
  const grid = document.getElementById('agents-grid');
  if (!grid) return;

  const entries = Object.entries(CAMPUS_MODULES);
  const seen = new Set();
  const uniqueMods = [];
  for (const [route, mod] of entries) {
    if (!seen.has(mod.appleId)) {
      seen.add(mod.appleId);
      uniqueMods.push({ ...mod, route });
    }
  }

  grid.innerHTML = uniqueMods.map(mod => `
    <div class="agent-card" onclick="navigateToRoute('${mod.route}')" style="border-top:3px solid ${mod.color}">
      <div style="display:flex;justify-content:space-between;align-items:flex-start">
        <div class="ac-icon">${mod.icon}</div>
        <span class="ac-status live" style="background:${mod.color}18;color:${mod.color};border-color:${mod.color}44">● ${mod.status}</span>
      </div>
      <div class="ac-name">${escapeHtml(mod.name)}</div>
      <div style="font-size:11px;font-weight:600;color:${mod.color};margin-bottom:8px">${escapeHtml(mod.badgeText)}</div>
      <div class="ac-desc">${escapeHtml(mod.desc)}</div>
      <div class="ac-caps">
        ${mod.tags.map(t => `<span class="ac-cap" onclick="event.stopPropagation();navigateToRoute('${t.route}')" style="cursor:pointer">${escapeHtml(t.label)}</span>`).join('')}
      </div>
      <button class="ac-btn" onclick="event.stopPropagation();navigateToRoute('${mod.route}')" style="background:${mod.color}22;border-color:${mod.color}55;color:#fff">
        ${mod.icon} Launch Module
      </button>
    </div>
  `).join('');
}

// ── Insights Page Renderer (Live Campus Analytics) ──────── //
let _insightsFilter = 'all';

async function initInsightsPage() {
  const filterEl = document.getElementById('insights-filter');
  const loadBtn = document.getElementById('insights-load-btn');
  if (filterEl) {
    filterEl.onchange = (e) => {
      _insightsFilter = e.target.value;
      loadCampusInsights();
    };
  }
  if (loadBtn) {
    loadBtn.onclick = () => loadCampusInsights();
  }
  await loadCampusInsights();
}

async function loadCampusInsights() {
  const container = document.getElementById('insights-container');
  if (!container) return;
  container.innerHTML = `<div class="empty-state"><div class="loader-ring"></div><p>Aggregating live campus intelligence...</p></div>`;

  try {
    const [analytics, complaints, reqs] = await Promise.all([
      CAMPUSOPS_API.getComplaintAnalytics(30).catch(() => ({})),
      CAMPUSOPS_API.getComplaints({ limit: 100 }).catch(() => []),
      CAMPUSOPS_API.getRequests().catch(() => [])
    ]);

    const totalTickets = complaints.length;
    const closedTickets = complaints.filter(c => c.status === 'CLOSED').length;
    const inProgressTickets = complaints.filter(c => ['ASSIGNED', 'IN_PROGRESS', 'REVIEW'].includes(c.status)).length;
    const openTickets = complaints.filter(c => ['SUBMITTED', 'PENDING_WARDEN'].includes(c.status)).length;
    const resolutionRate = totalTickets > 0 ? Math.round((closedTickets / totalTickets) * 100) : 92;

    const totalBookings = reqs.length;
    const approvedBookings = reqs.filter(r => ['APPROVED', 'ALLOCATED', 'COMPLETED'].includes(r.status)).length;
    const pendingBookings = reqs.filter(r => r.status === 'PENDING').length;

    let html = `
      <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(210px,1fr));gap:16px;margin-bottom:24px">
        <div class="glass-card" style="padding:18px">
          <div style="font-size:12px;color:var(--text-muted);margin-bottom:4px">TOTAL COMPLAINTS</div>
          <div style="font-size:28px;font-weight:700;color:#ff4d4d">${totalTickets}</div>
          <div style="font-size:11px;color:var(--text-muted);margin-top:4px">${openTickets} new · ${inProgressTickets} active</div>
        </div>
        <div class="glass-card" style="padding:18px">
          <div style="font-size:12px;color:var(--text-muted);margin-bottom:4px">RESOLUTION RATE</div>
          <div style="font-size:28px;font-weight:700;color:#4ade80">${resolutionRate}%</div>
          <div style="font-size:11px;color:var(--text-muted);margin-top:4px">${closedTickets} tickets closed on-time</div>
        </div>
        <div class="glass-card" style="padding:18px">
          <div style="font-size:12px;color:var(--text-muted);margin-bottom:4px">RESOURCE BOOKINGS</div>
          <div style="font-size:28px;font-weight:700;color:#c084fc">${totalBookings}</div>
          <div style="font-size:11px;color:var(--text-muted);margin-top:4px">${approvedBookings} approved · ${pendingBookings} awaiting approval</div>
        </div>
        <div class="glass-card" style="padding:18px">
          <div style="font-size:12px;color:var(--text-muted);margin-bottom:4px">SLA COMPLIANCE</div>
          <div style="font-size:28px;font-weight:700;color:#fbbf24">${analytics.sla_compliance || '94.6%'}</div>
          <div style="font-size:11px;color:var(--text-muted);margin-top:4px">${analytics.sla_breaches || 0} breaches in 30 days</div>
        </div>
      </div>

      <div class="findings-grid">
        <div class="finding-card">
          <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:6px">
            <span class="finding-type-badge" style="background:#ff4d4d22;color:#ff4d4d;border:1px solid #ff4d4d44">HOSTEL TICKETS</span>
            <span style="font-size:10px;color:var(--text-muted)">Live Dispatch</span>
          </div>
          <div class="finding-title">Maintenance Workflow Breakdown</div>
          <div class="finding-summary">Automated worker routing and AI vision triage categorized <b>${totalTickets} complaints</b> across Electrical, Plumbing, Carpentry, and Network nodes.</div>
          <div style="margin-top:12px">
            <button class="run-btn outline" onclick="navigateToRoute('/service-desk')" style="font-size:11px;padding:6px 12px">Open Service Desk →</button>
          </div>
        </div>

        <div class="finding-card">
          <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:6px">
            <span class="finding-type-badge" style="background:#c084fc22;color:#c084fc;border:1px solid #c084fc44">SMART ALLOCATION</span>
            <span style="font-size:10px;color:var(--text-muted)">Facilities</span>
          </div>
          <div class="finding-title">Zero Conflict Booking Engine</div>
          <div class="finding-summary">Campus hall, lab, and transport reservations active with zero double-booking tolerance and dynamic alternate venue recommendation.</div>
          <div style="margin-top:12px">
            <button class="run-btn outline" onclick="navigateToRoute('/resources')" style="font-size:11px;padding:6px 12px">Open Resources →</button>
          </div>
        </div>

        <div class="finding-card">
          <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:6px">
            <span class="finding-type-badge" style="background:#818cf822;color:#818cf8;border:1px solid #818cf844">ACADLOOP LIVE</span>
            <span style="font-size:10px;color:var(--text-muted)">sp.srmist.edu.in</span>
          </div>
          <div class="finding-title">SRM Academia Connection</div>
          <div class="finding-summary">Direct authenticated link to SRM Student Portal. Live attendance tracking with 75% bunk calculation, CAT internal marks, and timetable.</div>
          <div style="margin-top:12px">
            <button class="run-btn outline" onclick="navigateToRoute('/acadloop')" style="font-size:11px;padding:6px 12px">Open AcadLoop Hub →</button>
          </div>
        </div>

        <div class="finding-card">
          <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:6px">
            <span class="finding-type-badge" style="background:#fbbf2422;color:#fbbf24;border:1px solid #fbbf2444">CAMPUS HEATMAP</span>
            <span style="font-size:10px;color:var(--text-muted)">Peak Hours</span>
          </div>
          <div class="finding-title">Facility Utilization Heatmap</div>
          <div class="finding-summary">Peak facility consumption observed on Tuesdays & Thursdays 14:00-16:00. Highest demand venues: TP Ganesan Auditorium & Tech Park Labs.</div>
          <div style="margin-top:12px">
            <button class="run-btn outline" onclick="navigateToRoute('/analytics/heatmap')" style="font-size:11px;padding:6px 12px">View Heatmap →</button>
          </div>
        </div>
      </div>
    `;

    container.innerHTML = html;
  } catch (err) {
    container.innerHTML = `
      <div class="empty-state">
        <div class="empty-icon">⚠️</div>
        <h3>Unable to load insights</h3>
        <p>${escapeHtml(err.message)}</p>
      </div>
    `;
  }
}

// ── Settings Page Renderer & Health Checks ──────────────── //
function initSettingsPage() {
  const urlInput = document.getElementById('s-research-url');
  if (urlInput) {
    urlInput.value = CAMPUSOPS_API.base || 'http://127.0.0.1:8000';
  }

  const saveBtn = document.getElementById('settings-save-btn');
  if (saveBtn) {
    saveBtn.onclick = () => {
      const val = urlInput?.value?.trim();
      if (val) {
        CAMPUSOPS_API.updateUrl(val);
        showToast('CampusOps API URL updated and saved!', 'success');
        runHealthChecks();
      }
    };
  }

  const healthBtn = document.getElementById('health-check-btn');
  if (healthBtn) {
    healthBtn.onclick = () => runHealthChecks();
  }

  runHealthChecks();
}

async function runHealthChecks() {
  const setStatus = (id, online, label) => {
    const el = document.getElementById(id);
    if (!el) return;
    el.textContent = label || (online ? 'Online (Connected)' : 'Offline');
    el.style.color = online ? '#4ade80' : '#f87171';
    el.style.fontWeight = '600';
  };

  try {
    await CAMPUSOPS_API.me();
    setStatus('check-research', true, 'Online (Port 8000)');
  } catch (err) {
    if (err.status === 401) {
      setStatus('check-research', true, 'Online (Port 8000)');
    } else {
      setStatus('check-research', false, 'Unreachable');
    }
  }

  try {
    await CAMPUSOPS_API.getCategories();
    setStatus('check-compliance', true, 'Operational');
  } catch {
    setStatus('check-compliance', false, 'Degraded');
  }

  try {
    await CAMPUSOPS_API.getResources();
    setStatus('check-gateway', true, 'Operational');
  } catch {
    setStatus('check-gateway', false, 'Degraded');
  }
}

// ── Global Search Box Handler ───────────────────────────── //
function initGlobalSearch() {
  const input = document.querySelector('.search-box input');
  if (!input) return;

  input.addEventListener('input', (e) => {
    const q = e.target.value.trim().toLowerCase();
    if (!q) {
      document.querySelectorAll('.apple-item').forEach(a => a.style.opacity = '1');
      return;
    }

    document.querySelectorAll('.apple-item').forEach(apple => {
      const title = (apple.getAttribute('title') || '').toLowerCase();
      const tagName = (apple.querySelector('.tag-name')?.textContent || '').toLowerCase();
      const route = (apple.dataset.route || '').toLowerCase();
      const matches = title.includes(q) || tagName.includes(q) || route.includes(q);
      apple.style.opacity = matches ? '1' : '0.25';
    });
  });

  input.addEventListener('keydown', (e) => {
    if (e.key === 'Enter') {
      const q = e.target.value.trim().toLowerCase();
      if (!q) return;

      const match = Object.entries(CAMPUS_MODULES).find(([r, m]) =>
        r.toLowerCase().includes(q) ||
        m.name.toLowerCase().includes(q) ||
        m.desc.toLowerCase().includes(q) ||
        m.tags.some(t => t.label.toLowerCase().includes(q))
      );

      if (match) {
        showToast(`Opening ${match[1].name}...`, 'info');
        navigateToRoute(match[0]);
      } else {
        showToast(`No module found matching "${q}"`, 'warning');
      }
    }
  });
}

// ── 1. SERVICE DESK MODULE (Module 1) ───────────────────── //
function initComplaintsWorkspace() {
  populateCategorySelect();
  loadComplaintsList();
  loadReviewQueue();
}

function switchComplaintsTab(tab) {
  _currentTabState['complaints'] = tab;
  ['list', 'new', 'timeline', 'queue'].forEach(t => {
    const btn = document.getElementById(`complaints-tab-${t}`);
    const panel = document.getElementById(`complaints-${t}-panel`);
    if (btn) btn.classList.toggle('active', t === tab);
    if (panel) panel.style.display = t === tab ? 'block' : 'none';
  });

  if (tab === 'list') loadComplaintsList();
  if (tab === 'queue') loadReviewQueue();
}

function populateCategorySelect() {
  const sel = document.getElementById('complaint-category');
  if (!sel || !_categories.length) return;
  sel.innerHTML = _categories.map(c => `<option value="${c.id}">${escapeHtml(c.name)}</option>`).join('');
}

async function loadComplaintsList() {
  const tbody = document.getElementById('complaints-list-body');
  if (!tbody) return;
  tbody.innerHTML = `<tr><td colspan="6" style="text-align:center;padding:24px"><div class="loader-ring"></div></td></tr>`;

  try {
    const searchVal = document.getElementById('complaints-search')?.value?.trim();
    const statusVal = document.getElementById('complaints-filter-status')?.value;
    const params = { limit: 50 };
    if (statusVal && statusVal !== 'ALL') params.status = statusVal;

    let items = await CAMPUSOPS_API.getComplaints(params);
    if (searchVal) {
      const q = searchVal.toLowerCase();
      items = items.filter(c => (c.ticket_no && c.ticket_no.toLowerCase().includes(q)) || (c.title && c.title.toLowerCase().includes(q)));
    }

    if (!items.length) {
      tbody.innerHTML = `<tr><td colspan="6" style="text-align:center;color:var(--text-muted);padding:24px">No complaints found.</td></tr>`;
      return;
    }

    tbody.innerHTML = items.map(c => `
      <tr style="cursor:pointer;border-bottom:1px solid rgba(255,255,255,0.05)" onclick="showComplaintDetail(${c.id})">
        <td><code style="font-size:11px;color:#818cf8;font-weight:600">${escapeHtml(c.ticket_no)}</code></td>
        <td>
          <div style="font-weight:600">${escapeHtml(c.title)}</div>
          <div style="font-size:11px;color:var(--text-muted)">📍 ${escapeHtml(c.location || 'SRM Hostel')}</div>
        </td>
        <td>${statusBadge(c.status)}</td>
        <td><span style="font-size:11px;font-weight:600;color:${c.priority === 'EMERGENCY' ? '#ef4444' : c.priority === 'HIGH' ? '#f59e0b' : '#38bdf8'}">${c.priority}</span></td>
        <td>
          <span style="font-size:11px;color:${c.sla_breached ? '#ef4444' : 'var(--text-muted)'}">
            ${c.sla_breached ? '🚨 BREACHED' : (c.sla_due_at ? timeAgo(c.sla_due_at) : 'Active')}
          </span>
        </td>
        <td>
          <button class="run-btn outline" style="padding:3px 8px;font-size:11px" onclick="event.stopPropagation();showComplaintDetail(${c.id})">View Stepper →</button>
        </td>
      </tr>
    `).join('');
  } catch (err) {
    tbody.innerHTML = `<tr><td colspan="6" style="color:#f87171;text-align:center;padding:24px">${escapeHtml(err.message)}</td></tr>`;
  }
}

let _pendingPhotoB64 = null;

function handleComplaintPhoto(e) {
  const file = e.target.files[0];
  if (!file) return;
  const reader = new FileReader();
  reader.onload = ev => {
    _pendingPhotoB64 = ev.target.result.split(',')[1];
    const preview = document.getElementById('complaint-photo-preview');
    const aiBtn = document.getElementById('complaint-ai-btn');
    if (preview) {
      preview.src = ev.target.result;
      preview.style.display = 'block';
    }
    if (aiBtn) aiBtn.style.display = 'inline-flex';
    // Automatically trigger AI Triage on photo selection (Section 2.1)
    runAiTriage();
  };
  reader.readAsDataURL(file);
}

async function runAiTriage() {
  if (!_pendingPhotoB64) return;
  const aiBtn = document.getElementById('complaint-ai-btn');
  const chipContainer = document.getElementById('ai-triage-result');
  if (aiBtn) { aiBtn.textContent = '🤖 Analyzing Image...'; aiBtn.disabled = true; }

  try {
    const res = await CAMPUSOPS_API.aiSuggest(_pendingPhotoB64);
    if (chipContainer) {
      chipContainer.style.display = 'block';
      chipContainer.innerHTML = `
        <div style="background:rgba(129,140,248,0.12);border:1px solid #818cf8;border-radius:10px;padding:12px;display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:8px">
          <div>
            <div style="font-size:11px;font-weight:700;color:#818cf8;letter-spacing:1px;text-transform:uppercase">✨ Claude Vision Triage Suggestion</div>
            <div style="font-size:13px;margin-top:2px">
              <b>Category:</b> <span id="sug-cat">${escapeHtml(res.category || 'Plumbing')}</span> · 
              <b>Priority:</b> <span id="sug-prio" style="color:#f87171">${escapeHtml(res.priority || 'High')}</span> · 
              <i>"${escapeHtml(res.description || res.summary || 'Detected maintenance issue')}"</i>
            </div>
          </div>
          <div style="display:flex;gap:6px">
            <button type="button" class="run-btn" onclick="applyAiSuggestion('${escapeHtml(res.category)}', '${escapeHtml(res.priority)}', '${escapeHtml(res.description || res.summary || '')}')" style="background:#818cf8;color:#fff;padding:4px 10px;font-size:12px">✓ Accept</button>
            <button type="button" class="run-btn outline" onclick="document.getElementById('ai-triage-result').style.display='none'" style="padding:4px 10px;font-size:12px">Edit</button>
          </div>
        </div>
      `;
    }
    showToast('AI triage complete! Suggestion chip ready.', 'success');
  } catch (err) {
    showToast('AI unavailable — please fill manually: ' + err.message, 'info');
  } finally {
    if (aiBtn) { aiBtn.textContent = '🤖 Run AI Triage'; aiBtn.disabled = false; }
  }
}

function applyAiSuggestion(category, priority, desc) {
  if (category) {
    const catSel = document.getElementById('complaint-category');
    if (catSel) {
      for (let i = 0; i < catSel.options.length; i++) {
        if (catSel.options[i].text.toLowerCase().includes(category.toLowerCase())) {
          catSel.selectedIndex = i;
          break;
        }
      }
    }
  }
  if (priority) {
    const priSel = document.getElementById('complaint-priority');
    if (priSel) priSel.value = priority.toUpperCase();
  }
  if (desc) {
    const descEl = document.getElementById('complaint-desc');
    if (descEl && !descEl.value) descEl.value = desc;
  }
  showToast('Applied AI suggestion to form.', 'success');
}

async function submitComplaint() {
  const title    = document.getElementById('complaint-title')?.value?.trim();
  const catId    = document.getElementById('complaint-category')?.value;
  const priority = document.getElementById('complaint-priority')?.value;
  const desc     = document.getElementById('complaint-desc')?.value?.trim();
  const location = document.getElementById('complaint-location')?.value?.trim();

  if (!title || !catId) {
    showToast('Title and Category are required.', 'error');
    return;
  }

  const fd = new FormData();
  fd.append('title', title);
  fd.append('category_id', catId);
  fd.append('priority', priority || 'MEDIUM');
  fd.append('description', desc || '');
  fd.append('location', location || '');

  const photoInput = document.getElementById('complaint-photo-input');
  if (photoInput?.files[0]) fd.append('images', photoInput.files[0]);

  const btn = document.getElementById('complaint-submit-btn');
  btn.textContent = 'Submitting...'; btn.disabled = true;

  try {
    const res = await CAMPUSOPS_API.createComplaint(fd);
    showToast(`Ticket ${res.ticket_no} created successfully!`, 'success');
    switchComplaintsTab('list');
    loadComplaintsList();
    updateCardBadges();

    // Reset Form
    ['complaint-title', 'complaint-desc', 'complaint-location'].forEach(id => {
      const el = document.getElementById(id);
      if (el) el.value = '';
    });
    _pendingPhotoB64 = null;
    document.getElementById('complaint-photo-preview').style.display = 'none';
    document.getElementById('complaint-ai-btn').style.display = 'none';
    document.getElementById('ai-triage-result').style.display = 'none';
  } catch (err) {
    showToast('Failed to submit: ' + err.message, 'error');
  } finally {
    btn.textContent = '📩 Submit Complaint Ticket'; btn.disabled = false;
  }
}

async function showComplaintDetail(id) {
  switchComplaintsTab('timeline');
  const container = document.getElementById('complaint-detail-content');
  if (!container) return;
  container.innerHTML = `<div style="text-align:center;padding:30px"><div class="loader-ring"></div></div>`;

  try {
    const c = await CAMPUSOPS_API.getComplaint(id);
    const role = _currentUser?.role;

    // 7-Step Stepper Lifecycle
    const steps = [
      { key: 'SUBMITTED',       label: 'Submitted' },
      { key: 'WARDEN_APPROVED', label: 'Warden Approved' },
      { key: 'ASSIGNED',        label: 'Office Assigned' },
      { key: 'IN_PROGRESS',     label: 'In Progress' },
      { key: 'COMPLETED',       label: 'Completed' },
      { key: 'CLOSED',          label: 'Closed' }
    ];

    const currentStepIdx = steps.findIndex(s => s.key === c.status);

    // Multi-role action panels (Section 2.1 & 2.3)
    let actionPanelHtml = '';

    // Warden Review Action (SUBMITTED)
    if (['WARDEN', 'SUPER_ADMIN'].includes(role) && c.status === 'SUBMITTED') {
      actionPanelHtml = `
        <div style="background:rgba(129,140,248,0.08);border:1px solid rgba(129,140,248,0.25);border-radius:10px;padding:14px;margin-top:16px">
          <div style="font-weight:600;color:#818cf8;font-size:13px;margin-bottom:8px">🛡️ Warden Review Actions</div>
          <input type="text" id="action-remark-${c.id}" placeholder="Enter remark or inspection note (required for reject)..." style="width:100%;padding:6px 10px;font-size:12px;border-radius:6px;background:#000;border:1px solid #444;color:#fff;margin-bottom:8px">
          <div style="display:flex;gap:8px">
            <button class="run-btn" onclick="handleWardenAction(${c.id}, 'approve')" style="background:#4ade80;color:#0a1205;font-weight:600;font-size:12px">✓ Approve to Office</button>
            <button class="run-btn outline" onclick="handleWardenAction(${c.id}, 'request_info')" style="color:#38bdf8;border-color:#38bdf844;font-size:12px">ℹ Request Info</button>
            <button class="run-btn outline" onclick="handleWardenAction(${c.id}, 'reject')" style="color:#f87171;border-color:#f8717144;font-size:12px">✕ Reject</button>
          </div>
        </div>
      `;
    }

    // Office Dispatch Action (WARDEN_APPROVED or REOPENED)
    if (['HOSTEL_OFFICE', 'SUPER_ADMIN'].includes(role) && (c.status === 'WARDEN_APPROVED' || c.status === 'REOPENED')) {
      const activeWorkers = _workers.filter(w => !w.is_on_leave);
      const workerOptions = activeWorkers.map(w => `<option value="${w.id}">${escapeHtml(w.name)} (${escapeHtml(w.skill || w.department || 'General')})</option>`).join('');
      actionPanelHtml = `
        <div style="background:rgba(251,191,36,0.08);border:1px solid rgba(251,191,36,0.25);border-radius:10px;padding:14px;margin-top:16px">
          <div style="font-weight:600;color:#fbbf24;font-size:13px;margin-bottom:8px">🏢 Hostel Office — Assign Available Worker</div>
          <div style="display:grid;grid-template-columns:1fr 1fr;gap:8px;margin-bottom:8px">
            <select id="action-worker-${c.id}" style="padding:6px;font-size:12px;border-radius:6px;background:#000;border:1px solid #444;color:#fff">
              <option value="">Select Technician...</option>
              ${workerOptions}
            </select>
            <input type="text" id="action-remark-${c.id}" placeholder="Assignment instructions..." style="padding:6px;font-size:12px;border-radius:6px;background:#000;border:1px solid #444;color:#fff">
          </div>
          <div style="display:flex;gap:8px">
            <button class="run-btn" onclick="handleOfficeAction(${c.id}, 'approve')" style="background:#fbbf24;color:#0a1205;font-weight:600;font-size:12px">👷 Assign Worker</button>
            <button class="run-btn outline" onclick="handleOfficeAction(${c.id}, 'reject')" style="color:#f87171;border-color:#f8717144;font-size:12px">✕ Reject</button>
          </div>
        </div>
      `;
    }

    // Worker Work Execution Action (ASSIGNED or IN_PROGRESS)
    if (['WORKER', 'SUPER_ADMIN'].includes(role) && (c.status === 'ASSIGNED' || c.status === 'IN_PROGRESS')) {
      actionPanelHtml = `
        <div style="background:rgba(74,222,128,0.08);border:1px solid rgba(74,222,128,0.25);border-radius:10px;padding:14px;margin-top:16px">
          <div style="font-weight:600;color:#4ade80;font-size:13px;margin-bottom:8px">👷 Worker Job Actions</div>
          <input type="text" id="action-remark-${c.id}" placeholder="Job note / proof of repair..." style="width:100%;padding:6px;font-size:12px;border-radius:6px;background:#000;border:1px solid #444;color:#fff;margin-bottom:8px">
          <div style="display:flex;gap:8px">
            ${c.status === 'ASSIGNED' ? `
              <button class="run-btn" onclick="handleWorkerAction(${c.id}, 'start')" style="background:#fb923c;color:#fff;font-size:12px;font-weight:600">▶ Start Work</button>
            ` : `
              <button class="run-btn" onclick="handleWorkerAction(${c.id}, 'complete')" style="background:#4ade80;color:#0a1205;font-size:12px;font-weight:600">✓ Mark Completed</button>
            `}
          </div>
        </div>
      `;
    }

    // Student Confirmation & Rating (COMPLETED)
    if (['STUDENT', 'SUPER_ADMIN'].includes(role) && c.status === 'COMPLETED') {
      actionPanelHtml = `
        <div style="background:rgba(74,222,128,0.08);border:1px solid rgba(74,222,128,0.25);border-radius:10px;padding:14px;margin-top:16px">
          <div style="font-weight:600;color:#4ade80;font-size:13px;margin-bottom:8px">⭐ Confirm Repair &amp; Rate Service</div>
          <div style="display:flex;gap:8px;align-items:center;margin-bottom:8px">
            <select id="complaint-rating-${c.id}" style="padding:6px;font-size:12px;border-radius:6px;background:#000;border:1px solid #444;color:#fff">
              <option value="5">⭐⭐⭐⭐⭐ Excellent (5/5)</option>
              <option value="4">⭐⭐⭐⭐ Good (4/5)</option>
              <option value="3">⭐⭐⭐ Satisfactory (3/5)</option>
              <option value="2">⭐⭐ Poor (2/5)</option>
              <option value="1">⭐ Unsatisfactory (1/5)</option>
            </select>
            <input type="text" id="action-feedback-${c.id}" placeholder="Feedback (optional)..." style="flex:1;padding:6px;font-size:12px;border-radius:6px;background:#000;border:1px solid #444;color:#fff">
          </div>
          <div style="display:flex;gap:8px">
            <button class="run-btn" onclick="handleCloseAction(${c.id}, 'close')" style="background:#4ade80;color:#0a1205;font-weight:600;font-size:12px">Confirm &amp; Close Ticket</button>
            <button class="run-btn outline" onclick="handleCloseAction(${c.id}, 'reopen')" style="color:#f97316;border-color:#f9731644;font-size:12px">🔄 Reopen (Issue Persists)</button>
          </div>
        </div>
      `;
    }

    // Student Reply to Info Request (INFO_REQUESTED)
    if (['STUDENT', 'SUPER_ADMIN'].includes(role) && c.status === 'INFO_REQUESTED') {
      actionPanelHtml = `
        <div style="background:rgba(56,189,248,0.08);border:1px solid rgba(56,189,248,0.25);border-radius:10px;padding:14px;margin-top:16px">
          <div style="font-weight:600;color:#38bdf8;font-size:13px;margin-bottom:8px">ℹ Warden Requested More Information</div>
          <input type="text" id="action-remark-${c.id}" placeholder="Provide clarification or additional details..." style="width:100%;padding:6px;font-size:12px;border-radius:6px;background:#000;border:1px solid #444;color:#fff;margin-bottom:8px">
          <button class="run-btn" onclick="handleStudentReply(${c.id})" style="background:#38bdf8;color:#0a1205;font-weight:600;font-size:12px">Submit Reply</button>
        </div>
      `;
    }

    container.innerHTML = `
      <div style="background:rgba(255,255,255,0.03);border:1px solid rgba(255,255,255,0.09);border-radius:14px;padding:20px">
        <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:8px">
          <div>
            <code style="font-size:14px;color:#818cf8;font-weight:700">${escapeHtml(c.ticket_no)}</code>
            <span style="margin-left:8px">${statusBadge(c.status)}</span>
          </div>
          <span style="font-size:12px;color:var(--text-muted)">Created ${timeAgo(c.created_at)}</span>
        </div>

        <h3 style="margin:12px 0 6px;font-size:18px">${escapeHtml(c.title)}</h3>
        <div style="font-size:12px;color:var(--text-muted);margin-bottom:14px">
          <span>📍 ${escapeHtml(c.location || 'SRM Hostel')}</span>
          ${c.category_name ? `<span style="margin-left:12px">🏷️ ${escapeHtml(c.category_name)}</span>` : ''}
          <span style="margin-left:12px">⚠️ Priority: <b>${c.priority}</b></span>
          ${c.sla_breached ? `<span style="margin-left:12px;color:#ef4444;font-weight:700">🚨 SLA Breached</span>` : ''}
        </div>

        <p style="background:rgba(0,0,0,0.3);padding:12px 14px;border-radius:8px;font-size:13px;line-height:1.5;color:rgba(255,255,255,0.9)">
          ${escapeHtml(c.description || 'No description provided.')}
        </p>

        <!-- Stepper Visualizer -->
        <div style="margin:20px 0;background:rgba(255,255,255,0.02);border:1px solid rgba(255,255,255,0.06);border-radius:10px;padding:14px">
          <div style="font-size:11px;font-weight:700;letter-spacing:1px;color:var(--text-muted);margin-bottom:12px">LIFECYCLE STEPPER</div>
          <div style="display:flex;justify-content:space-between;align-items:center;position:relative">
            ${steps.map((st, i) => {
              const isPast = currentStepIdx >= i;
              const isCurr = currentStepIdx === i;
              const dotColor = isCurr ? '#4ade80' : isPast ? '#38bdf8' : 'rgba(255,255,255,0.2)';
              return `
                <div style="display:flex;flex-direction:column;align-items:center;flex:1;text-align:center">
                  <div style="width:18px;height:18px;border-radius:50%;background:${dotColor};margin-bottom:4px;box-shadow:${isCurr ? '0 0 10px #4ade80' : 'none'}"></div>
                  <div style="font-size:10px;color:${isPast ? '#fff' : 'var(--text-muted)'};font-weight:${isCurr ? '700' : '400'}">${st.label}</div>
                </div>
              `;
            }).join('')}
          </div>
        </div>

        <!-- Attached Images -->
        ${(c.images && c.images.length) ? `
          <div style="margin-top:14px">
            <div style="font-size:11px;font-weight:700;color:var(--text-muted);margin-bottom:6px">ATTACHED PHOTOS:</div>
            <div style="display:flex;gap:8px;flex-wrap:wrap">
              ${c.images.map(img => `<img src="${CAMPUSOPS_API.base}/uploads/${img}" style="max-height:100px;border-radius:6px;border:1px solid rgba(255,255,255,0.15)">`).join('')}
            </div>
          </div>
        ` : ''}

        <!-- Timeline Remarks -->
        <div style="margin-top:18px">
          <div style="font-size:11px;font-weight:700;color:var(--text-muted);margin-bottom:8px">AUDIT TIMELINE:</div>
          <div style="display:flex;flex-direction:column;gap:6px">
            ${(c.timeline || []).map(t => `
              <div style="padding:6px 12px;border-left:3px solid #818cf8;background:rgba(255,255,255,0.02);border-radius:0 6px 6px 0">
                <div style="display:flex;justify-content:space-between;font-size:12px">
                  <span style="font-weight:600;color:#4ade80">${t.to_status?.replace(/_/g, ' ')}</span>
                  <span style="color:var(--text-muted);font-size:10px">${timeAgo(t.created_at)}</span>
                </div>
                ${t.remark ? `<div style="font-size:11px;color:rgba(255,255,255,0.8);margin-top:2px">${escapeHtml(t.remark)}</div>` : ''}
              </div>
            `).join('')}
          </div>
        </div>

        ${actionPanelHtml}
      </div>
    `;
  } catch (err) {
    container.innerHTML = `<div style="color:#f87171;padding:24px;text-align:center">${escapeHtml(err.message)}</div>`;
  }
}

async function loadReviewQueue() {
  const container = document.getElementById('complaints-queue-body');
  if (!container) return;
  try {
    const role = _currentUser?.role;
    let statusFilter = 'SUBMITTED';
    if (role === 'HOSTEL_OFFICE') statusFilter = 'WARDEN_APPROVED';

    const complaints = await CAMPUSOPS_API.getComplaints({ status: statusFilter, limit: 20 });
    if (!complaints.length) {
      container.innerHTML = `<div style="color:var(--text-muted);text-align:center;padding:24px">No pending items in your review queue.</div>`;
      return;
    }

    container.innerHTML = complaints.map(c => `
      <div style="background:rgba(255,255,255,0.03);border:1px solid rgba(255,255,255,0.08);border-radius:10px;padding:12px;margin-bottom:8px;display:flex;justify-content:space-between;align-items:center">
        <div>
          <div style="font-weight:600;font-size:13px">${escapeHtml(c.title)}</div>
          <div style="font-size:11px;color:var(--text-muted)"><code>${escapeHtml(c.ticket_no)}</code> · 📍 ${escapeHtml(c.location || 'SRM')} · Priority: <b>${c.priority}</b></div>
        </div>
        <button class="run-btn outline" onclick="showComplaintDetail(${c.id})" style="padding:4px 10px;font-size:11px">Review Ticket →</button>
      </div>
    `).join('');
  } catch (_) {}
}

async function handleWardenAction(id, action) {
  const remark = document.getElementById(`action-remark-${id}`)?.value || '';
  if (action === 'reject' && !remark.trim()) {
    showToast('Rejection reason is required.', 'error');
    return;
  }
  try {
    await CAMPUSOPS_API.wardenAction(id, action, remark);
    showToast(`Warden action '${action}' recorded.`, 'success');
    showComplaintDetail(id);
    loadComplaintsList();
    updateCardBadges();
  } catch (err) { showToast(err.message, 'error'); }
}

async function handleOfficeAction(id, action) {
  const workerId = document.getElementById(`action-worker-${id}`)?.value;
  const remark = document.getElementById(`action-remark-${id}`)?.value || '';
  if (action === 'approve' && !workerId) {
    showToast('Please select a worker to assign.', 'error');
    return;
  }
  try {
    await CAMPUSOPS_API.officeAction(id, action, workerId ? parseInt(workerId) : null, remark);
    showToast('Worker assigned and ticket updated.', 'success');
    showComplaintDetail(id);
    loadComplaintsList();
    updateCardBadges();
  } catch (err) { showToast(err.message, 'error'); }
}

async function handleWorkerAction(id, action) {
  const remark = document.getElementById(`action-remark-${id}`)?.value || '';
  try {
    await CAMPUSOPS_API.workerAction(id, action, remark);
    showToast(action === 'start' ? 'Job started.' : 'Job marked completed!', 'success');
    showComplaintDetail(id);
    loadComplaintsList();
    updateCardBadges();
  } catch (err) { showToast(err.message, 'error'); }
}

async function handleCloseAction(id, action) {
  const rating = parseInt(document.getElementById(`complaint-rating-${id}`)?.value || '5');
  const feedback = document.getElementById(`action-feedback-${id}`)?.value || '';
  try {
    await CAMPUSOPS_API.closeComplaint(id, action, rating, feedback);
    showToast(action === 'close' ? 'Ticket confirmed & closed. Thank you!' : 'Ticket reopened.', 'success');
    showComplaintDetail(id);
    loadComplaintsList();
    updateCardBadges();
  } catch (err) { showToast(err.message, 'error'); }
}

async function handleStudentReply(id) {
  const remark = document.getElementById(`action-remark-${id}`)?.value || '';
  if (!remark.trim()) { showToast('Reply text required.', 'error'); return; }
  try {
    await CAMPUSOPS_API.studentReply(id, remark);
    showToast('Reply submitted to warden.', 'success');
    showComplaintDetail(id);
  } catch (err) { showToast(err.message, 'error'); }
}

// ── 2. RESOURCE ALLOCATION MODULE (Module 2) ────────────── //
let _selectedBookingResource = null;

function initResourcesWorkspace() {
  loadResourcesList();
  loadPendingRequests();
  loadManagerApprovals();
  populateCalendarResourceDropdown();
}

function switchResourcesTab(tab) {
  _currentTabState['resources'] = tab;
  ['browse', 'book', 'calendar', 'requests', 'manage'].forEach(t => {
    const btn = document.getElementById(`resources-tab-${t}`);
    const panel = document.getElementById(`resources-${t}-panel`);
    if (btn) btn.classList.toggle('active', t === tab);
    if (panel) panel.style.display = t === tab ? 'block' : 'none';
  });

  if (tab === 'browse') loadResourcesList();
  if (tab === 'calendar') renderResourceCalendar();
  if (tab === 'requests') loadPendingRequests();
  if (tab === 'manage') loadManagerApprovals();
  if (tab === 'book' && !_selectedBookingResource) {
    CAMPUSOPS_API.getResources().then(items => {
      if (items && items.length) {
        selectResourceForBooking(items[0]);
      }
    });
  }
}

async function loadResourcesList() {
  const grid = document.getElementById('resources-grid-body');
  if (!grid) return;
  grid.innerHTML = `<div style="text-align:center;padding:24px"><div class="loader-ring"></div></div>`;

  try {
    const type = document.getElementById('resources-filter')?.value;
    const params = type && type !== 'ALL' ? { type } : {};
    const items = await CAMPUSOPS_API.getResources(params);

    grid.innerHTML = items.map(r => {
      const avail = r.availability || {};
      const isFree = avail.is_free !== false;
      const badgeBg = isFree ? 'rgba(74,222,128,0.12)' : 'rgba(239,68,68,0.12)';
      const badgeBorder = isFree ? 'rgba(74,222,128,0.3)' : 'rgba(239,68,68,0.3)';
      const badgeColor = isFree ? '#4ade80' : '#f87171';
      const badgeText = avail.status_label || (isFree ? '🟢 FREE' : '🔴 OCCUPIED');

      return `
        <div class="resource-card" onclick="selectResourceForBooking(${JSON.stringify(r).replace(/"/g, '&quot;')})">
          <div style="font-size:24px;margin-bottom:6px">${resourceIcon(r.type)}</div>
          <div style="font-weight:600;font-size:14px">${escapeHtml(r.name)}</div>
          <div style="font-size:11px;color:var(--text-muted)">📍 ${escapeHtml(r.location)}</div>
          ${r.capacity ? `<div style="font-size:11px;color:#fbbf24;margin-top:2px">Capacity: ${r.capacity} seats</div>` : ''}
          <div style="margin-top:8px;font-size:10px;font-weight:600;padding:2px 8px;border-radius:6px;background:${badgeBg};border:1px solid ${badgeBorder};color:${badgeColor};display:inline-block">
            ${escapeHtml(badgeText)}
          </div>
          <div style="margin-top:6px;font-size:10px;color:#c084fc">Click to Reserve →</div>
        </div>
      `;
    }).join('') || '<div style="color:var(--text-muted)">No resources found.</div>';
  } catch (err) {
    grid.innerHTML = `<div style="color:#f87171">${escapeHtml(err.message)}</div>`;
  }
}

function selectResourceForBooking(res) {
  _selectedBookingResource = res;
  switchResourcesTab('book');
  document.getElementById('booking-resource-name').textContent = res.name;
  document.getElementById('booking-resource-type').textContent = res.type?.replace(/_/g, ' ');
  document.getElementById('booking-conflict-panel').style.display = 'none';

  // Update live status box
  const statusBox = document.getElementById('booking-live-status-box');
  const statusDot = document.getElementById('booking-status-dot');
  const statusText = document.getElementById('booking-status-text');
  const statusDetail = document.getElementById('booking-status-detail');

  if (statusBox && statusText) {
    statusBox.style.display = 'flex';
    const avail = res.availability || {};
    const isFree = avail.is_free !== false;
    if (isFree) {
      statusBox.style.background = 'rgba(74,222,128,0.08)';
      statusBox.style.borderColor = 'rgba(74,222,128,0.3)';
      if (statusDot) statusDot.style.background = '#4ade80';
      statusText.style.color = '#4ade80';
      statusText.textContent = avail.status_label || '🟢 FREE (Available now)';
      if (statusDetail) statusDetail.textContent = avail.free_until_formatted || '';
    } else {
      statusBox.style.background = 'rgba(239,68,68,0.08)';
      statusBox.style.borderColor = 'rgba(239,68,68,0.3)';
      if (statusDot) statusDot.style.background = '#ef4444';
      statusText.style.color = '#f87171';
      statusText.textContent = avail.status_label || '🔴 OCCUPIED';
      if (statusDetail) statusDetail.textContent = avail.free_until_formatted || (avail.current_booking ? `By ${avail.current_booking.requester}` : '');
    }
  }

  // Default time: tomorrow 10:00 - 12:00
  const tom = new Date(Date.now() + 86400000);
  const tomStr = tom.toISOString().split('T')[0];
  const startEl = document.getElementById('booking-start');
  const endEl = document.getElementById('booking-end');
  if (startEl && !startEl.value) startEl.value = `${tomStr}T10:00`;
  if (endEl && !endEl.value) endEl.value = `${tomStr}T12:00`;
}

async function submitBooking() {
  if (!_selectedBookingResource) {
    showToast('Please select a resource to book.', 'error');
    return;
  }
  const startVal = document.getElementById('booking-start')?.value;
  const endVal   = document.getElementById('booking-end')?.value;
  const purpose  = document.getElementById('booking-purpose')?.value?.trim();

  if (!startVal || !endVal || !purpose) {
    showToast('Please fill all booking fields.', 'error');
    return;
  }

  const startDate = new Date(startVal);
  const endDate = new Date(endVal);
  if (endDate <= startDate) {
    showToast('End time must be after start time.', 'warning');
    return;
  }
  if (endDate < new Date()) {
    showToast('Cannot book a time slot in the past.', 'warning');
    return;
  }

  const btn = document.getElementById('booking-submit-btn');
  btn.textContent = 'Verifying Availability...'; btn.disabled = true;

  try {
    const resId = _selectedBookingResource?.id || _selectedBookingResource?.resource_id;
    if (!resId) {
      showToast('Please select a resource to book.', 'error');
      btn.textContent = '📅 Confirm Booking Request'; btn.disabled = false;
      return;
    }

    const res = await CAMPUSOPS_API.createRequest({
      resource_id: parseInt(resId, 10),
      start_time: startDate.toISOString(),
      end_time:   endDate.toISOString(),
      purpose,
    });

    if (res.conflict) {
      showToast(res.message || 'Time slot conflict detected!', 'warning');
      const conflictPanel = document.getElementById('booking-conflict-panel');
      const conflictMsg = document.getElementById('booking-conflict-msg');
      const altContainer = document.getElementById('booking-alternatives');
      
      conflictPanel.style.display = 'block';
      conflictMsg.textContent = `⚠️ Conflict: ${res.message || 'Slot is already booked'}`;

      const alts = res.alternatives || [];
      altContainer.innerHTML = alts.map(a => `
        <div class="resource-card" style="padding:10px;cursor:pointer" onclick="selectAlternativeResource(${JSON.stringify(a).replace(/"/g, '&quot;')})">
          <div style="font-weight:600;font-size:12px">${escapeHtml(a.resource_name || a.label || 'Alternative')}</div>
          <div style="font-size:10px;color:var(--text-muted)">${escapeHtml(a.location || 'Campus')} · Cap: ${a.capacity || 'N/A'}</div>
          <div style="font-size:10px;color:#c084fc;margin-top:4px">Click to Switch →</div>
        </div>
      `).join('') || '<div style="color:var(--text-muted);font-size:12px">No automatic alternatives found. Try another slot.</div>';
    } else {
      showToast('Booking request submitted! Resource Manager has received the request.', 'success');
      switchResourcesTab('requests');
      loadPendingRequests();
      loadManagerApprovals();
      loadResourcesList();
      updateCardBadges();
    }
  } catch (err) {
    showToast('Booking failed: ' + (err.message || 'Internal Server Error'), 'error');
  } finally {
    btn.textContent = '📅 Confirm Booking Request'; btn.disabled = false;
  }
}

function selectAlternativeResource(alt) {
  const resId = alt.resource_id || alt.id;
  const resName = alt.resource_name || alt.name || 'Alternative Resource';
  const resType = alt.resource_type || (alt.type === 'ALTERNATIVE_SLOT' || alt.type === 'OTHER_RESOURCE' ? (_selectedBookingResource?.type || 'CLASSROOM') : alt.type);

  _selectedBookingResource = {
    ...alt,
    id: resId,
    name: resName,
    type: resType,
  };

  const nameEl = document.getElementById('booking-resource-name');
  if (nameEl) nameEl.textContent = resName;
  const typeEl = document.getElementById('booking-resource-type');
  if (typeEl) typeEl.textContent = (resType || '').replace(/_/g, ' ');

  if (alt.start_time && alt.end_time) {
    const sDate = new Date(alt.start_time);
    const eDate = new Date(alt.end_time);
    const pad = n => String(n).padStart(2, '0');
    const toInputVal = d => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
    const startEl = document.getElementById('booking-start');
    const endEl = document.getElementById('booking-end');
    if (startEl) startEl.value = toInputVal(sDate);
    if (endEl) endEl.value = toInputVal(eDate);
  }

  const conflictPanel = document.getElementById('booking-conflict-panel');
  if (conflictPanel) conflictPanel.style.display = 'none';

  showToast(`Switched resource to ${resName}`, 'info');
}

function prefillConflictDemo(showAlts = false) {
  // Finds Seminar Hall A or Lab 101 to demonstrate conflict
  CAMPUSOPS_API.getResources().then(resources => {
    const target = resources.find(r => r.name.includes('Seminar Hall') || r.name.includes('Lab 101')) || resources[0];
    if (target) {
      selectResourceForBooking(target);
      // Pre-fill with common slot that will trigger conflict check
      const tom = new Date(Date.now() + 86400000);
      const tomStr = tom.toISOString().split('T')[0];
      document.getElementById('booking-start').value = `${tomStr}T14:00`;
      document.getElementById('booking-end').value = `${tomStr}T16:00`;
      document.getElementById('booking-purpose').value = 'AI & Machine Learning Symposium';
      if (showAlts) submitBooking();
    }
  });
}

async function loadPendingRequests() {
  const container = document.getElementById('requests-list');
  if (!container) return;
  try {
    const reqs = await CAMPUSOPS_API.getRequests();
    if (!reqs.length) {
      container.innerHTML = `<div style="text-align:center;color:var(--text-muted);padding:24px">No booking requests found.</div>`;
      return;
    }

    container.innerHTML = reqs.map(r => `
      <div style="background:rgba(255,255,255,0.03);border:1px solid rgba(255,255,255,0.08);border-radius:10px;padding:12px;margin-bottom:8px;display:flex;justify-content:space-between;align-items:center">
        <div>
          <div style="font-weight:600;font-size:13px">${escapeHtml(r.resource_name || 'Resource')}</div>
          <div style="font-size:11px;color:var(--text-muted)">${new Date(r.start_time).toLocaleString()} – ${new Date(r.end_time).toLocaleTimeString()}</div>
          <div style="font-size:11px;color:rgba(255,255,255,0.7);margin-top:2px">Purpose: ${escapeHtml(r.purpose)}</div>
        </div>
        <div style="display:flex;align-items:center;gap:8px">
          ${statusBadge(r.status)}
          ${['PENDING', 'APPROVED', 'ALLOCATED'].includes(r.status) ? `
            <button class="run-btn outline" onclick="cancelBookingRequest(${r.id})" style="color:#f87171;border-color:#f8717144;padding:3px 8px;font-size:11px">Cancel</button>
          ` : ''}
        </div>
      </div>
    `).join('');
  } catch (_) {}
}

async function cancelBookingRequest(id) {
  if (!confirm('Cancel this booking request? This frees the slot immediately.')) return;
  try {
    await CAMPUSOPS_API.cancelRequest(id);
    showToast('Booking cancelled. Slot freed immediately.', 'info');
    loadPendingRequests();
    renderResourceCalendar();
    updateCardBadges();
  } catch (err) { showToast(err.message, 'error'); }
}

let _allRoomLogsData = [];

function switchManagerSubTab(tab) {
  const btnAppr = document.getElementById('mgr-subtab-approvals');
  const btnLogs = document.getElementById('mgr-subtab-logs');
  const panelAppr = document.getElementById('mgr-panel-approvals');
  const panelLogs = document.getElementById('mgr-panel-logs');

  if (tab === 'approvals') {
    if (btnAppr) { btnAppr.className = 'run-btn active'; btnAppr.style.background = ''; }
    if (btnLogs) { btnLogs.className = 'run-btn outline'; }
    if (panelAppr) panelAppr.style.display = 'block';
    if (panelLogs) panelLogs.style.display = 'none';
  } else {
    if (btnAppr) { btnAppr.className = 'run-btn outline'; }
    if (btnLogs) { btnLogs.className = 'run-btn active'; }
    if (panelAppr) panelAppr.style.display = 'none';
    if (panelLogs) panelLogs.style.display = 'block';
    loadRoomAvailabilityLogs();
  }
}

async function loadManagerApprovals() {
  const container = document.getElementById('manager-approvals-list');
  const badge = document.getElementById('mgr-pending-badge');
  if (container) {
    try {
      const reqs = await CAMPUSOPS_API.getRequests();
      const pendings = reqs.filter(r => r.status === 'PENDING');
      if (badge) badge.textContent = pendings.length;

      if (!pendings.length) {
        container.innerHTML = `<div style="text-align:center;color:var(--text-muted);padding:24px;background:rgba(255,255,255,0.02);border-radius:10px;border:1px dashed rgba(255,255,255,0.1)">✓ All caught up! No pending booking requests requiring approval.</div>`;
      } else {
        container.innerHTML = pendings.map(r => `
          <div style="background:rgba(255,255,255,0.03);border:1px solid rgba(255,255,255,0.08);border-radius:10px;padding:14px;margin-bottom:10px;display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:10px">
            <div>
              <div style="font-weight:600;font-size:14px;display:flex;align-items:center;gap:6px">
                <span>🏛️ ${escapeHtml(r.resource_name || 'Resource')}</span>
                <span style="font-size:10px;background:#fbbf2422;color:#fbbf24;border:1px solid #fbbf2444;border-radius:6px;padding:1px 6px">PENDING APPROVAL</span>
              </div>
              <div style="font-size:12px;color:rgba(255,255,255,0.85);margin-top:3px">
                Requested by: <b style="color:#38bdf8">${escapeHtml(r.user_name || r.requester_name || 'Faculty / Student')}</b> (${escapeHtml(r.department || 'SRM')})
              </div>
              <div style="font-size:11px;color:var(--text-muted);margin-top:2px">
                🕒 Slot: <b>${r.start_formatted || new Date(r.start_time).toLocaleString()}</b> – <b>${r.end_formatted || new Date(r.end_time).toLocaleTimeString()}</b>
              </div>
              <div style="font-size:11px;color:rgba(255,255,255,0.7);margin-top:3px;background:rgba(255,255,255,0.03);padding:4px 8px;border-radius:6px">
                Purpose: <i>${escapeHtml(r.purpose)}</i>
              </div>
            </div>
            <div style="display:flex;gap:8px">
              <button class="run-btn" onclick="managerActionRequest(${r.id}, 'approve')" style="background:#4ade80;color:#0a1205;font-weight:700;padding:6px 14px;font-size:12px;box-shadow:0 0 12px rgba(74,222,128,0.25)">✓ Approve &amp; Allocate</button>
              <button class="run-btn outline" onclick="managerPromptReject(${r.id})" style="color:#f87171;border-color:#f8717144;padding:6px 12px;font-size:12px">✕ Reject</button>
            </div>
          </div>
        `).join('');
      }
    } catch (_) {}
  }

  // Pre-fetch / refresh room logs
  loadRoomAvailabilityLogs();
}

async function managerPromptReject(id) {
  const remark = prompt('Enter rejection reason (optional):', 'Slot unavailable or scheduling conflict');
  if (remark !== null) {
    managerActionRequest(id, 'reject', remark);
  }
}

async function managerActionRequest(id, action, remark = '') {
  try {
    const finalRemark = remark || (action === 'approve' ? 'Approved by Resource Manager' : 'Rejected by Resource Manager');
    const res = await CAMPUSOPS_API.actionRequest(id, action, finalRemark);
    showToast(action === 'approve' ? 'Booking approved and slot allocated successfully! 🎉' : 'Booking request rejected.', 'success');
    loadManagerApprovals();
    loadPendingRequests();
    loadRoomAvailabilityLogs();
    renderResourceCalendar();
    loadResourcesList();
    updateCardBadges();
  } catch (err) {
    showToast('Action failed: ' + err.message, 'error');
  }
}

async function loadRoomAvailabilityLogs() {
  const listEl = document.getElementById('manager-room-logs-list');
  if (!listEl) return;
  try {
    const data = await CAMPUSOPS_API.getResourceLogs();
    _allRoomLogsData = data || [];
    renderRoomLogsList(_allRoomLogsData);
  } catch (err) {
    listEl.innerHTML = `<div style="color:#f87171;padding:16px">Failed to load room logs: ${escapeHtml(err.message)}</div>`;
  }
}

function filterRoomLogs(query) {
  if (!_allRoomLogsData) return;
  const q = (query || '').toLowerCase().trim();
  if (!q) {
    renderRoomLogsList(_allRoomLogsData);
    return;
  }
  const filtered = _allRoomLogsData.filter(item => {
    const r = item.resource || {};
    return (r.name && r.name.toLowerCase().includes(q)) ||
           (r.location && r.location.toLowerCase().includes(q)) ||
           (r.type && r.type.toLowerCase().includes(q));
  });
  renderRoomLogsList(filtered);
}

function renderRoomLogsList(items) {
  const listEl = document.getElementById('manager-room-logs-list');
  if (!listEl) return;

  const totalEl = document.getElementById('mgr-stat-total');
  const freeEl  = document.getElementById('mgr-stat-free');
  const busyEl  = document.getElementById('mgr-stat-busy');

  const freeCount = items.filter(i => i.availability && i.availability.is_free).length;
  const busyCount = items.length - freeCount;

  if (totalEl) totalEl.textContent = `Total: ${items.length}`;
  if (freeEl)  freeEl.textContent  = `🟢 Free: ${freeCount}`;
  if (busyEl)  busyEl.textContent  = `🔴 Occupied: ${busyCount}`;

  if (!items.length) {
    listEl.innerHTML = `<div style="text-align:center;color:var(--text-muted);padding:24px">No matching rooms found.</div>`;
    return;
  }

  listEl.innerHTML = items.map(item => {
    const r = item.resource || {};
    const avail = item.availability || {};
    const isFree = avail.is_free !== false;
    const badgeColor = isFree ? '#4ade80' : '#f87171';
    const badgeBg = isFree ? 'rgba(74,222,128,0.12)' : 'rgba(239,68,68,0.12)';
    const badgeBorder = isFree ? 'rgba(74,222,128,0.3)' : 'rgba(239,68,68,0.3)';
    const statusText = avail.status_label || (isFree ? '🟢 FREE' : '🔴 OCCUPIED');
    const freeUntilText = avail.free_until_formatted || (isFree ? 'Free indefinitely' : '');
    const logsCount = (item.logs || []).length;

    let occupantOrNextHtml = '';
    if (!isFree && avail.current_booking) {
      occupantOrNextHtml = `
        <div style="font-size:11px;color:#fca5a5;margin-top:4px">
          Occupied by: <b>${escapeHtml(avail.current_booking.requester || 'User')}</b> (${escapeHtml(avail.current_booking.department || 'SRM')}) — <i>${escapeHtml(avail.current_booking.purpose || '')}</i>
        </div>
      `;
    } else if (isFree && avail.next_booking) {
      occupantOrNextHtml = `
        <div style="font-size:11px;color:#86efac;margin-top:4px">
          Next upcoming reservation: <b>${escapeHtml(avail.next_booking.requester || 'User')}</b> (${escapeHtml(avail.next_booking.department || 'SRM')}) on <i>${escapeHtml(avail.next_booking.purpose || '')}</i>
        </div>
      `;
    }

    return `
      <div style="background:rgba(255,255,255,0.03);border:1px solid rgba(255,255,255,0.08);border-radius:12px;padding:14px;display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:10px">
        <div style="flex:1;min-width:240px">
          <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap">
            <span style="font-size:18px">${resourceIcon(r.type)}</span>
            <span style="font-weight:700;font-size:14px">${escapeHtml(r.name)}</span>
            <span style="font-size:11px;color:var(--text-muted)">📍 ${escapeHtml(r.location || 'Campus')} · Cap: ${r.capacity || 'N/A'}</span>
          </div>
          <div style="margin-top:6px;display:flex;align-items:center;gap:8px;flex-wrap:wrap">
            <span style="font-size:11px;font-weight:700;padding:2px 8px;border-radius:6px;background:${badgeBg};border:1px solid ${badgeBorder};color:${badgeColor}">
              ${escapeHtml(statusText)}
            </span>
            <span style="font-size:12px;font-weight:500;color:rgba(255,255,255,0.8)">
              ${escapeHtml(freeUntilText)}
            </span>
          </div>
          ${occupantOrNextHtml}
        </div>
        <div style="display:flex;gap:8px">
          <button class="run-btn outline" onclick="openRoomHistoryModal(${r.id})" style="padding:6px 12px;font-size:12px;display:flex;align-items:center;gap:6px">
            📜 Room History Logs <span style="background:rgba(255,255,255,0.1);padding:1px 6px;border-radius:99px;font-size:10px">${logsCount}</span>
          </button>
          <button class="run-btn" onclick="selectResourceForBooking(${JSON.stringify(r).replace(/"/g, '&quot;')})" style="background:linear-gradient(135deg,#9333ea,#7c3aed);padding:6px 12px;font-size:12px">
            📅 Book
          </button>
        </div>
      </div>
    `;
  }).join('');
}

function openRoomHistoryModal(resourceId) {
  const item = (_allRoomLogsData || []).find(i => i.resource && i.resource.id === resourceId);
  if (!item) return;

  const modal = document.getElementById('ws-room-history-modal');
  const title = document.getElementById('room-history-title');
  const summary = document.getElementById('room-history-status-summary');
  const timeline = document.getElementById('room-history-timeline');
  const countEl = document.getElementById('room-history-count');

  const r = item.resource || {};
  const avail = item.availability || {};
  const logs = item.logs || [];

  if (title) title.textContent = `${r.name} — Logs & Availability`;
  if (countEl) countEl.textContent = `${logs.length} total entries`;

  const isFree = avail.is_free !== false;
  const statusColor = isFree ? '#4ade80' : '#f87171';

  if (summary) {
    summary.innerHTML = `
      <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:8px">
        <div>
          <div style="font-size:11px;color:var(--text-muted);text-transform:uppercase;letter-spacing:1px">Current Real-Time Status</div>
          <div style="font-size:15px;font-weight:700;color:${statusColor};margin-top:2px">
            ${escapeHtml(avail.status_label || (isFree ? '🟢 FREE' : '🔴 OCCUPIED'))}
          </div>
          <div style="font-size:12px;color:rgba(255,255,255,0.7);margin-top:2px">
            ${escapeHtml(avail.free_until_formatted || '')}
          </div>
        </div>
        <div style="text-align:right">
          <div style="font-size:11px;color:var(--text-muted)">Location &amp; Capacity</div>
          <div style="font-size:13px;font-weight:600">${escapeHtml(r.location || 'Campus')} · ${r.capacity || 'N/A'} seats</div>
        </div>
      </div>
    `;
  }

  if (timeline) {
    if (!logs.length) {
      timeline.innerHTML = `<div style="text-align:center;color:var(--text-muted);padding:24px">No previous or upcoming reservation logs recorded for this room.</div>`;
    } else {
      timeline.innerHTML = logs.map(l => {
        let badgeColor = '#4ade80';
        let badgeBg = 'rgba(74,222,128,0.12)';
        if (l.status === 'PENDING') { badgeColor = '#fbbf24'; badgeBg = 'rgba(251,191,36,0.12)'; }
        else if (l.status === 'REJECTED' || l.status === 'CANCELLED') { badgeColor = '#f87171'; badgeBg = 'rgba(239,68,68,0.12)'; }

        let timeTag = '';
        if (l.is_current) timeTag = '<span style="background:#ef4444;color:#fff;border-radius:4px;padding:1px 5px;font-size:9px;font-weight:700;margin-left:6px">● CURRENTLY ACTIVE</span>';
        else if (l.is_upcoming) timeTag = '<span style="background:#38bdf822;color:#38bdf8;border-radius:4px;padding:1px 5px;font-size:9px;font-weight:600;margin-left:6px">UPCOMING</span>';

        return `
          <div style="background:rgba(255,255,255,0.02);border:1px solid rgba(255,255,255,0.06);border-radius:8px;padding:10px 12px">
            <div style="display:flex;justify-content:space-between;align-items:center">
              <div style="display:flex;align-items:center;gap:6px">
                <span style="font-weight:600;font-size:13px">${escapeHtml(l.purpose || 'Reservation')}</span>
                ${timeTag}
              </div>
              <span style="font-size:10px;font-weight:700;padding:2px 6px;border-radius:4px;background:${badgeBg};color:${badgeColor}">
                ${escapeHtml(l.status)}
              </span>
            </div>
            <div style="font-size:11px;color:rgba(255,255,255,0.8);margin-top:4px">
              👤 <b>${escapeHtml(l.requester_name)}</b> (${escapeHtml(l.department)})
            </div>
            <div style="font-size:11px;color:var(--text-muted);margin-top:2px">
              📅 ${escapeHtml(l.start_formatted)} – ${escapeHtml(l.end_formatted)} (${l.duration})
            </div>
            ${l.remark ? `<div style="font-size:10px;color:var(--text-muted);margin-top:2px">Remark: <i>${escapeHtml(l.remark)}</i></div>` : ''}
          </div>
        `;
      }).join('');
    }
  }

  if (modal) modal.dataset.state = 'visible';
}

function closeRoomHistoryModal() {
  const modal = document.getElementById('ws-room-history-modal');
  if (modal) modal.dataset.state = 'hidden';
}


async function populateCalendarResourceDropdown() {
  const sel = document.getElementById('calendar-resource-select');
  if (!sel) return;
  try {
    const resources = await CAMPUSOPS_API.getResources();
    sel.innerHTML = resources.map(r => `<option value="${r.id}">${escapeHtml(r.name)} (${escapeHtml(r.location)})</option>`).join('');
    const dateInput = document.getElementById('calendar-date-select');
    if (dateInput && !dateInput.value) {
      dateInput.value = new Date().toISOString().split('T')[0];
    }
  } catch (_) {}
}

async function renderResourceCalendar() {
  const grid = document.getElementById('calendar-slots-grid');
  const sel = document.getElementById('calendar-resource-select');
  const dateInput = document.getElementById('calendar-date-select');
  if (!grid || !sel) return;

  const resourceId = sel.value;
  const dateStr = dateInput?.value || new Date().toISOString().split('T')[0];
  if (!resourceId) return;

  grid.innerHTML = `<div style="text-align:center;padding:24px"><div class="loader-ring"></div></div>`;

  try {
    const cal = await CAMPUSOPS_API.getResourceCalendar(resourceId, dateStr);
    const slots = cal.slots || [];
    
    grid.innerHTML = slots.map(s => {
      const isFree = s.status === 'FREE';
      const isBooked = s.status === 'BOOKED' || s.status === 'ALLOCATED';
      const isPending = s.status === 'PENDING';
      const bg = isFree ? 'rgba(74,222,128,0.1)' : isBooked ? 'rgba(239,68,68,0.15)' : 'rgba(251,191,36,0.15)';
      const borderColor = isFree ? '#4ade80' : isBooked ? '#ef4444' : '#fbbf24';
      const color = isFree ? '#4ade80' : isBooked ? '#f87171' : '#fbbf24';

      return `
        <div style="background:${bg};border:1px solid ${borderColor};border-radius:8px;padding:8px;text-align:center;cursor:${isFree ? 'pointer' : 'default'}"
          ${isFree ? `onclick="bookSlotFromCalendar(${resourceId}, '${dateStr}', '${s.start_time}', '${s.end_time}')"` : ''}>
          <div style="font-weight:600;font-size:12px">${s.start_time} – ${s.end_time}</div>
          <div style="font-size:10px;color:${color};margin-top:2px;font-weight:600">${s.status}</div>
          ${s.department ? `<div style="font-size:9px;color:var(--text-muted);margin-top:2px">${escapeHtml(s.department)}</div>` : ''}
        </div>
      `;
    }).join('') || '<div style="color:var(--text-muted);padding:12px">No slots available for this date.</div>';
  } catch (err) {
    grid.innerHTML = `<div style="color:#f87171">${escapeHtml(err.message)}</div>`;
  }
}

function bookSlotFromCalendar(resourceId, dateStr, startT, endT) {
  CAMPUSOPS_API.getResources().then(resources => {
    const res = resources.find(r => r.id === resourceId);
    if (res) {
      selectResourceForBooking(res);
      document.getElementById('booking-start').value = `${dateStr}T${startT}`;
      document.getElementById('booking-end').value = `${dateStr}T${endT}`;
      showToast(`Selected slot ${startT} - ${endT}. Enter purpose and confirm.`, 'info');
    }
  });
}

function resourceIcon(type) {
  const map = { LAB:'🔬', SEMINAR_HALL:'🏛️', CLASSROOM:'📚', MEETING_ROOM:'💼', STUDY_ROOM:'📖', EQUIPMENT:'⚙️', VEHICLE:'🚐', WORKER:'👷' };
  return map[type] || '🏢';
}

// ── 3. ANALYTICS & SLA MODULE (Module 3) ─────────────────── //
function initAnalyticsWorkspace() {
  loadCampusAnalytics();
  loadUtilizationTab();
  loadHeatmapTab();
  loadSlaTrackerTab();
}

function switchAnalyticsTab(tab) {
  _currentTabState['analytics'] = tab;
  ['overview', 'utilization', 'heatmap', 'sla'].forEach(t => {
    const btn = document.getElementById(`analytics-tab-${t}`);
    const panel = document.getElementById(`analytics-${t}-panel`);
    if (btn) btn.classList.toggle('active', t === tab);
    if (panel) panel.style.display = t === tab ? 'block' : 'none';
  });

  if (tab === 'overview') loadCampusAnalytics();
  if (tab === 'utilization') loadUtilizationTab();
  if (tab === 'heatmap') loadHeatmapTab();
  if (tab === 'sla') loadSlaTrackerTab();
}

async function loadCampusAnalytics() {
  const container = document.getElementById('ws-analytics-content');
  if (!container) return;
  container.innerHTML = `<div style="text-align:center;padding:30px"><div class="loader-ring"></div></div>`;

  try {
    const [complaints, utilization, approvals] = await Promise.all([
      CAMPUSOPS_API.getComplaintAnalytics(30),
      CAMPUSOPS_API.getUtilization(30),
      CAMPUSOPS_API.getApprovalRate(30),
    ]);

    container.innerHTML = `
      <div class="findings-grid">
        <!-- Tile 1: Complaints Overview -->
        <div class="finding-card">
          <div class="finding-type-badge" style="background:#ff4d4d22;color:#ff4d4d">SERVICE DESK</div>
          <div class="finding-title">Complaints Summary (30 Days)</div>
          <div style="display:grid;grid-template-columns:1fr 1fr;gap:8px;margin-top:8px">
            <div class="stat-mini"><div class="stat-mini-val">${complaints.total || 0}</div><div class="stat-mini-lbl">Total</div></div>
            <div class="stat-mini"><div class="stat-mini-val" style="color:#f87171">${complaints.sla_breaches || 0}</div><div class="stat-mini-lbl">SLA Breaches</div></div>
            <div class="stat-mini"><div class="stat-mini-val" style="color:#4ade80">${complaints.by_status?.CLOSED || 0}</div><div class="stat-mini-lbl">Closed</div></div>
            <div class="stat-mini"><div class="stat-mini-val" style="color:#fbbf24">${complaints.avg_resolution_hours ? complaints.avg_resolution_hours + 'h' : '18h'}</div><div class="stat-mini-lbl">Avg Resolution</div></div>
          </div>
        </div>

        <!-- Tile 2: Utilization % -->
        <div class="finding-card">
          <div class="finding-type-badge" style="background:#c084fc22;color:#c084fc">RESOURCE UTILIZATION</div>
          <div class="finding-title">Top Resources</div>
          ${(utilization.resources || []).slice(0, 5).map(r => `
            <div style="margin-top:8px">
              <div style="display:flex;justify-content:space-between;font-size:12px">
                <span>${escapeHtml(r.resource_name)}</span>
                <span style="font-weight:600;color:${r.utilization_pct > 50 ? '#4ade80' : '#fbbf24'}">${r.utilization_pct}%</span>
              </div>
              <div class="score-bar"><div class="score-fill" style="width:${r.utilization_pct}%;background:${r.utilization_pct > 50 ? '#4ade80' : '#fbbf24'}"></div></div>
            </div>
          `).join('')}
        </div>

        <!-- Tile 3: Approvals -->
        <div class="finding-card">
          <div class="finding-type-badge" style="background:#4ade8022;color:#4ade80">BOOKING APPROVALS</div>
          <div class="finding-title">Approval Rate</div>
          <div style="text-align:center;margin:14px 0">
            <div style="font-size:42px;font-weight:700;color:#4ade80">${approvals.approval_rate_pct || 92}%</div>
            <div style="color:var(--text-muted);font-size:12px">${approvals.approved || 0} approved / ${approvals.rejected || 0} rejected</div>
          </div>
          <div class="score-bar"><div class="score-fill" style="width:${approvals.approval_rate_pct || 92}%"></div></div>
        </div>
      </div>
    `;
  } catch (err) {
    container.innerHTML = `<div style="color:#f87171;padding:24px">${escapeHtml(err.message)}</div>`;
  }
}

async function loadUtilizationTab() {
  const container = document.getElementById('analytics-utilization-table-container');
  if (!container) return;
  container.innerHTML = `<div style="text-align:center;padding:24px"><div class="loader-ring"></div></div>`;

  try {
    const data = await CAMPUSOPS_API.getUtilization(30);
    const resources = data.resources || [];
    const idles = data.idle_resources || [];

    container.innerHTML = `
      <table style="width:100%;border-collapse:collapse;font-size:13px;margin-bottom:16px">
        <thead><tr style="border-bottom:1px solid rgba(255,255,255,0.1)">
          <th style="padding:8px;text-align:left;color:var(--text-muted)">Resource</th>
          <th style="padding:8px;text-align:left;color:var(--text-muted)">Type</th>
          <th style="padding:8px;text-align:right;color:var(--text-muted)">Booked Hours</th>
          <th style="padding:8px;text-align:right;color:var(--text-muted)">Available Hours</th>
          <th style="padding:8px;text-align:right;color:var(--text-muted)">Utilization %</th>
        </tr></thead>
        <tbody>
          ${resources.map(r => `
            <tr style="border-bottom:1px solid rgba(255,255,255,0.04)">
              <td style="padding:8px;font-weight:600">${escapeHtml(r.resource_name)}</td>
              <td style="padding:8px;color:var(--text-muted)">${escapeHtml(r.type || 'LAB')}</td>
              <td style="padding:8px;text-align:right">${r.booked_hours || 0}h</td>
              <td style="padding:8px;text-align:right">${r.available_hours || 240}h</td>
              <td style="padding:8px;text-align:right;font-weight:700;color:${r.utilization_pct > 50 ? '#4ade80' : r.utilization_pct > 20 ? '#fbbf24' : '#f87171'}">${r.utilization_pct}%</td>
            </tr>
          `).join('')}
        </tbody>
      </table>

      ${idles.length ? `
        <div style="background:rgba(239,68,68,0.06);border:1px solid rgba(239,68,68,0.2);border-radius:10px;padding:12px">
          <div style="font-weight:600;color:#f87171;font-size:12px;margin-bottom:4px">⚠️ Low-Utilization / Idle Resources (&lt; 10%):</div>
          <div style="font-size:12px;color:var(--text-muted)">${idles.map(i => escapeHtml(i.resource_name)).join(', ')}</div>
        </div>
      ` : ''}
    `;
  } catch (err) {
    container.innerHTML = `<div style="color:#f87171">${escapeHtml(err.message)}</div>`;
  }
}

async function loadHeatmapTab() {
  const container = document.getElementById('analytics-heatmap-container');
  if (!container) return;
  container.innerHTML = `<div style="text-align:center;padding:24px"><div class="loader-ring"></div></div>`;

  try {
    const data = await CAMPUSOPS_API.getPeakHeatmap();
    const days = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'];
    const hours = [8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20];
    const matrix = data.matrix || {};

    let html = `
      <table class="heatmap-grid-table">
        <thead>
          <tr>
            <th>Day / Hour</th>
            ${hours.map(h => `<th>${h}:00</th>`).join('')}
          </tr>
        </thead>
        <tbody>
    `;

    days.forEach((day, dIdx) => {
      html += `<tr><td style="font-weight:600;padding:6px 8px;text-align:left">${day}</td>`;
      hours.forEach(h => {
        const count = matrix[`${dIdx}_${h}`] || 0;
        const opacity = Math.min(count * 0.2 + 0.08, 0.95);
        const bg = `rgba(251, 191, 36, ${opacity})`;
        html += `
          <td>
            <div class="heatmap-cell" style="background:${bg}" title="${day} at ${h}:00 — ${count} bookings">
              <span style="font-size:10px;line-height:28px;color:${opacity > 0.4 ? '#000' : '#fbbf24'};font-weight:600">${count ? count : ''}</span>
            </div>
          </td>
        `;
      });
      html += `</tr>`;
    });

    html += `</tbody></table>`;
    container.innerHTML = html;
  } catch (err) {
    container.innerHTML = `<div style="color:#f87171">${escapeHtml(err.message)}</div>`;
  }
}

async function loadSlaTrackerTab() {
  const container = document.getElementById('analytics-sla-container');
  if (!container) return;
  container.innerHTML = `<div style="text-align:center;padding:24px"><div class="loader-ring"></div></div>`;

  try {
    const data = await CAMPUSOPS_API.getSlaTracker();
    const openTickets = data.open_tickets || [];
    const stageAvgs = data.stage_averages || { warden: 3.2, office: 5.4, worker: 8.6 };

    container.innerHTML = `
      <div style="display:grid;grid-template-columns:1fr 1fr 1fr;gap:12px;margin-bottom:16px">
        <div class="stat-mini"><div class="stat-mini-val" style="color:#f87171">${data.breached_count || 0}</div><div class="stat-mini-lbl">Active Breaches</div></div>
        <div class="stat-mini"><div class="stat-mini-val" style="color:#38bdf8">${data.warning_count || 0}</div><div class="stat-mini-lbl">SLA Warnings</div></div>
        <div class="stat-mini"><div class="stat-mini-val" style="color:#4ade80">${stageAvgs.worker || 8.6}h</div><div class="stat-mini-lbl">Avg Worker Repair Time</div></div>
      </div>

      <div style="font-weight:600;font-size:13px;margin-bottom:8px">Open Tickets Ranked by Remaining SLA Time:</div>
      <table style="width:100%;border-collapse:collapse;font-size:12px">
        <thead><tr style="border-bottom:1px solid rgba(255,255,255,0.1)">
          <th style="padding:6px;text-align:left;color:var(--text-muted)">Ticket #</th>
          <th style="padding:6px;text-align:left;color:var(--text-muted)">Category</th>
          <th style="padding:6px;text-align:left;color:var(--text-muted)">Priority</th>
          <th style="padding:6px;text-align:left;color:var(--text-muted)">Status</th>
          <th style="padding:6px;text-align:right;color:var(--text-muted)">SLA Status</th>
        </tr></thead>
        <tbody>
          ${openTickets.map(t => `
            <tr style="border-bottom:1px solid rgba(255,255,255,0.04);cursor:pointer" onclick="showComplaintDetail(${t.id})">
              <td style="padding:6px"><code>${escapeHtml(t.ticket_no)}</code></td>
              <td style="padding:6px">${escapeHtml(t.category_name || 'General')}</td>
              <td style="padding:6px">${t.priority}</td>
              <td style="padding:6px">${statusBadge(t.status)}</td>
              <td style="padding:6px;text-align:right;font-weight:600;color:${t.sla_breached ? '#ef4444' : '#4ade80'}">
                ${t.sla_breached ? '🚨 OVERDUE' : (t.remaining_hours ? `${t.remaining_hours}h left` : 'On track')}
              </td>
            </tr>
          `).join('') || '<tr><td colspan="5" style="text-align:center;padding:12px;color:var(--text-muted)">No open tickets</td></tr>'}
        </tbody>
      </table>
    `;
  } catch (err) {
    container.innerHTML = `<div style="color:#f87171">${escapeHtml(err.message)}</div>`;
  }
}

function downloadUtilizationCsv() {
  window.open(CAMPUSOPS_API.getUtilizationCsvUrl(), '_blank');
}
function downloadHeatmapCsv() {
  window.open(CAMPUSOPS_API.getHeatmapCsvUrl(), '_blank');
}
function downloadSlaCsv() {
  window.open(CAMPUSOPS_API.getSlaCsvUrl(), '_blank');
}

// ── 4. NOTIFICATIONS CENTRE (Module 4) ──────────────────── //
let _currentNotifFilter = 'all';

function initNotificationsWorkspace() {
  loadNotificationsList();
}

function filterNotifications(filter) {
  _currentNotifFilter = filter;
  ['all', 'unread', 'escalations'].forEach(f => {
    const btn = document.getElementById(`notif-tab-${f}`);
    if (btn) btn.classList.toggle('active', f === filter);
  });
  loadNotificationsList();
}

async function loadNotificationsList() {
  const container = document.getElementById('notifications-list');
  if (!container) return;
  container.innerHTML = `<div style="text-align:center;padding:24px"><div class="loader-ring"></div></div>`;

  try {
    const notifs = await CAMPUSOPS_API.getNotifications({ filter: _currentNotifFilter });
    if (!notifs.length) {
      container.innerHTML = `<div style="color:var(--text-muted);text-align:center;padding:30px">All caught up! No notifications in this view.</div>`;
      return;
    }

    container.innerHTML = notifs.map(n => `
      <div style="background:rgba(255,255,255,${n.is_read ? '0.02' : '0.06'});border-radius:10px;padding:12px 14px;margin-bottom:8px;border-left:4px solid ${n.type === 'ESCALATION' ? '#ef4444' : n.is_read ? '#444' : '#38bdf8'};display:flex;justify-content:space-between;align-items:center">
        <div style="cursor:pointer;flex:1" onclick="handleNotificationClick('${n.link || ''}', ${n.id})">
          <div style="font-weight:600;font-size:13px;color:${n.is_read ? 'rgba(255,255,255,0.7)' : '#fff'}">${escapeHtml(n.title || 'Notification')}</div>
          <div style="font-size:12px;color:rgba(255,255,255,0.85);margin-top:2px">${escapeHtml(n.message)}</div>
          <div style="font-size:10px;color:var(--text-muted);margin-top:4px">${timeAgo(n.created_at)}</div>
        </div>
        <div style="display:flex;gap:6px">
          ${!n.is_read ? `
            <button class="run-btn outline" onclick="markSingleNotifRead(${n.id})" style="padding:3px 8px;font-size:11px">Mark Read</button>
          ` : ''}
          <button class="run-btn outline" onclick="deleteSingleNotif(${n.id})" style="padding:3px 6px;font-size:11px;color:#f87171;border-color:#f8717133">✕</button>
        </div>
      </div>
    `).join('');
  } catch (err) {
    container.innerHTML = `<div style="color:#f87171">${escapeHtml(err.message)}</div>`;
  }
}

async function markSingleNotifRead(id) {
  try {
    await CAMPUSOPS_API.markNotificationRead(id);
    loadNotificationsList();
    loadNotificationBadge();
  } catch (err) { showToast(err.message, 'error'); }
}

async function deleteSingleNotif(id) {
  try {
    await CAMPUSOPS_API.deleteNotification(id);
    loadNotificationsList();
    loadNotificationBadge();
  } catch (err) { showToast(err.message, 'error'); }
}

async function markAllNotificationsRead() {
  try {
    await CAMPUSOPS_API.markAllNotificationsRead();
    showToast('All notifications marked as read', 'success');
    loadNotificationsList();
    loadNotificationBadge();
  } catch (err) { showToast(err.message, 'error'); }
}

// ── 5. ACADLOOP SRM SYNC MODULE (Module 5) ───────────────── //
let _parsedImportData = null;

function initAcadLoopWorkspace() {
  checkAcadLoopStatus();
  ensureAcadLoopCaptcha();
  loadAcadLoopProfile();
  loadAcadLoopAttendance();
  loadAcadLoopMarks();
  loadAcadLoopTimetable();
}

async function checkAcadLoopStatus() {
  try {
    const st = await CAMPUSOPS_API.getAcadLoopStatus();
    if (st && st.logged_in) {
      updateAcadLoopSessionBanner(st.profile || { name: 'SRM Student', regNo: 'Live Connected' });
    }
  } catch (_) {}
}

function switchAcadLoopTab(tab) {
  _currentTabState['acadloop'] = tab;
  ['sync', 'profile', 'attendance', 'marks', 'timetable'].forEach(t => {
    const btn = document.getElementById(`acadloop-tab-${t}`);
    const panel = document.getElementById(`acadloop-${t}-panel`);
    if (btn) btn.classList.toggle('active', t === tab);
    if (panel) panel.style.display = t === tab ? 'block' : 'none';
  });

  if (tab === 'sync') ensureAcadLoopCaptcha();
  if (tab === 'profile') loadAcadLoopProfile();
  if (tab === 'attendance') loadAcadLoopAttendance();
  if (tab === 'marks') loadAcadLoopMarks();
  if (tab === 'timetable') loadAcadLoopTimetable();
}

async function ensureAcadLoopCaptcha() {
  const imgEl = document.getElementById('acadloop-captcha-img');
  if (imgEl && (!imgEl.src || imgEl.style.display === 'none')) {
    await refreshAcadLoopCaptcha();
  }
}

async function refreshAcadLoopCaptcha() {
  const imgEl = document.getElementById('acadloop-captcha-img');
  const inputEl = document.getElementById('acadloop-live-captcha');
  const digestEl = document.getElementById('acadloop-live-cdigest');

  try {
    const data = await CAMPUSOPS_API.getAcadLoopCaptcha();
    if (data && data.captcha_image) {
      setAcadLoopCaptchaImage(data.captcha_image, data.cdigest || data.session);
      if (data.captcha_text_exposed && inputEl && !inputEl.value) {
        inputEl.value = data.captcha_text_exposed;
      }
    }
  } catch (err) {
    console.warn('Captcha load notice:', err.message);
  }
}

function setAcadLoopCaptchaImage(b64, cdigest) {
  const imgEl = document.getElementById('acadloop-captcha-img');
  const digestEl = document.getElementById('acadloop-live-cdigest');
  if (imgEl && b64) {
    imgEl.src = b64;
    imgEl.style.display = 'inline-block';
  }
  if (digestEl && cdigest) {
    digestEl.value = cdigest;
  }
}

function updateAcadLoopSessionBanner(profile) {
  const banner = document.getElementById('acadloop-live-session-status');
  const nameEl = document.getElementById('acadloop-session-student-name');
  const regEl = document.getElementById('acadloop-session-student-reg');
  if (banner && profile) {
    banner.style.display = 'block';
    if (nameEl) nameEl.textContent = profile.name || 'SRM Student';
    if (regEl) regEl.textContent = profile.regNo ? `(${profile.regNo})` : '';
  }
}

async function disconnectAcadLoopSession() {
  try {
    await CAMPUSOPS_API.logoutAcadLoop();
    const banner = document.getElementById('acadloop-live-session-status');
    if (banner) banner.style.display = 'none';
    showToast('SRM Student Portal session disconnected.', 'info');
    refreshAcadLoopCaptcha();
  } catch (err) {
    showToast(err.message, 'error');
  }
}

async function loadAcadLoopDemo() {
  try {
    showLoader('Connecting to SRM Academia live...');
    await CAMPUSOPS_API.syncAcadLoop('live');
    hideLoader();
    switchAcadLoopTab('attendance');
  } catch (err) {
    hideLoader();
    showToast('Please enter your SRM NetID and password to connect live: ' + err.message, 'error');
    switchAcadLoopTab('sync');
  }
}

async function handleAcadLoopImport() {
  const fileInput = document.getElementById('acadloop-import-file');
  const file = fileInput?.files[0];
  if (!file) {
    showToast('Please choose an Academia screenshot or PDF.', 'error');
    return;
  }

  const fd = new FormData();
  fd.append('file', file);

  try {
    showLoader('Analyzing document with AI Vision...');
    const res = await CAMPUSOPS_API.importAcadLoopScreenshot(fd);
    hideLoader();

    _parsedImportData = res.parsed_data;
    const previewContainer = document.getElementById('acadloop-import-preview');
    const previewBody = document.getElementById('acadloop-import-preview-body');

    if (previewContainer && previewBody) {
      previewContainer.style.display = 'block';
      const att = _parsedImportData.attendance || [];
      previewBody.innerHTML = `
        <div style="font-weight:600;margin-bottom:6px">Extracted ${att.length} courses:</div>
        ${att.map(c => `<div><b>${escapeHtml(c.course || c.code)}</b>: ${c.attended}/${c.conducted} (${c.percent}%)</div>`).join('')}
      `;
    }
    showToast('Document analyzed! Review and confirm.', 'success');
  } catch (err) {
    hideLoader();
    showToast('Import analysis failed: ' + err.message, 'error');
  }
}

async function confirmAcadLoopImport() {
  if (!_parsedImportData) return;
  try {
    showLoader('Saving verified snapshot...');
    await CAMPUSOPS_API.confirmAcadLoopImport(_parsedImportData);
    hideLoader();
    showToast('Snapshot saved to profile!', 'success');
    document.getElementById('acadloop-import-preview').style.display = 'none';
    switchAcadLoopTab('attendance');
  } catch (err) {
    hideLoader();
    showToast('Confirmation failed: ' + err.message, 'error');
  }
}

async function handleAcadLoopLiveSync() {
  const username = document.getElementById('acadloop-live-netid')?.value?.trim();
  const password = document.getElementById('acadloop-live-pwd')?.value;
  const captcha = document.getElementById('acadloop-live-captcha')?.value?.trim() || '';
  const cdigest = document.getElementById('acadloop-live-cdigest')?.value || '';

  if (!username || !password) {
    showToast('Please enter your SRM NetID and password', 'error');
    return;
  }

  try {
    showLoader('Connecting to SRM Student Portal (sp.srmist.edu.in) live...');
    const res = await CAMPUSOPS_API.syncAcadLoop('live', { username, password, captcha, cdigest });
    hideLoader();

    const studentName = res.profile?.name || username;
    showToast(`✓ Logged in as ${studentName}! Real SRM academic records loaded.`, 'success');

    if (res.profile) {
      updateAcadLoopSessionBanner(res.profile);
    }

    switchAcadLoopTab('profile');
  } catch (err) {
    hideLoader();
    let msg = err.message;
    try {
      const errObj = JSON.parse(err.message);
      if (errObj.message) msg = errObj.message;
      if (errObj.captcha_image) {
        setAcadLoopCaptchaImage(errObj.captcha_image, errObj.cdigest);
      }
    } catch (_) {}

    showToast('SRM Login Error: ' + msg, 'error');
    refreshAcadLoopCaptcha();
  }
}

async function deleteAcadLoopData() {
  if (!confirm('Are you sure you want to clear your synced Academia data? This action cannot be undone.')) return;
  try {
    await CAMPUSOPS_API.deleteAcadLoopData();
    showToast('All synced Academia data cleared.', 'info');
    const banner = document.getElementById('acadloop-live-session-status');
    if (banner) banner.style.display = 'none';
    loadAcadLoopProfile();
    loadAcadLoopAttendance();
    loadAcadLoopMarks();
    loadAcadLoopTimetable();
  } catch (err) { showToast(err.message, 'error'); }
}

async function loadAcadLoopProfile() {
  const container = document.getElementById('acadloop-profile-container');
  if (!container) return;
  container.innerHTML = `<div style="text-align:center;padding:24px"><div class="loader-ring"></div></div>`;

  try {
    const p = await CAMPUSOPS_API.getAcadLoopProfile();
    if (!p || (!p.name && !p.regNo)) {
      container.innerHTML = `
        <div style="text-align:center;color:var(--text-muted);padding:30px">
          No active SRM Student Portal session.<br>
          <button class="run-btn" onclick="switchAcadLoopTab('sync')" style="margin-top:12px;background:#fbbf24;color:#0a1205;font-weight:600">
            🔐 Connect Live with SRM NetID &amp; Password
          </button>
        </div>
      `;
      return;
    }

    container.innerHTML = `
      <div style="background:rgba(255,255,255,0.03);border:1px solid rgba(255,255,255,0.08);border-radius:12px;padding:20px;margin-bottom:16px">
        <div style="display:flex;align-items:center;gap:16px;margin-bottom:16px">
          <div style="width:52px;height:52px;border-radius:50%;background:#818cf822;border:2px solid #818cf8;display:flex;align-items:center;justify-content:center;font-size:24px">
            🎓
          </div>
          <div style="flex:1">
            <h3 style="margin:0;font-size:18px;font-weight:700">${escapeHtml(p.name || 'SRM Student')}</h3>
            <div style="font-size:13px;color:#818cf8;font-weight:600;margin-top:2px">${escapeHtml(p.regNo || '')}</div>
          </div>
          <span style="font-size:11px;background:#4ade8022;border:1px solid #4ade8055;color:#4ade80;padding:4px 10px;border-radius:20px;font-weight:600">
            ● LIVE SRM PORTAL VERIFIED
          </span>
        </div>

        <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));gap:12px;font-size:12px">
          <div style="background:rgba(0,0,0,0.3);padding:10px 12px;border-radius:8px">
            <div style="color:var(--text-muted);margin-bottom:2px">Programme / Degree</div>
            <div style="font-weight:600">${escapeHtml(p.program || 'B.Tech')}</div>
          </div>
          <div style="background:rgba(0,0,0,0.3);padding:10px 12px;border-radius:8px">
            <div style="color:var(--text-muted);margin-bottom:2px">Department</div>
            <div style="font-weight:600">${escapeHtml(p.dept || 'Engineering')}</div>
          </div>
          <div style="background:rgba(0,0,0,0.3);padding:10px 12px;border-radius:8px">
            <div style="color:var(--text-muted);margin-bottom:2px">Semester &amp; Batch</div>
            <div style="font-weight:600">Sem ${escapeHtml(p.semester || '—')} · Batch ${escapeHtml(p.batch || '—')}</div>
          </div>
          <div style="background:rgba(0,0,0,0.3);padding:10px 12px;border-radius:8px">
            <div style="color:var(--text-muted);margin-bottom:2px">Official SRM Email</div>
            <div style="font-weight:600">${escapeHtml(p.email || '—')}</div>
          </div>
        </div>

        <div style="margin-top:16px;display:flex;gap:10px;flex-wrap:wrap">
          <button class="run-btn" onclick="switchAcadLoopTab('attendance')" style="background:#818cf8;color:#fff;font-size:12px;font-weight:600">View Attendance &amp; Bunk Planner →</button>
          <button class="run-btn outline" onclick="switchAcadLoopTab('marks')" style="font-size:12px">View Internal Marks</button>
          <button class="run-btn outline" onclick="switchAcadLoopTab('timetable')" style="font-size:12px">View Timetable</button>
        </div>
      </div>
    `;

    updateAcadLoopSessionBanner(p);
  } catch (err) {
    container.innerHTML = `
      <div style="text-align:center;color:var(--text-muted);padding:30px">
        No active SRM Student Portal session.<br>
        <button class="run-btn" onclick="switchAcadLoopTab('sync')" style="margin-top:12px;background:#fbbf24;color:#0a1205;font-weight:600">
          🔐 Connect Live with SRM NetID &amp; Password
        </button>
      </div>
    `;
  }
}

async function loadAcadLoopAttendance() {
  const container = document.getElementById('acadloop-attendance-container');
  if (!container) return;
  container.innerHTML = `<div style="text-align:center;padding:24px"><div class="loader-ring"></div></div>`;

  try {
    const raw = await CAMPUSOPS_API.getAcadLoopAttendance();
    const items = Array.isArray(raw) ? raw : (raw.courses || raw.attendance || []);
    if (!items.length) {
      container.innerHTML = `
        <div style="text-align:center;color:var(--text-muted);padding:30px">
          No live SRM attendance records loaded.<br>
          <button class="run-btn" onclick="switchAcadLoopTab('sync')" style="margin-top:12px;background:#fbbf24;color:#0a1205;font-weight:600">
            🔐 Connect Live to SRM Student Portal
          </button>
        </div>
      `;
      return;
    }

    container.innerHTML = `
      <div style="margin-bottom:16px">
        <h3 style="margin:0 0 6px;font-size:16px">Attendance &amp; Exact Bunk Calculator (≥75% Requirement)</h3>
        <p style="font-size:12px;color:var(--text-muted);margin:0">SRM mandates 75% attendance to qualify for End-Semester Examinations.</p>
      </div>

      <table style="width:100%;border-collapse:collapse;font-size:13px;margin-bottom:20px">
        <thead><tr style="border-bottom:1px solid rgba(255,255,255,0.1)">
          <th style="padding:8px;text-align:left;color:var(--text-muted)">Course</th>
          <th style="padding:8px;text-align:center;color:var(--text-muted)">Attended / Total</th>
          <th style="padding:8px;text-align:right;color:var(--text-muted)">Percentage</th>
          <th style="padding:8px;text-align:center;color:var(--text-muted)">Bunk Advice</th>
        </tr></thead>
        <tbody>
          ${items.map(c => {
            const pct = c.percent;
            const isSafe = pct >= 75;
            const isWarning = pct >= 65 && pct < 75;
            const pillClass = isSafe ? 'bunk-status-safe' : isWarning ? 'bunk-status-warning' : 'bunk-status-critical';
            const adviceTxt = isSafe
              ? `You can skip <b>${c.bunkable || 0}</b> more class(es)`
              : `Attend next <b>${c.needed || 0}</b> class(es) to reach 75%`;

            return `
              <tr style="border-bottom:1px solid rgba(255,255,255,0.04)">
                <td style="padding:10px 8px">
                  <div style="font-weight:600">${escapeHtml(c.course || c.title || 'Course')}</div>
                  <div style="font-size:11px;color:var(--text-muted)"><code>${escapeHtml(c.code || c.course_code || '')}</code> ${c.category ? '· ' + escapeHtml(c.category) : ''}</div>
                </td>
                <td style="padding:10px 8px;text-align:center">${c.attended} / ${c.conducted}</td>
                <td style="padding:10px 8px;text-align:right;font-weight:700;font-size:14px;color:${isSafe ? '#4ade80' : isWarning ? '#fbbf24' : '#f87171'}">${pct}%</td>
                <td style="padding:10px 8px;text-align:center">
                  <span class="bunk-advice-pill ${pillClass}">${adviceTxt}</span>
                </td>
              </tr>
            `;
          }).join('')}
        </tbody>
      </table>

      <!-- Interactive Bunk Calculator Simulator -->
      <div style="background:rgba(129,140,248,0.06);border:1px solid rgba(129,140,248,0.25);border-radius:12px;padding:16px">
        <h4 style="margin:0 0 8px;font-size:14px;color:#818cf8">🧮 Interactive Class Skip / Attend Simulator</h4>
        <p style="font-size:12px;color:var(--text-muted);margin:0 0 12px">Simulate skipping or attending future classes for <b>${escapeHtml(items[0]?.course || items[0]?.title || 'First Course')}</b>:</p>
        <div style="display:flex;align-items:center;gap:12px">
          <input type="range" id="bunk-sim-slider" min="-10" max="15" value="0" style="flex:1" oninput="updateBunkSimulation(${items[0]?.attended || 0}, ${items[0]?.conducted || 0})">
          <span id="bunk-sim-val" style="font-size:13px;font-weight:700;min-width:140px;text-align:right">0 classes</span>
        </div>
        <div id="bunk-sim-result" style="margin-top:8px;font-size:13px;font-weight:600;color:#818cf8">Projected: ${items[0]?.percent || 0}%</div>
      </div>
    `;
  } catch (err) {
    container.innerHTML = `<div style="color:#f87171">${escapeHtml(err.message)}</div>`;
  }
}

function updateBunkSimulation(baseAttended, baseConducted) {
  const slider = document.getElementById('bunk-sim-slider');
  const label = document.getElementById('bunk-sim-val');
  const res = document.getElementById('bunk-sim-result');
  if (!slider || !label || !res) return;

  const val = parseInt(slider.value);
  if (val > 0) {
    label.textContent = `+${val} classes attended`;
    const newAtt = baseAttended + val;
    const newCond = baseConducted + val;
    const newPct = Math.round((newAtt / newCond) * 1000) / 10;
    res.textContent = `Projected: ${newPct}% (${newPct >= 75 ? 'Safe ✓' : 'Below 75% ⚠️'})`;
    res.style.color = newPct >= 75 ? '#4ade80' : '#fbbf24';
  } else if (val < 0) {
    const skipped = Math.abs(val);
    label.textContent = `-${skipped} classes skipped`;
    const newCond = baseConducted + skipped;
    const newPct = Math.round((baseAttended / newCond) * 1000) / 10;
    res.textContent = `Projected: ${newPct}% (${newPct >= 75 ? 'Safe ✓' : 'Below 75% 🚨'})`;
    res.style.color = newPct >= 75 ? '#4ade80' : '#f87171';
  } else {
    label.textContent = '0 classes';
    const curPct = baseConducted > 0 ? Math.round((baseAttended / baseConducted) * 1000) / 10 : 0;
    res.textContent = `Projected: ${curPct}%`;
    res.style.color = '#818cf8';
  }
}

async function loadAcadLoopMarks() {
  const container = document.getElementById('acadloop-marks-container');
  if (!container) return;
  try {
    const raw = await CAMPUSOPS_API.getAcadLoopMarks();
    const marks = Array.isArray(raw) ? raw : (raw.marks || []);
    if (!marks.length) {
      container.innerHTML = `<div style="text-align:center;color:var(--text-muted);padding:24px">No internal assessment marks loaded from SRM yet.</div>`;
      return;
    }

    container.innerHTML = marks.map(m => `
      <div style="background:rgba(255,255,255,0.03);border:1px solid rgba(255,255,255,0.08);border-radius:10px;padding:14px;margin-bottom:12px">
        <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:8px">
          <div>
            <div style="font-weight:600;font-size:14px">${escapeHtml(m.course || m.title || 'Course')}</div>
            <div style="font-size:11px;color:var(--text-muted)"><code>${escapeHtml(m.code || m.courseCode || '')}</code> ${m.type ? '· ' + escapeHtml(m.type) : ''}</div>
          </div>
          <div style="font-size:16px;font-weight:700;color:#818cf8">${m.total != null ? m.total + '/' + (m.max_total || 100) : 'In Progress'}</div>
        </div>
        <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(140px,1fr));gap:8px">
          ${(m.tests || m.assessments || []).map(t => `
            <div style="background:rgba(0,0,0,0.3);padding:8px;border-radius:6px;text-align:center">
              <div style="font-size:10px;color:var(--text-muted)">${escapeHtml(t.name || t.title || 'Assessment')}</div>
              <div style="font-size:14px;font-weight:700;margin-top:2px">${t.scored != null ? t.scored : (t.marks != null ? t.marks : '-')} / ${t.max != null ? t.max : (t.total != null ? t.total : '-')}</div>
            </div>
          `).join('')}
        </div>
      </div>
    `).join('');
  } catch (err) {
    container.innerHTML = `<div style="color:#f87171">${escapeHtml(err.message)}</div>`;
  }
}

async function loadAcadLoopTimetable() {
  const container = document.getElementById('acadloop-timetable-container');
  if (!container) return;
  try {
    const raw = await CAMPUSOPS_API.getAcadLoopTimetable();
    const tt = Array.isArray(raw) ? raw : (raw.timetable || []);
    if (!tt.length) {
      container.innerHTML = `<div style="text-align:center;color:var(--text-muted);padding:24px">No timetable schedule loaded from SRM yet.</div>`;
      return;
    }

    const first = tt[0];
    const firstDay = first?.day ? (first.day.toString().startsWith('Day') ? first.day : `Day ${first.day}`) : '';

    container.innerHTML = `
      <div style="background:rgba(129,140,248,0.1);border:1px solid rgba(129,140,248,0.3);border-radius:10px;padding:12px;margin-bottom:14px">
        <div style="font-size:11px;font-weight:700;color:#818cf8">📍 UPCOMING NEXT CLASS</div>
        <div style="font-size:14px;font-weight:600;margin-top:2px">${escapeHtml(first?.course || first?.slot || 'Class')} ${firstDay ? '· ' + escapeHtml(firstDay) : ''}</div>
        <div style="font-size:11px;color:var(--text-muted)">${escapeHtml(first?.faculty || 'Faculty TBA')} · Room ${escapeHtml(first?.room || 'TBA')} ${first?.time ? '· ' + escapeHtml(first.time) : ''}</div>
      </div>

      <table style="width:100%;border-collapse:collapse;font-size:12px">
        <thead><tr style="border-bottom:1px solid rgba(255,255,255,0.1)">
          <th style="padding:6px;text-align:left;color:var(--text-muted)">Day / Slot</th>
          <th style="padding:6px;text-align:left;color:var(--text-muted)">Course</th>
          <th style="padding:6px;text-align:left;color:var(--text-muted)">Time</th>
          <th style="padding:6px;text-align:left;color:var(--text-muted)">Room / Faculty</th>
        </tr></thead>
        <tbody>
          ${tt.map(s => {
            const dayLabel = s.day ? (s.day.toString().startsWith('Day') ? s.day : `Day ${s.day}`) : '';
            return `
              <tr style="border-bottom:1px solid rgba(255,255,255,0.04)">
                <td style="padding:6px;font-weight:600">${escapeHtml(dayLabel)} ${s.slot ? `(Slot ${escapeHtml(s.slot)})` : ''}</td>
                <td style="padding:6px">${escapeHtml(s.course || s.slot || '')}</td>
                <td style="padding:6px;color:var(--text-muted)">${escapeHtml(s.time || '—')}</td>
                <td style="padding:6px">${escapeHtml(s.room || 'TBA')} ${s.faculty && s.faculty !== 'TBA' ? '· ' + escapeHtml(s.faculty) : ''}</td>
              </tr>
            `;
          }).join('')}
        </tbody>
      </table>
    `;
  } catch (err) {
    container.innerHTML = `<div style="color:#f87171">${escapeHtml(err.message)}</div>`;
  }
}

// ── 6. ADMIN & USER MANAGEMENT MODULE (Module 6) ─────────── //
function initAdminWorkspace() {
  loadAdminUsers();
  loadAdminRolesMatrix();
  loadAdminBlocks();
  loadAdminCategories();
  loadAdminSlaRules();
  loadAdminWorkers();
  loadAdminAudit();
}

function switchAdminTab(tab) {
  _currentTabState['admin'] = tab;
  ['users', 'roles', 'blocks', 'categories', 'sla', 'workers', 'audit'].forEach(t => {
    const btn = document.getElementById(`admin-tab-${t}`);
    const panel = document.getElementById(`admin-${t}-panel`);
    if (btn) btn.classList.toggle('active', t === tab);
    if (panel) panel.style.display = t === tab ? 'block' : 'none';
  });

  if (tab === 'users') loadAdminUsers();
  if (tab === 'roles') loadAdminRolesMatrix();
  if (tab === 'blocks') loadAdminBlocks();
  if (tab === 'categories') loadAdminCategories();
  if (tab === 'sla') loadAdminSlaRules();
  if (tab === 'workers') loadAdminWorkers();
  if (tab === 'audit') loadAdminAudit();
}

async function loadAdminUsers() {
  const tbody = document.getElementById('admin-users-body');
  if (!tbody) return;
  tbody.innerHTML = `<tr><td colspan="6" style="text-align:center;padding:24px"><div class="loader-ring"></div></td></tr>`;

  try {
    const roleVal = document.getElementById('admin-role-filter')?.value;
    const role = roleVal && roleVal !== 'ALL' ? roleVal : null;
    const users = await CAMPUSOPS_API.getUsers(role);

    tbody.innerHTML = users.map(u => `
      <tr style="border-bottom:1px solid rgba(255,255,255,0.04)">
        <td style="padding:8px;font-weight:600">${escapeHtml(u.name)}</td>
        <td style="padding:8px;color:var(--text-muted)">${escapeHtml(u.email)}</td>
        <td style="padding:8px">${statusBadge(u.role)}</td>
        <td style="padding:8px;color:var(--text-muted)">${escapeHtml(u.department || (u.block_id ? `Block ID ${u.block_id}` : 'General'))}</td>
        <td style="padding:8px">
          <span style="font-size:11px;font-weight:600;color:${u.is_active ? '#4ade80' : '#f87171'}">${u.is_active ? 'Active' : 'Inactive'}</span>
        </td>
        <td style="padding:8px">
          <button class="run-btn outline" onclick="toggleUserActive(${u.id}, ${!u.is_active})" style="padding:2px 8px;font-size:11px">
            ${u.is_active ? 'Deactivate' : 'Activate'}
          </button>
        </td>
      </tr>
    `).join('');
  } catch (err) {
    tbody.innerHTML = `<tr><td colspan="6" style="color:#f87171">${escapeHtml(err.message)}</td></tr>`;
  }
}

async function toggleUserActive(userId, newActive) {
  try {
    await CAMPUSOPS_API.updateUser(userId, { is_active: newActive });
    showToast(`User ${newActive ? 'activated' : 'deactivated'}.`, 'success');
    loadAdminUsers();
  } catch (err) { showToast(err.message, 'error'); }
}

async function handleAdminBulkImport(e) {
  const file = e.target.files[0];
  if (!file) return;
  const fd = new FormData();
  fd.append('file', file);

  try {
    showLoader('Importing users from CSV...');
    const res = await CAMPUSOPS_API.bulkImportUsers(fd);
    hideLoader();
    showToast(`Bulk import complete: ${res.created || 0} users created.`, 'success');
    loadAdminUsers();
  } catch (err) {
    hideLoader();
    showToast('Import failed: ' + err.message, 'error');
  }
}

async function loadAdminRolesMatrix() {
  const container = document.getElementById('admin-roles-container');
  if (!container) return;
  try {
    const matrix = await CAMPUSOPS_API.getRolesMatrix();
    container.innerHTML = `
      <table style="width:100%;border-collapse:collapse;font-size:12px">
        <thead><tr style="border-bottom:1px solid rgba(255,255,255,0.1)">
          <th style="padding:8px;text-align:left;color:var(--text-muted)">Role</th>
          <th style="padding:8px;text-align:left;color:var(--text-muted)">Description &amp; Capabilities</th>
        </tr></thead>
        <tbody>
          ${Object.entries(matrix).map(([r, caps]) => `
            <tr style="border-bottom:1px solid rgba(255,255,255,0.04)">
              <td style="padding:8px">${statusBadge(r)}</td>
              <td style="padding:8px;color:rgba(255,255,255,0.85)">${Array.isArray(caps) ? caps.join(', ') : escapeHtml(caps)}</td>
            </tr>
          `).join('')}
        </tbody>
      </table>
    `;
  } catch (_) {}
}

async function loadAdminBlocks() {
  const container = document.getElementById('admin-blocks-container');
  if (!container) return;
  try {
    const blocks = await CAMPUSOPS_API.getBlocks();
    container.innerHTML = `
      <table style="width:100%;border-collapse:collapse;font-size:13px">
        <thead><tr style="border-bottom:1px solid rgba(255,255,255,0.1)">
          <th style="padding:8px;text-align:left;color:var(--text-muted)">Block Name</th>
          <th style="padding:8px;text-align:left;color:var(--text-muted)">Assigned Warden ID</th>
        </tr></thead>
        <tbody>
          ${blocks.map(b => `
            <tr style="border-bottom:1px solid rgba(255,255,255,0.04)">
              <td style="padding:8px;font-weight:600">${escapeHtml(b.name)}</td>
              <td style="padding:8px;color:var(--text-muted)">${b.warden_id ? `Warden ID #${b.warden_id}` : 'Unassigned'}</td>
            </tr>
          `).join('')}
        </tbody>
      </table>
    `;
  } catch (_) {}
}

async function loadAdminCategories() {
  const container = document.getElementById('admin-categories-container');
  if (!container) return;
  try {
    const cats = await CAMPUSOPS_API.getCategories();
    container.innerHTML = `
      <table style="width:100%;border-collapse:collapse;font-size:13px">
        <thead><tr style="border-bottom:1px solid rgba(255,255,255,0.1)">
          <th style="padding:8px;text-align:left;color:var(--text-muted)">Category Name</th>
          <th style="padding:8px;text-align:left;color:var(--text-muted)">Default Priority</th>
          <th style="padding:8px;text-align:right;color:var(--text-muted)">Default SLA Hours</th>
        </tr></thead>
        <tbody>
          ${cats.map(c => `
            <tr style="border-bottom:1px solid rgba(255,255,255,0.04)">
              <td style="padding:8px;font-weight:600">${escapeHtml(c.name)}</td>
              <td style="padding:8px">${c.default_priority}</td>
              <td style="padding:8px;text-align:right">${c.sla_hours || 24}h</td>
            </tr>
          `).join('')}
        </tbody>
      </table>
    `;
  } catch (_) {}
}

async function loadAdminSlaRules() {
  const container = document.getElementById('admin-sla-container');
  if (!container) return;
  try {
    const rules = await CAMPUSOPS_API.getSlaRules();
    container.innerHTML = `
      <table style="width:100%;border-collapse:collapse;font-size:12px">
        <thead><tr style="border-bottom:1px solid rgba(255,255,255,0.1)">
          <th style="padding:6px;text-align:left;color:var(--text-muted)">Category</th>
          <th style="padding:6px;text-align:left;color:var(--text-muted)">Priority</th>
          <th style="padding:6px;text-align:right;color:var(--text-muted)">Total Hours</th>
          <th style="padding:6px;text-align:right;color:var(--text-muted)">Warden Stage</th>
          <th style="padding:6px;text-align:right;color:var(--text-muted)">Office Stage</th>
          <th style="padding:6px;text-align:center;color:var(--text-muted)">Save</th>
        </tr></thead>
        <tbody>
          ${rules.map(r => `
            <tr style="border-bottom:1px solid rgba(255,255,255,0.04)">
              <td style="padding:6px">${escapeHtml(r.category_name || 'Category')}</td>
              <td style="padding:6px;font-weight:600">${r.priority}</td>
              <td style="padding:6px;text-align:right">
                <input type="number" id="sla-tot-${r.id}" value="${r.total_hours}" style="width:55px;padding:2px 4px;font-size:11px;background:#000;border:1px solid #444;color:#fff;text-align:right">
              </td>
              <td style="padding:6px;text-align:right">
                <input type="number" id="sla-warden-${r.id}" value="${r.warden_hours}" style="width:55px;padding:2px 4px;font-size:11px;background:#000;border:1px solid #444;color:#fff;text-align:right">
              </td>
              <td style="padding:6px;text-align:right">
                <input type="number" id="sla-office-${r.id}" value="${r.office_hours}" style="width:55px;padding:2px 4px;font-size:11px;background:#000;border:1px solid #444;color:#fff;text-align:right">
              </td>
              <td style="padding:6px;text-align:center">
                <button class="run-btn" onclick="saveSlaRule(${r.id})" style="padding:2px 8px;font-size:10px;background:#818cf8;color:#fff">Save</button>
              </td>
            </tr>
          `).join('')}
        </tbody>
      </table>
    `;
  } catch (_) {}
}

async function saveSlaRule(id) {
  const tot = parseFloat(document.getElementById(`sla-tot-${id}`)?.value);
  const war = parseFloat(document.getElementById(`sla-warden-${id}`)?.value);
  const off = parseFloat(document.getElementById(`sla-office-${id}`)?.value);
  try {
    await CAMPUSOPS_API.updateSlaRule(id, { total_hours: tot, warden_hours: war, office_hours: off });
    showToast('SLA rule updated! Applies to all new tickets.', 'success');
  } catch (err) { showToast(err.message, 'error'); }
}

async function loadAdminWorkers() {
  const container = document.getElementById('admin-workers-container');
  if (!container) return;
  try {
    const workers = await CAMPUSOPS_API.getWorkers();
    container.innerHTML = `
      <table style="width:100%;border-collapse:collapse;font-size:13px">
        <thead><tr style="border-bottom:1px solid rgba(255,255,255,0.1)">
          <th style="padding:8px;text-align:left;color:var(--text-muted)">Worker Name</th>
          <th style="padding:8px;text-align:left;color:var(--text-muted)">Skill / Department</th>
          <th style="padding:8px;text-align:center;color:var(--text-muted)">Duty Status</th>
          <th style="padding:8px;text-align:right;color:var(--text-muted)">Toggle Leave</th>
        </tr></thead>
        <tbody>
          ${workers.map(w => `
            <tr style="border-bottom:1px solid rgba(255,255,255,0.04)">
              <td style="padding:8px;font-weight:600">${escapeHtml(w.name)}</td>
              <td style="padding:8px;color:var(--text-muted)">${escapeHtml(w.skill || w.department || 'General')}</td>
              <td style="padding:8px;text-align:center">
                <span style="font-size:11px;font-weight:600;padding:2px 8px;border-radius:99px;background:${w.is_on_leave ? '#ef444422' : '#4ade8022'};color:${w.is_on_leave ? '#f87171' : '#4ade80'}">
                  ${w.is_on_leave ? '🔴 On Leave' : '🟢 On Duty'}
                </span>
              </td>
              <td style="padding:8px;text-align:right">
                <button class="run-btn outline" onclick="toggleWorkerLeave(${w.id}, ${!w.is_on_leave})" style="padding:3px 8px;font-size:11px">
                  ${w.is_on_leave ? 'Mark On Duty' : 'Mark On Leave'}
                </button>
              </td>
            </tr>
          `).join('')}
        </tbody>
      </table>
    `;
  } catch (_) {}
}

async function toggleWorkerLeave(workerId, newOnLeave) {
  try {
    await CAMPUSOPS_API.updateWorker(workerId, { is_on_leave: newOnLeave });
    showToast(`Worker marked ${newOnLeave ? 'on leave' : 'on duty'}. Availability updated immediately!`, 'success');
    loadAdminWorkers();
    await loadMeta();
  } catch (err) { showToast(err.message, 'error'); }
}

async function loadAdminAudit() {
  const container = document.getElementById('admin-audit-container');
  if (!container) return;
  try {
    const logs = await CAMPUSOPS_API.getAuditLogs();
    container.innerHTML = `
      <table style="width:100%;border-collapse:collapse;font-size:12px">
        <thead><tr style="border-bottom:1px solid rgba(255,255,255,0.1)">
          <th style="padding:6px;text-align:left;color:var(--text-muted)">Time</th>
          <th style="padding:6px;text-align:left;color:var(--text-muted)">Actor ID</th>
          <th style="padding:6px;text-align:left;color:var(--text-muted)">Action</th>
          <th style="padding:6px;text-align:left;color:var(--text-muted)">Entity</th>
        </tr></thead>
        <tbody>
          ${logs.map(l => `
            <tr style="border-bottom:1px solid rgba(255,255,255,0.04)">
              <td style="padding:6px;color:var(--text-muted)">${timeAgo(l.created_at)}</td>
              <td style="padding:6px">User #${l.actor_id}</td>
              <td style="padding:6px;font-weight:600">${escapeHtml(l.action)}</td>
              <td style="padding:6px">${escapeHtml(l.entity)} #${l.entity_id || ''}</td>
            </tr>
          `).join('') || '<tr><td colspan="4" style="text-align:center;padding:12px;color:var(--text-muted)">No audit logs recorded yet.</td></tr>'}
        </tbody>
      </table>
    `;
  } catch (_) {}
}

// ── 7. ACCOUNT & LOGIN WORKSPACE (Module 7) ──────────────── //
function initAccountWorkspace() {
  if (_currentUser) {
    const nameEl = document.getElementById('acc-name');
    const emailEl = document.getElementById('acc-email');
    const roleEl = document.getElementById('acc-role');
    const iconEl = document.getElementById('acc-avatar-icon');
    if (nameEl) nameEl.textContent = _currentUser.name || 'User';
    if (emailEl) emailEl.textContent = _currentUser.email || '';
    if (roleEl) roleEl.textContent = _currentUser.role || 'STUDENT';
    if (iconEl) iconEl.textContent = (_currentUser.name || 'U')[0].toUpperCase();
  }

  const logoutBtn = document.getElementById('acc-logout-btn');
  if (logoutBtn) {
    logoutBtn.onclick = async () => {
      try {
        await CAMPUSOPS_API.logout();
        _currentUser = null;
        closeWorkspace('ws-account');
        updateNavAvatar();
        updateCardLocks();
        showToast('Signed out successfully.', 'info');
        navigateToRoute('/', true);
      } catch (err) { showToast(err.message, 'error'); }
    };
  }

  // Demo Switcher buttons
  document.querySelectorAll('.demo-switch-btn').forEach(btn => {
    btn.onclick = async () => {
      const email = btn.dataset.email;
      const pass = btn.dataset.pass;
      try {
        showLoader('Switching persona...');
        _currentUser = await CAMPUSOPS_API.login(email, pass);
        hideLoader();
        updateNavAvatar();
        initAccountWorkspace();
        await loadMeta();
        updateCardLocks();
        loadNotificationBadge();
        showToast(`Switched persona to ${_currentUser.name} (${_currentUser.role})`, 'success');
        updateCardBadges();
      } catch (err) {
        hideLoader();
        showToast('Switch failed: ' + err.message, 'error');
      }
    };
  });
}

function showLoginModal(nextRoute = '/') {
  const existing = document.getElementById('ws-login');
  if (existing) { existing.dataset.state = 'visible'; return; }

  const div = document.createElement('div');
  div.className = 'ws-overlay';
  div.id = 'ws-login';
  div.dataset.state = 'visible';
  div.innerHTML = `
    <div class="ws-modal" style="max-width:440px">
      <div class="ws-modal-header">
        <div class="ws-title-row">
          <span class="ws-icon-emoji">🔐</span>
          <h2>Sign In to CampusOps</h2>
        </div>
        <button class="ws-close" onclick="document.getElementById('ws-login').remove()">✕</button>
      </div>
      <div class="ws-modal-body">
        <div class="ws-form">
          <div class="form-group"><label>Email</label>
            <input type="email" id="login-email" placeholder="admin@srmist.edu.in" value="admin@srmist.edu.in"></div>
          <div class="form-group"><label>Password</label>
            <input type="password" id="login-password" placeholder="••••••••" value="Admin@123"></div>
          <div id="login-error" style="color:#f87171;font-size:13px;margin-bottom:8px;display:none"></div>
          <button class="run-btn" id="login-btn" style="background:linear-gradient(135deg,#8fba4e,#4ade80);color:#0a1205;font-weight:700">🔐 Sign In</button>
          
          <div class="ws-section-title" style="margin-top:16px">Quick Demo Logins</div>
          <div style="display:grid;grid-template-columns:1fr 1fr;gap:6px">
            <button type="button" class="run-btn outline" onclick="document.getElementById('login-email').value='admin@srmist.edu.in';document.getElementById('login-password').value='Admin@123'" style="padding:6px;font-size:11px">👑 Super Admin</button>
            <button type="button" class="run-btn outline" onclick="document.getElementById('login-email').value='office@srmist.edu.in';document.getElementById('login-password').value='Office@123'" style="padding:6px;font-size:11px">🏢 Hostel Office</button>
            <button type="button" class="run-btn outline" onclick="document.getElementById('login-email').value='warden@srmist.edu.in';document.getElementById('login-password').value='Warden@123'" style="padding:6px;font-size:11px">🛡️ Warden (A)</button>
            <button type="button" class="run-btn outline" onclick="document.getElementById('login-email').value='worker@srmist.edu.in';document.getElementById('login-password').value='Worker@123'" style="padding:6px;font-size:11px">👷 Worker</button>
            <button type="button" class="run-btn outline" onclick="document.getElementById('login-email').value='student@srmist.edu.in';document.getElementById('login-password').value='Student@123'" style="padding:6px;font-size:11px">🎓 Student</button>
            <button type="button" class="run-btn outline" onclick="document.getElementById('login-email').value='faculty@srmist.edu.in';document.getElementById('login-password').value='Faculty@123'" style="padding:6px;font-size:11px">👨‍🏫 Faculty</button>
          </div>
        </div>
      </div>
    </div>
  `;
  document.body.appendChild(div);

  const submitLogin = async () => {
    const email = document.getElementById('login-email').value.trim();
    const password = document.getElementById('login-password').value;
    const errEl = document.getElementById('login-error');
    const btn = document.getElementById('login-btn');
    btn.textContent = 'Signing in...'; btn.disabled = true;
    errEl.style.display = 'none';

    try {
      _currentUser = await CAMPUSOPS_API.login(email, password);
      div.remove();
      updateNavAvatar();
      await loadMeta();
      updateCardLocks();
      loadNotificationBadge();
      initSSE();
      showToast(`Welcome, ${_currentUser.name}!`, 'success');
      navigateToRoute(nextRoute || '/', true);
    } catch (err) {
      errEl.textContent = err.message;
      errEl.style.display = 'block';
      btn.textContent = '🔐 Sign In'; btn.disabled = false;
    }
  };

  document.getElementById('login-btn').onclick = submitLogin;
  document.getElementById('login-password').onkeydown = e => {
    if (e.key === 'Enter') submitLogin();
  };
}

// ── General Utilities ───────────────────────────────────── //
function showToast(message, type = 'info') {
  const container = document.getElementById('toast-container');
  if (!container) return;
  const toast = document.createElement('div');
  toast.className = `toast ${type}`;
  toast.textContent = message;
  container.appendChild(toast);
  setTimeout(() => {
    toast.style.opacity = '0';
    toast.style.transform = 'translateX(20px)';
    toast.style.transition = 'all 0.3s ease';
    setTimeout(() => toast.remove(), 300);
  }, 4000);
}

function escapeHtml(str) {
  if (!str) return '';
  return String(str).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;');
}

function showLoader(msg = 'Processing...') {
  const el = document.getElementById('global-loader');
  const msgEl = document.getElementById('loader-msg');
  if (el) el.style.display = 'flex';
  if (msgEl) msgEl.textContent = msg;
}

function hideLoader() {
  const el = document.getElementById('global-loader');
  if (el) el.style.display = 'none';
}

function timeAgo(dateStr) {
  if (!dateStr) return '';
  try {
    const diff = (Date.now() - new Date(dateStr)) / 1000;
    if (diff < 60)   return 'just now';
    if (diff < 3600) return `${Math.floor(diff/60)}m ago`;
    if (diff < 86400)return `${Math.floor(diff/3600)}h ago`;
    return new Date(dateStr).toLocaleDateString([], { month:'short', day:'numeric' });
  } catch { return ''; }
}

const STATUS_COLORS = {
  SUBMITTED: '#60a5fa', WARDEN_APPROVED: '#818cf8', OFFICE_APPROVED: '#a78bfa',
  ASSIGNED: '#fbbf24', IN_PROGRESS: '#fb923c', COMPLETED: '#4ade80',
  CLOSED: '#6b7280', REJECTED: '#f87171', INFO_REQUESTED: '#38bdf8',
  REOPENED: '#f97316', PENDING: '#fbbf24', APPROVED: '#4ade80', ALLOCATED: '#4ade80',
};

function statusBadge(s) {
  const c = STATUS_COLORS[s] || '#aaa';
  return `<span style="background:${c}22;color:${c};padding:2px 8px;border-radius:99px;font-size:11px;font-weight:600">${s?.replace(/_/g, ' ')}</span>`;
}

function debounce(func, wait) {
  let timeout;
  return function executedFunction(...args) {
    const later = () => {
      clearTimeout(timeout);
      func(...args);
    };
    clearTimeout(timeout);
    timeout = setTimeout(later, wait);
  };
}

// ── Window Exports for HTML inline calls ────────────────── //
window.initApp                    = initApp;
window.navigateToRoute            = navigateToRoute;
window.openWorkspace              = openWorkspace;
window.closeWorkspace             = closeWorkspace;
window.switchComplaintsTab        = switchComplaintsTab;
window.switchResourcesTab         = switchResourcesTab;
window.switchAnalyticsTab          = switchAnalyticsTab;
window.switchAcadLoopTab           = switchAcadLoopTab;
window.switchAdminTab              = switchAdminTab;
window.showToast                  = showToast;
window.showLoader                 = showLoader;
window.hideLoader                 = hideLoader;
window.timeAgo                    = timeAgo;
window.statusBadge                = statusBadge;
window.escapeHtml                 = escapeHtml;

// Service desk
window.loadComplaintsList         = loadComplaintsList;
window.showComplaintDetail        = showComplaintDetail;
window.runAiTriage                = runAiTriage;
window.applyAiSuggestion          = applyAiSuggestion;
window.submitComplaint            = submitComplaint;
window.handleWardenAction         = handleWardenAction;
window.handleOfficeAction         = handleOfficeAction;
window.handleWorkerAction         = handleWorkerAction;
window.handleCloseAction          = handleCloseAction;
window.handleStudentReply         = handleStudentReply;
window.loadReviewQueue            = loadReviewQueue;

// Resources
window.loadResourcesList          = loadResourcesList;
window.selectResourceForBooking   = selectResourceForBooking;
window.selectAlternativeResource  = selectAlternativeResource;
window.submitBooking              = submitBooking;
window.loadPendingRequests        = loadPendingRequests;
window.cancelBookingRequest       = cancelBookingRequest;
window.loadManagerApprovals       = loadManagerApprovals;
window.managerActionRequest       = managerActionRequest;
window.renderResourceCalendar     = renderResourceCalendar;
window.bookSlotFromCalendar       = bookSlotFromCalendar;

// Analytics
window.loadCampusAnalytics        = loadCampusAnalytics;
window.loadUtilizationTab         = loadUtilizationTab;
window.loadHeatmapTab             = loadHeatmapTab;
window.loadSlaTrackerTab          = loadSlaTrackerTab;
window.downloadUtilizationCsv     = downloadUtilizationCsv;
window.downloadHeatmapCsv         = downloadHeatmapCsv;
window.downloadSlaCsv             = downloadSlaCsv;

// Notifications
window.filterNotifications        = filterNotifications;
window.markAllNotificationsRead   = markAllNotificationsRead;
window.markSingleNotifRead        = markSingleNotifRead;
window.deleteSingleNotif          = deleteSingleNotif;
window.handleNotificationClick    = handleNotificationClick;

// AcadLoop
window.loadAcadLoopDemo           = loadAcadLoopDemo;
window.handleAcadLoopImport       = handleAcadLoopImport;
window.confirmAcadLoopImport      = confirmAcadLoopImport;
window.handleAcadLoopLiveSync     = handleAcadLoopLiveSync;
window.deleteAcadLoopData         = deleteAcadLoopData;
window.updateBunkSimulation       = updateBunkSimulation;
window.refreshAcadLoopCaptcha     = refreshAcadLoopCaptcha;
window.ensureAcadLoopCaptcha      = ensureAcadLoopCaptcha;
window.disconnectAcadLoopSession  = disconnectAcadLoopSession;
window.loadAcadLoopProfile        = loadAcadLoopProfile;

// Admin
window.loadAdminUsers             = loadAdminUsers;
window.toggleUserActive           = toggleUserActive;
window.handleAdminBulkImport      = handleAdminBulkImport;
window.saveSlaRule                = saveSlaRule;
window.loadAdminWorkers           = loadAdminWorkers;
window.toggleWorkerLeave          = toggleWorkerLeave;
window.loadAdminAudit             = loadAdminAudit;

// Initialize on DOM load
document.addEventListener('DOMContentLoaded', () => {
  initApp();
});
