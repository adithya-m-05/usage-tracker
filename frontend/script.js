(() => {
  "use strict";

  const state = {
    date: localTodayISO(),
    range: "day",
    categories: [],
    chromeExpanded: false,
    paused: false,
    timeline: null,
  };

  const els = {
    dateLabel: document.getElementById("dateLabel"),
    prevDateBtn: document.getElementById("prevDateBtn"),
    nextDateBtn: document.getElementById("nextDateBtn"),
    daemonDot: document.getElementById("daemonDot"),
    daemonLabel: document.getElementById("daemonLabel"),
    extDot: document.getElementById("extDot"),
    extLabel: document.getElementById("extLabel"),
    pauseToggleBtn: document.getElementById("pauseToggleBtn"),
    refreshBtn: document.getElementById("refreshBtn"),
    themeToggleBtn: document.getElementById("themeToggleBtn"),
    kpiTotal: document.getElementById("kpiTotal"),
    kpiFocusMeta: document.getElementById("kpiFocusMeta"),
    kpiTopApp: document.getElementById("kpiTopApp"),
    kpiTopAppMeta: document.getElementById("kpiTopAppMeta"),
    kpiTopDomain: document.getElementById("kpiTopDomain"),
    kpiTopDomainMeta: document.getElementById("kpiTopDomainMeta"),
    kpiIdle: document.getElementById("kpiIdle"),
    kpiIdleMeta: document.getElementById("kpiIdleMeta"),
    timelineSubtitle: document.getElementById("timelineSubtitle"),
    timelineSvg: document.getElementById("timelineSvg"),
    timelineTooltip: document.getElementById("timelineTooltip"),
    categoryLegend: document.getElementById("categoryLegend"),
    appsList: document.getElementById("appsList"),
    domainsList: document.getElementById("domainsList"),
    appCountLabel: document.getElementById("appCountLabel"),
    domainCountLabel: document.getElementById("domainCountLabel"),
    exportCsvBtn: document.getElementById("exportCsvBtn"),
    // Sessions drawer
    openSessionsBtn: document.getElementById("openSessionsBtn"),
    closeSessionsBtn: document.getElementById("closeSessionsBtn"),
    sessionsBackdrop: document.getElementById("sessionsBackdrop"),
    sessionsDrawer: document.getElementById("sessionsDrawer"),
    sessionsSubtitle: document.getElementById("sessionsSubtitle"),
    sessionSearchInput: document.getElementById("sessionSearchInput"),
    sessionTypeSelect: document.getElementById("sessionTypeSelect"),
    sessionsList: document.getElementById("sessionsList"),
    // Categories modal
    openCategoriesBtn: document.getElementById("openCategoriesBtn"),
    closeCategoriesBtn: document.getElementById("closeCategoriesBtn"),
    categoriesBackdrop: document.getElementById("categoriesBackdrop"),
    categoriesModal: document.getElementById("categoriesModal"),
    catManagerList: document.getElementById("catManagerList"),
    catCreateForm: document.getElementById("catCreateForm"),
    newCatName: document.getElementById("newCatName"),
    newCatColor: document.getElementById("newCatColor"),
  };

  function localTodayISO() {
    const d = new Date();
    const y = d.getFullYear();
    const m = String(d.getMonth() + 1).padStart(2, "0");
    const day = String(d.getDate()).padStart(2, "0");
    return `${y}-${m}-${day}`;
  }

  function shiftISO(iso, deltaDays) {
    const [y, m, d] = iso.split("-").map(Number);
    const dt = new Date(y, m - 1, d);
    dt.setDate(dt.getDate() + deltaDays);
    const ny = dt.getFullYear();
    const nm = String(dt.getMonth() + 1).padStart(2, "0");
    const nd = String(dt.getDate()).padStart(2, "0");
    return `${ny}-${nm}-${nd}`;
  }

  function formatDateLabel(iso) {
    const [y, m, d] = iso.split("-").map(Number);
    const dt = new Date(y, m - 1, d);
    return dt.toLocaleDateString("en-US", { month: "short", day: "numeric", year: "numeric" });
  }

  function formatDuration(sec) {
    const s = Math.max(0, Math.round(sec || 0));
    const h = Math.floor(s / 3600);
    const m = Math.floor((s % 3600) / 60);
    if (h > 0) return `${h}h ${String(m).padStart(2, "0")}m`;
    if (m > 0) return `${m}m`;
    return `${s}s`;
  }

  function formatPct(val) {
    return `${Number(val || 0).toFixed(1)}%`;
  }

  function formatClock(ts) {
    const d = new Date(ts * 1000);
    return d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", hour12: false });
  }

  function escapeHtml(str) {
    return String(str || "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  async function api(path, options = {}) {
    const res = await fetch(path, options);
    if (!res.ok) {
      throw new Error(`HTTP ${res.status}`);
    }
    return res.json();
  }

  function applyTheme(theme) {
    document.documentElement.setAttribute("data-theme", theme);
    try {
      localStorage.setItem("stt-theme", theme);
    } catch { /* ignore storage restrictions */ }
  }

  function updateHeaderControls() {
    if (state.range === "week") {
      const start = shiftISO(state.date, -6);
      const sShort = start.slice(5).replace("-", "/");
      const eShort = state.date.slice(5).replace("-", "/");
      els.dateLabel.textContent = `${sShort} – ${eShort}`;
    } else {
      els.dateLabel.textContent = formatDateLabel(state.date);
    }
    els.nextDateBtn.disabled = state.date >= localTodayISO();
    els.exportCsvBtn.href = `/api/export.csv?date=${encodeURIComponent(state.date)}&range=${encodeURIComponent(state.range)}`;
    document.querySelectorAll(".seg-btn").forEach((btn) => {
      const active = btn.dataset.range === state.range;
      btn.classList.toggle("active", active);
      btn.setAttribute("aria-selected", String(active));
    });
  }

  function renderStatus(status) {
    state.paused = Boolean(status.paused);
    els.pauseToggleBtn.textContent = state.paused ? "Resume" : "Pause";
    els.pauseToggleBtn.classList.toggle("paused", state.paused);

    if (state.paused) {
      els.daemonDot.className = "status-dot paused";
      els.daemonLabel.textContent = "Paused";
    } else if (status.daemon_running) {
      els.daemonDot.className = "status-dot active";
      els.daemonLabel.textContent = "Tracker Active";
    } else {
      els.daemonDot.className = "status-dot";
      els.daemonLabel.textContent = "Tracker Idle";
    }

    if (status.extension_connected) {
      els.extDot.className = "status-dot active";
      els.extLabel.textContent = "Chrome Linked";
    } else {
      els.extDot.className = "status-dot";
      els.extLabel.textContent = "Chrome Offline";
    }
  }

  function renderOverview(overview) {
    els.kpiTotal.textContent = formatDuration(overview.total_sec);
    const peak = overview.peak_hour_label ? `Peak ${overview.peak_hour_label}` : "No peak";
    els.kpiFocusMeta.textContent =
      state.range === "day"
        ? `Focus ${formatPct(overview.focus_pct)} · ${peak}`
        : `Focus ${formatPct(overview.focus_pct)} · Distracting ${formatPct(overview.distraction_pct)}`;

    if (overview.top_app) {
      els.kpiTopApp.textContent = overview.top_app.display_name;
      els.kpiTopAppMeta.textContent = `${formatDuration(overview.top_app.duration_sec)} · ${formatPct(overview.top_app.pct)}`;
    } else {
      els.kpiTopApp.textContent = "--";
      els.kpiTopAppMeta.textContent = "No data";
    }

    if (overview.top_domain) {
      els.kpiTopDomain.textContent = overview.top_domain.domain;
      els.kpiTopDomainMeta.textContent = `${formatDuration(overview.top_domain.duration_sec)} · ${formatPct(overview.top_domain.pct_of_chrome)} of Chrome`;
    } else {
      els.kpiTopDomain.textContent = "--";
      els.kpiTopDomainMeta.textContent = "No Chrome data";
    }

    els.kpiIdle.textContent = formatDuration(overview.idle_sec);
    const label = overview.break_count === 1 ? "break" : "breaks";
    els.kpiIdleMeta.textContent = `${overview.break_count} ${label} ≥3m`;

    // Category legend beside timeline
    const cats = overview.categories || [];
    els.categoryLegend.innerHTML = cats
      .slice(0, 5)
      .map(
        (c) => `
        <span class="legend-item">
          <span class="legend-dot" style="background:${escapeHtml(c.color_hex)}"></span>
          <span>${escapeHtml(c.name)}</span>
          <span class="mono" style="color:var(--text-muted)">${formatPct(c.pct)}</span>
        </span>`
      )
      .join("");
  }

  function renderTimeline(timeline) {
    state.timeline = timeline;
    els.timelineSubtitle.textContent =
      state.range === "day"
        ? "24-hour breakdown by category"
        : `Hourly breakdown for ${formatDateLabel(state.date)}`;

    const svg = els.timelineSvg;
    const wrapW = svg.parentElement ? svg.parentElement.clientWidth : 0;
    const W = Math.max(720, Math.round(wrapW || 1100));
    const H = 168;
    const padLeft = 36;
    const padRight = 10;
    const padTop = 10;
    const padBottom = 26;
    const plotW = W - padLeft - padRight;
    const plotH = H - padTop - padBottom;
    const slotW = plotW / 24;
    const barW = Math.max(12, Math.min(44, slotW - 10));
    svg.setAttribute("viewBox", `0 0 ${W} ${H}`);

    const hours = timeline.hours || [];
    const maxSec = Math.max(1800, ...hours.map((h) => h.total_sec));
    const scaleMax = Math.ceil(maxSec / 900) * 900; // round to 15m ticks

    let parts = [];

    // Subtle horizontal grid lines
    const ticks = [0, 0.5, 1];
    for (const frac of ticks) {
      const y = padTop + plotH * (1 - frac);
      parts.push(
        `<line x1="${padLeft}" y1="${y}" x2="${W - padRight}" y2="${y}" stroke="var(--grid-line)" stroke-width="1" />`
      );
      if (frac > 0) {
        parts.push(
          `<text x="${padLeft - 6}" y="${y + 3}" text-anchor="end" fill="var(--text-muted)" font-size="10" font-family="var(--font-mono)">${Math.round((scaleMax * frac) / 60)}m</text>`
        );
      } else {
        parts.push(
          `<text x="${padLeft - 6}" y="${y + 3}" text-anchor="end" fill="var(--text-muted)" font-size="10" font-family="var(--font-mono)">0</text>`
        );
      }
    }

    // Stacked bars for 24 hours
    hours.forEach((h, idx) => {
      const slotX = padLeft + idx * slotW;
      const barX = slotX + (slotW - barW) / 2;

      // Invisible hover column
      parts.push(
        `<rect class="timeline-bar-hit" data-hour="${idx}" x="${slotX}" y="${padTop}" width="${slotW}" height="${plotH}" rx="3" />`
      );

      let yCursor = padTop + plotH;
      const segments = h.segments || [];
      segments.forEach((seg, sIdx) => {
        const segH = Math.max(2, (seg.duration_sec / scaleMax) * plotH);
        const y = Math.max(padTop, yCursor - segH);
        const actualH = yCursor - y;
        const rx = sIdx === segments.length - 1 ? 2 : 0;
        if (actualH > 0.5) {
          parts.push(
            `<rect pointer-events="none" x="${barX}" y="${y}" width="${barW}" height="${actualH}" rx="${rx}" fill="${escapeHtml(seg.color_hex)}" opacity="0.9" />`
          );
          yCursor = y - 1;
        }
      });

      if (idx % 2 === 0) {
        parts.push(
          `<text x="${slotX + slotW / 2}" y="${H - 8}" text-anchor="middle" fill="var(--text-muted)" font-size="10" font-family="var(--font-mono)">${String(idx).padStart(2, "0")}</text>`
        );
      }
    });

    svg.innerHTML = parts.join("");

    // Bind tooltip hover
    svg.querySelectorAll(".timeline-bar-hit").forEach((el) => {
      el.addEventListener("mouseenter", (ev) => showTimelineTooltip(Number(el.dataset.hour), ev));
      el.addEventListener("mousemove", (ev) => showTimelineTooltip(Number(el.dataset.hour), ev));
      el.addEventListener("mouseleave", () => {
        els.timelineTooltip.hidden = true;
      });
    });
  }

  function showTimelineTooltip(hourIdx, ev) {
    const h = state.timeline && state.timeline.hours && state.timeline.hours[hourIdx];
    const tip = els.timelineTooltip;
    if (!h) {
      tip.hidden = true;
      return;
    }

    const segRows = (h.segments || [])
      .map(
        (s) => `
        <div class="tooltip-row">
          <span><span class="legend-dot" style="display:inline-block;margin-right:5px;background:${escapeHtml(s.color_hex)}"></span>${escapeHtml(s.category)}</span>
          <span class="mono">${formatDuration(s.duration_sec)}</span>
        </div>`
      )
      .join("");

    const topApp = h.top_app
      ? `<div class="tooltip-row" style="margin-top:6px;padding-top:6px;border-top:1px solid var(--border)"><span>Top app</span><span>${escapeHtml(h.top_app.display_name)}</span></div>`
      : "";
    const topDom = h.top_domain
      ? `<div class="tooltip-row"><span>Top site</span><span>${escapeHtml(h.top_domain.domain)}</span></div>`
      : "";

    tip.innerHTML = `
      <div class="tooltip-head">
        <span class="mono">${String(hourIdx).padStart(2, "0")}:00 – ${String((hourIdx + 1) % 24).padStart(2, "0")}:00</span>
        <span class="mono">${formatDuration(h.total_sec)}</span>
      </div>
      ${h.total_sec > 0 ? segRows + topApp + topDom : '<div style="color:var(--text-muted)">No activity</div>'}
    `;
    tip.hidden = false;

    const wrapRect = els.timelineSvg.parentElement.getBoundingClientRect();
    const tipW = tip.offsetWidth || 200;
    let left = ev.clientX - wrapRect.left + 12;
    if (left + tipW > wrapRect.width) {
      left = Math.max(0, ev.clientX - wrapRect.left - tipW - 12);
    }
    const top = Math.max(0, ev.clientY - wrapRect.top - 12);
    tip.style.left = `${left}px`;
    tip.style.top = `${top}px`;
  }

  function categoryOptionsHtml(selectedId) {
    return state.categories
      .map(
        (c) => `<option value="${c.id}" ${c.id === selectedId ? "selected" : ""}>${escapeHtml(c.name)}</option>`
      )
      .join("");
  }

  function renderApps(breakdown) {
    const apps = breakdown.apps || [];
    els.appCountLabel.textContent = `${apps.length} ${apps.length === 1 ? "app" : "apps"}`;

    if (!apps.length) {
      els.appsList.innerHTML = '<div class="empty-state">No application activity recorded for this period.</div>';
      return;
    }

    const maxDur = apps[0].duration_sec || 1;
    els.appsList.innerHTML = apps
      .map((app) => {
        const barPct = Math.max(1.5, (app.duration_sec / maxDur) * 100);
        const catColor = app.category ? app.category.color_hex : "#7C828D";
        const catId = app.category ? app.category.id : "";
        const isChrome = Boolean(app.is_chrome);
        const expandedClass = isChrome && state.chromeExpanded ? " expanded" : "";
        const domains = app.domains || [];

        const chevron = isChrome
          ? `<svg class="chevron" viewBox="0 0 12 12" fill="none"><path d="M4.2 2.5L7.8 6l-3.6 3.5" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round"/></svg>`
          : "";

        const domainHint = isChrome && domains.length
          ? `<span class="expand-hint mono">${domains.filter((d) => !d.is_unassigned).length} sites</span>`
          : "";

        const nestedHtml = isChrome
          ? `
            <div class="nested-domains">
              <div class="nested-inner">
                <div class="nested-tree">
                  ${
                    domains.length
                      ? domains
                          .map((d) => {
                            const dColor = d.category ? d.category.color_hex : "#7C828D";
                            return `
                              <div class="nested-row">
                                <div class="nested-left">
                                  <span class="cat-dot" style="background:${escapeHtml(dColor)}"></span>
                                  <span class="nested-domain truncate">${escapeHtml(d.domain)}</span>
                                </div>
                                <div class="nested-right">
                                  <span class="mono" style="color:var(--text)">${formatDuration(d.duration_sec)}</span>
                                  <span class="mono" style="color:var(--text-muted);min-width:42px;text-align:right">${formatPct(d.pct_of_chrome)}</span>
                                </div>
                              </div>`;
                          })
                          .join("")
                      : '<div class="nested-row"><span class="nested-domain">No matching Chrome heartbeats yet.</span></div>'
                  }
                </div>
              </div>
            </div>`
          : "";

        return `
          <div class="row-wrap${expandedClass}" data-app="${escapeHtml(app.app_name)}">
            <div class="rank-row${isChrome ? " expandable" : ""}" ${isChrome ? 'data-toggle-chrome="true"' : ""}>
              <div class="rank-top">
                <div class="rank-name-group">
                  ${chevron}
                  <span class="cat-dot" style="background:${escapeHtml(catColor)}"></span>
                  <span class="rank-name truncate">${escapeHtml(app.display_name)}</span>
                  ${domainHint}
                </div>
                <div class="rank-meta">
                  <select class="cat-select" name="cat-app-${escapeHtml(app.app_name)}" data-assign-type="app" data-assign-id="${escapeHtml(app.app_name)}" aria-label="Category for ${escapeHtml(app.display_name)}">
                    ${categoryOptionsHtml(catId)}
                  </select>
                  <span class="rank-duration mono">${formatDuration(app.duration_sec)}</span>
                  <span class="rank-pct mono">${formatPct(app.pct)}</span>
                </div>
              </div>
              <div class="bar-track">
                <div class="bar-fill" style="width:${barPct.toFixed(1)}%;background:${escapeHtml(catColor)}"></div>
              </div>
            </div>
            ${nestedHtml}
          </div>`;
      })
      .join("");

    els.appsList.querySelectorAll("[data-toggle-chrome]").forEach((row) => {
      row.addEventListener("click", (ev) => {
        if (ev.target.closest(".cat-select")) return;
        state.chromeExpanded = !state.chromeExpanded;
        row.closest(".row-wrap").classList.toggle("expanded", state.chromeExpanded);
      });
    });

    bindCategorySelects(els.appsList);
  }

  function renderDomains(breakdown) {
    const domains = breakdown.domains || [];
    const realCount = domains.filter((d) => !d.is_unassigned).length;
    els.domainCountLabel.textContent = `${realCount} ${realCount === 1 ? "domain" : "domains"}`;

    if (!domains.length) {
      els.domainsList.innerHTML = '<div class="empty-state">No Chrome domain activity recorded for this period.</div>';
      return;
    }

    const maxDur = domains[0].duration_sec || 1;
    els.domainsList.innerHTML = domains
      .map((d) => {
        const barPct = Math.max(1.5, (d.duration_sec / maxDur) * 100);
        const catColor = d.category ? d.category.color_hex : "#7C828D";
        const catId = d.category ? d.category.id : "";
        const selectHtml = d.is_unassigned
          ? `<span class="expand-hint">unmatched</span>`
          : `<select class="cat-select" name="cat-domain-${escapeHtml(d.domain)}" data-assign-type="domain" data-assign-id="${escapeHtml(d.domain)}" aria-label="Category for ${escapeHtml(d.domain)}">${categoryOptionsHtml(catId)}</select>`;

        return `
          <div class="rank-row">
            <div class="rank-top">
              <div class="rank-name-group">
                <span class="cat-dot" style="background:${escapeHtml(catColor)}"></span>
                <span class="rank-name truncate">${escapeHtml(d.domain)}</span>
              </div>
              <div class="rank-meta">
                ${selectHtml}
                <span class="rank-duration mono">${formatDuration(d.duration_sec)}</span>
                <span class="rank-pct mono">${formatPct(d.pct_of_chrome)}</span>
              </div>
            </div>
            <div class="bar-track">
              <div class="bar-fill" style="width:${barPct.toFixed(1)}%;background:${escapeHtml(catColor)}"></div>
            </div>
          </div>`;
      })
      .join("");

    bindCategorySelects(els.domainsList);
  }

  function bindCategorySelects(container) {
    container.querySelectorAll(".cat-select").forEach((sel) => {
      sel.addEventListener("change", async () => {
        const type = sel.dataset.assignType;
        const identifier = sel.dataset.assignId;
        const category_id = Number(sel.value);
        try {
          await api("/api/categories/assign", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ identifier, type, category_id }),
          });
          await loadDashboard();
        } catch (err) {
          console.error("Failed to assign category:", err);
        }
      });
    });
  }

  let loadingDashboard = false;

  async function loadDashboard() {
    if (loadingDashboard) return;
    loadingDashboard = true;
    updateHeaderControls();
    const qs = `date=${encodeURIComponent(state.date)}&range=${encodeURIComponent(state.range)}`;
    try {
      const [catData, overview, breakdown, timeline, status] = await Promise.all([
        api("/api/categories"),
        api(`/api/overview?${qs}`),
        api(`/api/breakdown?${qs}`),
        api(`/api/timeline?date=${encodeURIComponent(state.date)}`),
        api("/api/status"),
      ]);
      state.categories = catData.categories || [];
      renderStatus(status);
      renderOverview(overview);
      renderTimeline(timeline);
      renderApps(breakdown);
      renderDomains(breakdown);
    } catch (err) {
      console.error("Dashboard load error:", err);
    } finally {
      loadingDashboard = false;
    }
  }

  async function refreshStatusOnly() {
    if (document.visibilityState !== "visible") return;
    try {
      const status = await api("/api/status");
      renderStatus(status);
    } catch { /* ignore transient poll failures */ }
  }

  // Sessions Drawer
  async function loadSessions() {
    const q = els.sessionSearchInput.value.trim();
    const type = els.sessionTypeSelect.value;
    els.sessionsSubtitle.textContent = `${state.range === "week" ? "7 days ending " : ""}${formatDateLabel(state.date)}`;
    try {
      const data = await api(
        `/api/sessions?date=${encodeURIComponent(state.date)}&range=${encodeURIComponent(state.range)}&type=${encodeURIComponent(type)}&q=${encodeURIComponent(q)}`
      );
      const rows = data.sessions || [];
      if (!rows.length) {
        els.sessionsList.innerHTML = '<div class="empty-state">No matching sessions.</div>';
        return;
      }
      els.sessionsList.innerHTML = rows
        .map(
          (r) => `
          <div class="session-item">
            <div class="session-time mono">${formatClock(r.start_ts)}–${formatClock(r.end_ts)}</div>
            <div style="min-width:0">
              <div class="session-name truncate">${escapeHtml(r.name)}<span class="session-source">${escapeHtml(r.source)}</span></div>
              <div class="session-detail truncate">${escapeHtml(r.detail || r.identifier)}</div>
            </div>
            <div class="mono" style="color:var(--text);font-size:11px">${formatDuration(r.duration_sec)}</div>
          </div>`
        )
        .join("");
    } catch (err) {
      console.error("Failed to load sessions:", err);
    }
  }

  function openSessions() {
    els.sessionsBackdrop.hidden = false;
    els.sessionsDrawer.hidden = false;
    loadSessions();
  }

  function closeSessions() {
    els.sessionsBackdrop.hidden = true;
    els.sessionsDrawer.hidden = true;
  }

  // Category Manager Modal
  async function renderCategoryManager() {
    const data = await api("/api/categories");
    state.categories = data.categories || [];
    els.catManagerList.innerHTML = state.categories
      .map((c) => {
        const protectedCat = c.name.toLowerCase() === "uncategorized";
        return `
          <div class="cat-row">
            <div class="cat-row-left">
              <span class="cat-dot" style="background:${escapeHtml(c.color_hex)}"></span>
              <span>${escapeHtml(c.name)}</span>
            </div>
            ${
              protectedCat
                ? '<span style="font-size:10px;color:var(--text-muted)">default</span>'
                : `<button class="delete-btn" data-del-cat="${c.id}" type="button">Remove</button>`
            }
          </div>`;
      })
      .join("");

    els.catManagerList.querySelectorAll("[data-del-cat]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        await api(`/api/categories/${btn.dataset.delCat}`, { method: "DELETE" });
        await renderCategoryManager();
        await loadDashboard();
      });
    });
  }

  function openCategories() {
    els.categoriesBackdrop.hidden = false;
    els.categoriesModal.hidden = false;
    renderCategoryManager();
  }

  function closeCategories() {
    els.categoriesBackdrop.hidden = true;
    els.categoriesModal.hidden = true;
  }

  // Wire events
  document.querySelectorAll(".seg-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.range = btn.dataset.range;
      loadDashboard();
    });
  });

  els.prevDateBtn.addEventListener("click", () => {
    state.date = shiftISO(state.date, state.range === "week" ? -7 : -1);
    loadDashboard();
  });

  els.nextDateBtn.addEventListener("click", () => {
    const next = shiftISO(state.date, state.range === "week" ? 7 : 1);
    const today = localTodayISO();
    state.date = next > today ? today : next;
    loadDashboard();
  });

  els.pauseToggleBtn.addEventListener("click", async () => {
    try {
      await api("/api/tracker/toggle", { method: "POST" });
      await refreshStatusOnly();
    } catch (err) {
      console.error("Failed to toggle pause:", err);
    }
  });

  els.refreshBtn.addEventListener("click", async () => {
    els.refreshBtn.classList.remove("spinning");
    void els.refreshBtn.offsetWidth;
    els.refreshBtn.classList.add("spinning");
    await loadDashboard();
    if (!els.sessionsDrawer.hidden) await loadSessions();
    setTimeout(() => els.refreshBtn.classList.remove("spinning"), 460);
  });

  let resizeTimer = null;
  window.addEventListener("resize", () => {
    if (!state.timeline) return;
    clearTimeout(resizeTimer);
    resizeTimer = setTimeout(() => renderTimeline(state.timeline), 120);
  });

  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState === "visible") loadDashboard();
  });

  els.themeToggleBtn.addEventListener("click", () => {
    const current = document.documentElement.getAttribute("data-theme") || "dark";
    applyTheme(current === "dark" ? "light" : "dark");
  });

  els.openSessionsBtn.addEventListener("click", openSessions);
  els.closeSessionsBtn.addEventListener("click", closeSessions);
  els.sessionsBackdrop.addEventListener("click", closeSessions);

  let searchTimer = null;
  els.sessionSearchInput.addEventListener("input", () => {
    clearTimeout(searchTimer);
    searchTimer = setTimeout(loadSessions, 180);
  });
  els.sessionTypeSelect.addEventListener("change", loadSessions);

  els.openCategoriesBtn.addEventListener("click", openCategories);
  els.closeCategoriesBtn.addEventListener("click", closeCategories);
  els.categoriesBackdrop.addEventListener("click", closeCategories);

  els.catCreateForm.addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const name = els.newCatName.value.trim();
    const color_hex = els.newCatColor.value;
    if (!name) return;
    await api("/api/categories", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name, color_hex }),
    });
    els.newCatName.value = "";
    await renderCategoryManager();
    await loadDashboard();
  });

  document.addEventListener("keydown", (ev) => {
    if (ev.key === "Escape") {
      closeSessions();
      closeCategories();
    }
  });

  // Restore theme & boot
  try {
    const saved = localStorage.getItem("stt-theme");
    if (saved === "light" || saved === "dark") {
      document.documentElement.setAttribute("data-theme", saved);
    }
  } catch { /* ignore */ }

  loadDashboard();
  setInterval(refreshStatusOnly, 5000);
  setInterval(() => {
    if (document.visibilityState === "visible") loadDashboard();
  }, 30000);
})();
