/**
 * CORTEX — Time-Aware Dynamic Environment Engine
 * Automatically detects real-world timestamps and applies the built theme presets.
 * Supports:
 *   - Dawn   (05:00 - 08:59)
 *   - Day    (09:00 - 16:59)
 *   - Sunset (17:00 - 19:29)
 *   - Night  (19:30 - 04:59)
 * Updates live every 30 seconds and responds immediately on page refresh / load.
 */

const ENV_PRESETS = {
  dawn: {
    key: 'dawn',
    label: 'Dawn',
    timeRange: '05:00 - 08:59',
    icon: '🌄',
    bgGradient: 'linear-gradient(180deg, #1f1d36 0%, #3f2e56 25%, #864879 50%, #c46869 75%, #e99469 90%, #fbd188 100%)',
    treeFilter: 'drop-shadow(0 0 30px rgba(233, 148, 105, 0.3)) brightness(1.02)',
    hillsBack: '#2e1c3b',
    hillsFront: '#1d1026',
    sunMoon: {
      type: 'sun',
      color: 'radial-gradient(circle, #fff3d6 20%, #ffd08a 60%, #f59e0b 100%)',
      top: '64%',
      left: '18%',
      shadow: '0 0 60px rgba(245, 158, 11, 0.8), 0 0 130px rgba(233, 148, 105, 0.5)'
    },
    particles: 'dew',
  },
  day: {
    key: 'day',
    label: 'Day',
    timeRange: '09:00 - 16:59',
    icon: '☀️',
    bgGradient: 'linear-gradient(180deg, #0e2a47 0%, #16426f 25%, #24649c 50%, #468ec9 75%, #7cbce6 90%, #b2dcf3 100%)',
    treeFilter: 'drop-shadow(0 0 35px rgba(255, 255, 255, 0.25)) brightness(1.04)',
    hillsBack: '#153e2d',
    hillsFront: '#0d281d',
    sunMoon: {
      type: 'sun',
      color: 'radial-gradient(circle, #ffffff 15%, #fff5cc 50%, #fde047 100%)',
      top: '12%',
      left: '72%',
      shadow: '0 0 80px rgba(254, 240, 138, 0.95), 0 0 160px rgba(250, 204, 21, 0.65), 0 0 240px rgba(234, 179, 8, 0.35)'
    },
    particles: 'pollen',
  },
  sunset: {
    key: 'sunset',
    label: 'Sunset',
    timeRange: '17:00 - 19:29',
    icon: '🌅',
    bgGradient: 'linear-gradient(180deg, #0b1120 0%, #1c1438 20%, #4a154b 42%, #831843 64%, #b43415 82%, #d95b12 94%, #f59e0b 100%)',
    treeFilter: 'drop-shadow(0 0 45px rgba(249, 115, 22, 0.35)) brightness(0.98)',
    hillsBack: '#220d24',
    hillsFront: '#120514',
    sunMoon: {
      type: 'sun',
      color: 'radial-gradient(circle, #fff1d6 15%, #ff7b3d 60%, #dc2626 100%)',
      top: '62%',
      left: '26%',
      shadow: '0 0 80px #ea580c, 0 0 160px rgba(234, 88, 12, 0.7), 0 0 240px rgba(220, 38, 38, 0.4)'
    },
    particles: 'fireflies',
  },
  night: {
    key: 'night',
    label: 'Night',
    timeRange: '19:30 - 04:59',
    icon: '🌙',
    bgGradient: 'linear-gradient(180deg, #02040a 0%, #060c1c 30%, #0c1836 60%, #102149 85%, #182e61 100%)',
    treeFilter: 'drop-shadow(0 0 35px rgba(129, 140, 248, 0.25)) brightness(0.92)',
    hillsBack: '#091224',
    hillsFront: '#040812',
    sunMoon: {
      type: 'moon',
      color: 'radial-gradient(circle, #ffffff 30%, #e0e7ff 70%, #c7d2fe 100%)',
      top: '14%',
      left: '78%',
      shadow: '0 0 50px rgba(224, 231, 255, 0.85), 0 0 100px rgba(147, 197, 253, 0.4)'
    },
    particles: 'stars',
  }
};

let currentEnv = 'day';
let isAutoMode = true;
let envTimer = null;

/**
 * Returns the theme key based on current system time.
 */
function getAutoEnvKey() {
  const now = new Date();
  const fractionalHour = now.getHours() + now.getMinutes() / 60;
  if (fractionalHour >= 5.0 && fractionalHour < 9.0) return 'dawn';
  if (fractionalHour >= 9.0 && fractionalHour < 17.0) return 'day';
  if (fractionalHour >= 17.0 && fractionalHour < 19.5) return 'sunset';
  return 'night';
}

/**
 * Apply the selected environment preset.
 */
function applyEnvironment(envKey, autoTriggered = false) {
  if (!ENV_PRESETS[envKey]) envKey = 'day';
  currentEnv = envKey;
  const config = ENV_PRESETS[envKey];

  // 1. Update Sky Canvas Container Background
  const envContainer = document.getElementById('env-canvas-container');
  if (envContainer) {
    envContainer.style.background = config.bgGradient;
  }

  // 2. Set dynamic CSS variables for rolling hill silhouettes
  document.documentElement.style.setProperty('--env-hill-back', config.hillsBack);
  document.documentElement.style.setProperty('--env-hill-front', config.hillsFront);

  const backPath = document.getElementById('hill-back-path');
  const frontPath = document.getElementById('hill-front-path');
  if (backPath) backPath.setAttribute('fill', config.hillsBack);
  if (frontPath) frontPath.setAttribute('fill', config.hillsFront);

  // 3. Update body class
  document.body.className = `env-${envKey}`;

  // 4. Update Celestial Orb (Sun or Moon)
  const orb = document.getElementById('celestial-orb');
  if (orb) {
    orb.style.background = config.sunMoon.color;
    orb.style.top = config.sunMoon.top;
    orb.style.left = config.sunMoon.left;
    orb.style.boxShadow = config.sunMoon.shadow;
    orb.style.display = 'block';
  }

  // 5. Update Tree Filter / Glow
  const treeImg = document.getElementById('tree-png-image');
  if (treeImg) {
    treeImg.style.filter = config.treeFilter;
  }

  // 6. Update Environment Status Tag in Navbar with Live Time
  const tagEl = document.getElementById('env-status-tag');
  if (tagEl) {
    const timeStr = new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
    const modeBadge = isAutoMode ? '' : ' (Manual)';
    tagEl.innerHTML = `<span class="env-icon">${config.icon}</span> <span class="env-label">${config.label} · ${timeStr}${modeBadge}</span>`;
    tagEl.title = `Current Theme: ${config.label} (${config.timeRange}) · Click to toggle themes`;
  }

  // 7. Update dropdown active selection indicators
  updateDropdownUI(envKey);

  // 8. Render Atmospheric Stars / Pollen / Fireflies / Dew
  renderParticles(config.particles);
}

/**
 * Updates active indicators in the environment dropdown menu.
 */
function updateDropdownUI(activeKey) {
  const opts = document.querySelectorAll('.env-opt');
  opts.forEach(opt => opt.classList.remove('active'));

  if (isAutoMode) {
    const autoOpt = document.getElementById('env-opt-auto');
    if (autoOpt) autoOpt.classList.add('active');
  } else {
    const activeOpt = document.getElementById(`env-opt-${activeKey}`);
    if (activeOpt) activeOpt.classList.add('active');
  }
}

/**
 * Handle user mode selection from the dropdown (auto or specific preset).
 */
function setEnvironmentMode(mode) {
  const menu = document.getElementById('env-selector-menu');
  if (menu) menu.classList.remove('open');
  if (mode === 'auto') {
    isAutoMode = true;
    const autoKey = getAutoEnvKey();
    applyEnvironment(autoKey, true);
  } else {
    isAutoMode = false;
    applyEnvironment(mode, false);
  }
}
window.setEnvironmentMode = setEnvironmentMode;

function wireDropdownListeners() {
  const statusTag = document.getElementById('env-status-tag');
  const selectorMenu = document.getElementById('env-selector-menu');
  if (statusTag && selectorMenu && !statusTag._envWired) {
    statusTag._envWired = true;
    statusTag.addEventListener('click', (e) => {
      e.stopPropagation();
      selectorMenu.classList.toggle('open');
    });
    document.addEventListener('click', (e) => {
      if (!selectorMenu.contains(e.target)) {
        selectorMenu.classList.remove('open');
      }
    });
  }

  const opts = document.querySelectorAll('.env-opt');
  opts.forEach(opt => {
    if (!opt._clickWired) {
      opt._clickWired = true;
      opt.addEventListener('click', (e) => {
        e.preventDefault();
        e.stopPropagation();
        const mode = opt.getAttribute('data-mode') || opt.id.replace('env-opt-', '');
        setEnvironmentMode(mode);
      });
    }
  });
}

/**
 * Render dynamic atmospheric particles.
 */
function renderParticles(type) {
  const pContainer = document.getElementById('env-particles');
  if (!pContainer) return;
  pContainer.innerHTML = '';

  let count = 0;
  let className = '';

  if (type === 'stars') {
    count = 65;
    className = 'env-star';
  } else if (type === 'fireflies') {
    count = 30;
    className = 'env-firefly';
  } else if (type === 'pollen') {
    count = 35;
    className = 'env-pollen';
  } else if (type === 'dew') {
    count = 25;
    className = 'env-dew';
  }

  for (let i = 0; i < count; i++) {
    const p = document.createElement('div');
    p.className = className;
    p.style.left = `${Math.random() * 100}%`;
    p.style.top = `${Math.random() * (type === 'stars' ? 70 : 85)}%`;
    p.style.animationDelay = `${(Math.random() * 5).toFixed(2)}s`;
    p.style.animationDuration = `${(2.5 + Math.random() * 3.5).toFixed(2)}s`;
    pContainer.appendChild(p);
  }
}

/**
 * Initialize Environment Engine on load / refresh.
 */
function initEnvironmentEngine() {
  wireDropdownListeners();

  const urlParams = new URLSearchParams(window.location.search);
  const testTheme = urlParams.get('test_theme');
  if (testTheme && ENV_PRESETS[testTheme]) {
    setEnvironmentMode(testTheme);
    return;
  }

  isAutoMode = true; // Always evaluate automatically based on current timestamp on load/refresh
  const autoEnv = getAutoEnvKey();
  applyEnvironment(autoEnv, true);

  // Periodic heartbeat every 30 seconds to update clock tag & adjust theme on boundary crossing
  if (envTimer) clearInterval(envTimer);
  envTimer = setInterval(() => {
    if (isAutoMode) {
      const currentAuto = getAutoEnvKey();
      applyEnvironment(currentAuto, true);
    } else {
      // Keep live clock fresh
      const tagEl = document.getElementById('env-status-tag');
      if (tagEl && ENV_PRESETS[currentEnv]) {
        const timeStr = new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
        tagEl.innerHTML = `<span class="env-icon">${ENV_PRESETS[currentEnv].icon}</span> <span class="env-label">${ENV_PRESETS[currentEnv].label} · ${timeStr} (Manual)</span>`;
      }
    }
  }, 30000);
}

// Expose functions globally for UI clicks and app initialization
window.applyEnvironment = applyEnvironment;
window.setEnvironmentMode = setEnvironmentMode;
window.initEnvironmentEngine = initEnvironmentEngine;
window.getAutoEnvKey = getAutoEnvKey;

// Auto-run immediately when script loads so no black flash occurs
if (document.readyState === 'loading') {
  document.addEventListener('DOMContentLoaded', initEnvironmentEngine);
} else {
  initEnvironmentEngine();
}
