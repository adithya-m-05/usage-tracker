const API_BASE = "http://127.0.0.1:8765";
const HEARTBEAT_ENDPOINT = `${API_BASE}/api/browser-heartbeat`;
const HEARTBEAT_MS = 5000;
const IDLE_THRESHOLD_SEC = 180;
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
let lastWasActive = false;

async function notifyInactive(reason = "inactive") {
  if (!lastWasActive) return;
  lastWasActive = false;
  try {
    await fetch(HEARTBEAT_ENDPOINT, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        domain: "",
        page_title: "",
        url_origin: "",
        timestamp: Date.now() / 1000,
        is_incognito: false,
        active: false,
        is_media_active: false,
      }),
    });
    await setStatus({ lastReason: reason });
  } catch {
    // Server offline; nothing to close.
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

async function setStatus(patch) {
  await chrome.storage.local.set(patch);
}

async function sendHeartbeat(reason = "interval") {
  const paused = await getPaused();
  if (paused) {
    await notifyInactive("paused");
    return;
  }

  let focusedWindow;
  try {
    focusedWindow = await chrome.windows.getLastFocused({ populate: false });
  } catch {
    await notifyInactive("no-window");
    return;
  }

  if (!focusedWindow || !focusedWindow.focused || focusedWindow.state === "minimized") {
    await notifyInactive(
      focusedWindow && focusedWindow.state === "minimized" ? "minimized" : "unfocused"
    );
    return;
  }

  let activeTabs;
  try {
    activeTabs = await chrome.tabs.query({
      active: true,
      windowId: focusedWindow.id,
    });
  } catch {
    await notifyInactive("no-tab");
    return;
  }

  const tab = activeTabs && activeTabs[0];
  const info = normalizeTab(tab);
  if (!info || info.ignored) {
    await notifyInactive(info && info.ignored ? "self-dashboard" : "no-tab-info");
    return;
  }

  // Keep tracking while watching fullscreen video or when the active tab is playing audio.
  const isMediaActive = Boolean(tab.audible) || focusedWindow.state === "fullscreen";

  const idleState = await new Promise((resolve) => {
    chrome.idle.queryState(IDLE_THRESHOLD_SEC, (state) => resolve(state));
  });
  if (idleState !== "active" && !isMediaActive) {
    await notifyInactive(`idle-${idleState}`);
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
    const res = await fetch(HEARTBEAT_ENDPOINT, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    if (!res.ok) {
      throw new Error(`HTTP ${res.status}`);
    }
    lastWasActive = true;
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

function ensureTimers() {
  if (!heartbeatTimer) {
    heartbeatTimer = setInterval(() => {
      sendHeartbeat("interval");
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
  sendHeartbeat("installed");
});

chrome.runtime.onStartup.addListener(() => {
  ensureTimers();
  sendHeartbeat("startup");
});

chrome.alarms.onAlarm.addListener((alarm) => {
  if (alarm.name === ALARM_NAME) {
    ensureTimers();
    sendHeartbeat("alarm");
  }
});

chrome.tabs.onActivated.addListener(() => {
  sendHeartbeat("tab-activated");
});

chrome.tabs.onUpdated.addListener((_tabId, changeInfo, tab) => {
  if (tab.active && (changeInfo.status === "complete" || changeInfo.url || changeInfo.audible !== undefined)) {
    sendHeartbeat("tab-updated");
  }
});

chrome.windows.onFocusChanged.addListener((windowId) => {
  if (windowId === chrome.windows.WINDOW_ID_NONE) {
    notifyInactive("window-blur");
  } else {
    sendHeartbeat("window-focus");
  }
});

chrome.idle.onStateChanged.addListener((state) => {
  if (state === "active") {
    sendHeartbeat("idle-active");
  } else {
    // Re-check tab media/fullscreen state before marking inactive.
    sendHeartbeat(`idle-${state}`);
  }
});

chrome.storage.onChanged.addListener((changes, area) => {
  if (area === "local" && changes.paused) {
    if (changes.paused.newValue === false) {
      sendHeartbeat("resumed");
    } else {
      notifyInactive("paused");
    }
  }
});

ensureTimers();
