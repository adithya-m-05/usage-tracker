const API_BASE = "http://127.0.0.1:8765";
const HEARTBEAT_ENDPOINT = `${API_BASE}/api/browser-heartbeat`;
const HEARTBEAT_MS = 5000;
const IDLE_THRESHOLD_SEC = 180;
const EVENT_DEBOUNCE_MS = 120;
const ALARM_NAME = "stt-heartbeat";

const INTERNAL_PREFIXES = [
  "chrome://",
  "chrome-extension://",
  "edge://",
  "about:",
  "devtools://",
  "view-source:",
  "chrome-search://",
];

let heartbeatTimer = null;
let debounceTimer = null;
let heartbeatQueue = Promise.resolve();
let lastWasActive = false;

async function getLastWasActive() {
  if (lastWasActive) return true;
  try {
    if (chrome.storage && chrome.storage.session) {
      const data = await chrome.storage.session.get({ lastWasActive: false });
      lastWasActive = Boolean(data.lastWasActive);
    }
  } catch {
    // Fallback to in-memory flag if session storage is unavailable.
  }
  return lastWasActive;
}

async function setLastWasActive(val) {
  lastWasActive = Boolean(val);
  try {
    if (chrome.storage && chrome.storage.session) {
      await chrome.storage.session.set({ lastWasActive });
    }
  } catch {
    // Ignore storage errors.
  }
}

async function setStatus(patch) {
  try {
    await chrome.storage.local.set(patch);
  } catch {
    // Ignore transient storage errors.
  }
}

function normalizeTab(tab) {
  if (!tab) return null;
  if (tab.incognito) {
    return {
      domain: "Incognito",
      page_title: "Incognito",
      url_origin: "",
      is_incognito: true,
    };
  }

  const rawUrl = tab.url || tab.pendingUrl || "";
  if (!rawUrl) {
    // Skip blank loading flashes instead of logging fake Browser Internal rows.
    if (tab.status === "loading") {
      return { skip: true };
    }
    return {
      domain: "Browser Internal",
      page_title: "Browser Internal",
      url_origin: "",
      is_incognito: false,
    };
  }

  const lower = rawUrl.toLowerCase();
  if (
    INTERNAL_PREFIXES.some((prefix) => lower.startsWith(prefix)) ||
    lower.includes("newtab")
  ) {
    return {
      domain: "Browser Internal",
      page_title: "Browser Internal",
      url_origin: "",
      is_incognito: false,
    };
  }

  try {
    const parsed = new URL(rawUrl);
    if (parsed.protocol !== "http:" && parsed.protocol !== "https:") {
      return {
        domain: "Browser Internal",
        page_title: "Browser Internal",
        url_origin: "",
        is_incognito: false,
      };
    }
    const host = parsed.hostname.toLowerCase().replace(/^www\./, "");
    if ((host === "127.0.0.1" || host === "localhost") && parsed.port === "8765") {
      return { ignored: true };
    }
    return {
      domain: host || "Browser Internal",
      page_title: (tab.title || host || "").slice(0, 200),
      url_origin: parsed.origin,
      is_incognito: false,
    };
  } catch {
    return {
      domain: "Browser Internal",
      page_title: "Browser Internal",
      url_origin: "",
      is_incognito: false,
    };
  }
}

async function getPaused() {
  const data = await chrome.storage.local.get({ paused: false });
  return Boolean(data.paused);
}

async function getActiveForegroundTab() {
  // Inspect only normal/popup browser windows (excludes DevTools windows).
  const windows = await chrome.windows.getAll({
    populate: true,
    windowTypes: ["normal", "popup"],
  });
  const focused = windows.find((w) => w.focused && w.state !== "minimized");
  if (!focused) {
    const anyMinimized = windows.some((w) => w.focused && w.state === "minimized");
    return { win: null, tab: null, reason: anyMinimized ? "minimized" : "unfocused" };
  }
  const activeTab = (focused.tabs || []).find((t) => t.active) || null;
  return { win: focused, tab: activeTab, reason: activeTab ? "ok" : "no-tab" };
}

async function postHeartbeat(payload) {
  const res = await fetch(HEARTBEAT_ENDPOINT, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!res.ok) {
    throw new Error(`HTTP ${res.status}`);
  }
}

async function doNotifyInactive(reason = "inactive") {
  const wasActive = await getLastWasActive();
  if (!wasActive) return;
  await setLastWasActive(false);
  try {
    await postHeartbeat({
      domain: "",
      page_title: "",
      url_origin: "",
      timestamp: Date.now() / 1000,
      is_incognito: false,
      active: false,
      is_media_active: false,
    });
    await setStatus({ lastReason: reason });
  } catch {
    // Server offline; nothing to close.
  }
}

async function doSendHeartbeat(reason = "interval") {
  const paused = await getPaused();
  if (paused) {
    await doNotifyInactive("paused");
    return;
  }

  let fg;
  try {
    fg = await getActiveForegroundTab();
  } catch {
    await doNotifyInactive("no-window");
    return;
  }

  if (!fg.win || !fg.tab) {
    await doNotifyInactive(fg.reason);
    return;
  }

  const info = normalizeTab(fg.tab);
  if (!info || info.skip) {
    return;
  }
  if (info.ignored) {
    await doNotifyInactive("self-dashboard");
    return;
  }

  // Only the single currently viewed tab's audio/fullscreen state counts.
  const isMediaActive = Boolean(fg.tab.audible) || fg.win.state === "fullscreen";

  const idleState = await new Promise((resolve) => {
    chrome.idle.queryState(IDLE_THRESHOLD_SEC, (state) => resolve(state));
  });
  if (idleState !== "active" && !isMediaActive) {
    await doNotifyInactive(`idle-${idleState}`);
    return;
  }

  const payload = {
    domain: info.domain,
    page_title: info.page_title,
    url_origin: info.url_origin,
    timestamp: Date.now() / 1000,
    is_incognito: info.is_incognito,
    active: true,
    is_media_active: isMediaActive,
  };

  try {
    await postHeartbeat(payload);
    await setLastWasActive(true);
    await setStatus({
      connected: true,
      lastHeartbeatTs: Date.now(),
      lastDomain: info.domain,
      lastReason: reason,
      lastError: "",
    });
  } catch (err) {
    await setStatus({
      connected: false,
      lastError: err && err.message ? err.message : "Offline",
    });
  }
}

// Serialize all heartbeats so concurrent tab/window events cannot race or arrive out of order.
function enqueueHeartbeat(reason, inactiveOnly = false) {
  heartbeatQueue = heartbeatQueue
    .then(() => (inactiveOnly ? doNotifyInactive(reason) : doSendHeartbeat(reason)))
    .catch(() => {});
  return heartbeatQueue;
}

function scheduleHeartbeat(reason) {
  clearTimeout(debounceTimer);
  debounceTimer = setTimeout(() => {
    enqueueHeartbeat(reason);
  }, EVENT_DEBOUNCE_MS);
}

function ensureTimers() {
  if (!heartbeatTimer) {
    heartbeatTimer = setInterval(() => {
      enqueueHeartbeat("interval");
    }, HEARTBEAT_MS);
  }
  chrome.alarms.get(ALARM_NAME, (existing) => {
    if (!existing) {
      chrome.alarms.create(ALARM_NAME, { periodInMinutes: 0.5 });
    }
  });
}

chrome.runtime.onInstalled.addListener(() => {
  ensureTimers();
  enqueueHeartbeat("installed");
});

chrome.runtime.onStartup.addListener(() => {
  ensureTimers();
  enqueueHeartbeat("startup");
});

chrome.alarms.onAlarm.addListener((alarm) => {
  if (alarm.name === ALARM_NAME) {
    ensureTimers();
    enqueueHeartbeat("alarm");
  }
});

chrome.tabs.onActivated.addListener(() => {
  scheduleHeartbeat("tab-activated");
});

chrome.tabs.onUpdated.addListener((_tabId, changeInfo, tab) => {
  if (!tab.active) return;
  if (
    changeInfo.status === "complete" ||
    changeInfo.url ||
    changeInfo.audible !== undefined
  ) {
    scheduleHeartbeat("tab-updated");
  }
});

chrome.windows.onFocusChanged.addListener((windowId) => {
  if (windowId === chrome.windows.WINDOW_ID_NONE) {
    clearTimeout(debounceTimer);
    enqueueHeartbeat("window-blur", true);
  } else {
    scheduleHeartbeat("window-focus");
  }
});

chrome.idle.onStateChanged.addListener((state) => {
  if (state === "active") {
    enqueueHeartbeat("idle-active");
  } else {
    // Re-check active tab media/fullscreen state before marking inactive.
    enqueueHeartbeat(`idle-${state}`);
  }
});

chrome.storage.onChanged.addListener((changes, area) => {
  if (area === "local" && changes.paused) {
    if (changes.paused.newValue === false) {
      enqueueHeartbeat("resumed");
    } else {
      clearTimeout(debounceTimer);
      enqueueHeartbeat("paused", true);
    }
  }
});

ensureTimers();
