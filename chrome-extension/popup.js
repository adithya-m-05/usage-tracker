const API_BASE = "http://127.0.0.1:8765";

function formatDuration(sec) {
  const s = Math.max(0, Math.round(sec || 0));
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  if (h > 0) return `${h}h ${m}m`;
  if (m > 0) return `${m}m`;
  return `${s}s`;
}

function todayISO() {
  const d = new Date();
  const y = d.getFullYear();
  const m = String(d.getMonth() + 1).padStart(2, "0");
  const day = String(d.getDate()).padStart(2, "0");
  return `${y}-${m}-${day}`;
}

async function render() {
  const dot = document.getElementById("statusDot");
  const statusText = document.getElementById("statusText");
  const topDomain = document.getElementById("topDomain");
  const topDomainTime = document.getElementById("topDomainTime");
  const toggleBtn = document.getElementById("togglePause");

  const { paused = false } = await chrome.storage.local.get({ paused: false });
  toggleBtn.textContent = paused ? "Resume" : "Pause";
  toggleBtn.classList.toggle("paused", paused);

  try {
    const [statusRes, overviewRes] = await Promise.all([
      fetch(`${API_BASE}/api/status`),
      fetch(`${API_BASE}/api/overview?date=${todayISO()}`),
    ]);
    if (!statusRes.ok || !overviewRes.ok) throw new Error("API error");
    const status = await statusRes.json();
    const overview = await overviewRes.json();

    if (paused || status.paused) {
      dot.className = "dot paused";
      statusText.textContent = "Paused";
    } else {
      dot.className = "dot ok";
      statusText.textContent = "Connected";
    }

    if (overview.top_domain) {
      topDomain.textContent = overview.top_domain.domain;
      topDomainTime.textContent = `${formatDuration(overview.top_domain.duration_sec)} · ${overview.top_domain.pct_of_chrome}% of Chrome`;
    } else {
      topDomain.textContent = "No web data yet";
      topDomainTime.textContent = "";
    }
  } catch {
    dot.className = "dot";
    statusText.textContent = "Offline";
    topDomain.textContent = "Server unreachable";
    topDomainTime.textContent = "Start start.bat on :8765";
  }
}

document.getElementById("togglePause").addEventListener("click", async () => {
  const { paused = false } = await chrome.storage.local.get({ paused: false });
  await chrome.storage.local.set({ paused: !paused });
  render();
});

render();
