// BuildAnything Mission Control - Zero-build ES Module SPA
// AI-First Engineering Platform with Human High-Authority Observer & Workflow Authoring Controls

const state = {
  projects: [],
  projectId: null,
  workflow: null,
  files: [],
  filePath: "",
  activeTab: "overview",
  activityFilter: "all",
  mentorOpen: true,
  mentorDeptFilter: "all",
  sse: null,
};

const $ = (sel) => document.querySelector(sel);
const $$ = (sel) => Array.from(document.querySelectorAll(sel));

function esc(str) {
  return String(str ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function toast(msg, isError = false) {
  const el = $("#toast");
  el.textContent = msg;
  el.style.borderColor = isError ? "var(--red)" : "var(--cyan)";
  el.classList.remove("hidden");
  clearTimeout(toast._t);
  toast._t = setTimeout(() => el.classList.add("hidden"), 4200);
}

async function api(path, opts = {}) {
  const res = await fetch(path, {
    headers: { "Content-Type": "application/json", ...(opts.headers || {}) },
    ...opts,
  });
  const text = await res.text();
  let data = {};
  try { data = text ? JSON.parse(text) : {}; } catch { data = { raw: text }; }
  if (!res.ok) {
    throw new Error(data.detail || data.error || `HTTP ${res.status}`);
  }
  return data;
}

// ---- Navigation ----
$$(".nav-item").forEach((btn) => {
  btn.addEventListener("click", () => {
    state.activeTab = btn.dataset.tab;
    $$(".nav-item").forEach((b) => b.classList.toggle("active", b === btn));
    $$(".tab-panel").forEach((p) => p.classList.toggle("active", p.id === `tab-${state.activeTab}`));
    if (state.activeTab === "files" && state.projectId) loadFiles();
  });
});

$$(".filter-btn").forEach((btn) => {
  btn.addEventListener("click", () => {
    state.activityFilter = btn.dataset.filter;
    $$(".filter-btn").forEach((b) => b.classList.toggle("active", b === btn));
    renderActivity();
  });
});

// ---- Load Projects & Project Workflow ----
async function loadProjects(preferredId = null) {
  const list = await api("/api/projects");
  state.projects = Array.isArray(list) ? list : (list.projects || []);
  const sel = $("#projectSelect");
  sel.innerHTML = "";
  if (!state.projects.length) {
    sel.innerHTML = '<option value="">No projects yet</option>';
    state.projectId = null;
    await loadConnectorsStandalone();
    return;
  }
  for (const p of state.projects) {
    const opt = document.createElement("option");
    opt.value = p.id;
    opt.textContent = `${p.name} (${p.id})`;
    sel.appendChild(opt);
  }
  const qsProj = new URLSearchParams(window.location.search).get("project");
  const nextId =
    preferredId && state.projects.some((p) => p.id === preferredId)
      ? preferredId
      : qsProj && state.projects.some((p) => p.id === qsProj)
      ? qsProj
      : state.projectId && state.projects.some((p) => p.id === state.projectId)
      ? state.projectId
      : state.projects[0].id;
  state.projectId = nextId;
  sel.value = nextId;
  await refreshAll();
  connectSSE();
}

async function loadConnectorsStandalone() {
  try {
    const [bRes, cRes] = await Promise.all([api("/api/services/bridges"), api("/api/connections/enriched")]);
    state.workflow = {
      policy: { auto_connect_bridges: bRes.auto_connect, paused: false, mode: "ai_first" },
      bridges: bRes.bridges || [],
      connections: cRes.connections || [],
      trusts: cRes.trusts || [],
      directives: [],
      activity: [],
      status: null,
      pending: { count: 0, records: [] },
    };
    renderAll();
    $("#sseDot").className = "dot dot-live";
    $("#sseLabel").textContent = "API Ready";
  } catch (err) {
    $("#sseDot").className = "dot dot-err";
    $("#sseLabel").textContent = "API Offline";
    toast(err.message, true);
  }
}

async function refreshAll() {
  if (!state.projectId) return loadConnectorsStandalone();
  try {
    state.workflow = await api(`/api/projects/${encodeURIComponent(state.projectId)}/workflow`);
    renderAll();
  } catch (err) {
    toast(`Load error: ${err.message}`, true);
  }
}

function connectSSE() {
  if (state.sse) {
    state.sse.close();
    state.sse = null;
  }
  if (!state.projectId) return;
  const dot = $("#sseDot");
  const label = $("#sseLabel");
  dot.className = "dot dot-idle";
  label.textContent = "Connecting...";

  const es = new EventSource(`/api/projects/${encodeURIComponent(state.projectId)}/events/stream`);
  state.sse = es;
  es.addEventListener("update", (ev) => {
    dot.className = "dot dot-live";
    label.textContent = "Live Stream";
    try {
      const payload = JSON.parse(ev.data);
      if (state.workflow) {
        state.workflow.status = payload.status;
        state.workflow.policy = payload.policy;
        if (payload.cobuilder) state.workflow.cobuilder = payload.cobuilder;
        if (payload.mentor) state.workflow.mentor = payload.mentor;
        state.workflow.activity = payload.activity;
        renderAll();
      } else {
        refreshAll();
      }
    } catch { /* ignore */ }
  });
  es.onopen = () => {
    dot.className = "dot dot-live";
    label.textContent = "Live Stream";
  };
  es.onerror = () => {
    dot.className = "dot dot-idle";
    label.textContent = "Reconnecting...";
  };
}

// ---- Render Everything ----
function renderAll() {
  const wf = state.workflow;
  if (!wf) return;
  const st = wf.status;
  const pol = wf.policy || {};

  // Header
  const gProf = (pol.gate_profile || st?.gateProfile || "strict").toUpperCase();
  const bMode = (pol.builder_mode || st?.builderMode || "hybrid").replace("_", " ").toUpperCase();
  $("#hdrGate").textContent = st ? `${st.currentGate} | ${gProf}` : "-";
  const cachePct = st?.telemetry?.cacheHitRate != null ? `${Math.round(st.telemetry.cacheHitRate * 100)}%` : "-";
  $("#hdrSpend").textContent = st ? `$${Number(st.spentUsd || 0).toFixed(2)} / $${Number(st.limitUsd || 20).toFixed(0)} | ${cachePct}` : "-";
  const gpBadge = $("#ovGateProfileBadge");
  if (gpBadge) {
    gpBadge.textContent = gProf;
    gpBadge.className = `badge ${gProf === "RAPID" ? "badge-green" : gProf === "ADVISORY" ? "badge-amber" : "badge-cyan"}`;
  }
  const bmBadge = $("#ovBuilderModeBadge");
  if (bmBadge) bmBadge.textContent = bMode;

  const autoOn = pol.auto_connect_bridges !== false;
  $("#hdrAutoConnect").textContent = autoOn ? "ON" : "MANUAL";
  $("#btnAutoConnectTop").classList.toggle("off", !autoOn);
  $("#bridgeAutoBadge").textContent = autoOn ? "Auto-Connect: ON" : "Auto-Connect: MANUAL APPROVAL";
  $("#bridgeAutoBadge").className = `badge ${autoOn ? "badge-cyan" : "badge-amber"}`;

  const paused = Boolean(pol.paused);
  $("#btnPauseTop").textContent = paused ? "Resume HQ" : "Pause HQ";
  $("#btnPauseTop").className = `btn ${paused ? "btn-success" : "btn-warn"}`;

  // Sidebar counters
  $("#cntDirectives").textContent = (wf.directives || []).length;
  const connCount = (wf.connections || []).filter((c) => c.state === "connected").length;
  $("#cntConnectors").textContent = connCount;
  $("#cntEvents").textContent = st?.eventCount ?? (wf.activity || []).length;
  const revCount = (wf.pending?.count || 0) + (st?.openQuestions?.length || 0);
  $("#cntReview").textContent = revCount;

  renderOverview();
  renderWorkflowTab();
  renderConnectorsTab();
  renderActivity();
  renderReviewTab();
  renderMentor();
}

function renderOverview() {
  const st = state.workflow?.status;
  if (!st) return;
  $("#ovProjectName").textContent = st.name || st.id;
  $("#ovProjectAim").textContent = st.aim || "";
  $("#ovNextAction").textContent = `Next AI action: ${st.nextAction || "idle"}`;

  const d = st.deliverables || {};
  $("#ovDeliverablesSummary").textContent =
    `${d.parts || 0} parts | ${d.components || 0} components | ${d.nets || 0} nets | ${(d.devices || []).length} devices | ${d.simulationRuns || 0} sim runs`;

  // Gate Rail
  const rail = $("#gateRail");
  rail.innerHTML = "";
  for (const g of st.gates || []) {
    const isCur = g.id === st.currentGate;
    const div = document.createElement("div");
    div.className = `gate-node ${g.approved ? "approved" : ""} ${isCur ? "current" : ""}`;
    div.innerHTML = `
      <div class="gate-id"><span>${esc(g.id)}</span><span>${g.approved ? "OK" : isCur ? "ACT" : "--"}</span></div>
      <div class="gate-name">${esc(g.name)}</div>
    `;
    div.title = `Click to inspect ${g.id} gate report`;
    div.addEventListener("click", () => inspectGateReport(g.id));
    rail.appendChild(div);
  }

  // Departments + Service Nodes
  const spendBy = st.telemetry?.spendByArea || {};
  const grid = $("#deptGrid");
  grid.innerHTML = "";
  for (const dept of st.team || []) {
    const spent = Number(spendBy[dept] || 0).toFixed(2);
    const card = document.createElement("div");
    card.className = "dept-card";
    card.innerHTML = `
      <div class="dept-head">
        <span class="dept-name">${esc(dept)}</span>
        <span class="badge badge-muted">$${spent}</span>
      </div>
      <div class="muted small">Active on team | AI-driven with human override</div>
      <div class="btn-row">
        <button class="btn btn-sm btn-secondary" data-cmd-dept="${esc(dept)}">Command</button>
      </div>
    `;
    card.querySelector("[data-cmd-dept]").addEventListener("click", () => {
      $("#cmdDept").value = dept;
      $$('.nav-item[data-tab="workflow"]')[0].click();
      $("#cmdMessage").focus();
    });
    grid.appendChild(card);
  }
  // External Service Node card
  const extConns = (state.workflow.connections || []).filter((c) => c.state === "connected");
  const svcCard = document.createElement("div");
  svcCard.className = "dept-card";
  svcCard.style.borderColor = "var(--border-strong)";
  svcCard.innerHTML = `
    <div class="dept-head">
      <span class="dept-name">External Service (MCP Factory)</span>
      <span class="badge badge-cyan">${extConns.length} live</span>
    </div>
    <div class="muted small">${extConns.map((c) => esc(c.id)).join(", ") || "Ready to create & auto-connect any app MCP"}</div>
    <div class="btn-row">
      <button class="btn btn-sm btn-primary" id="btnGoConnectors">Manage Connectors</button>
    </div>
  `;
  svcCard.querySelector("#btnGoConnectors").addEventListener("click", () => $$('.nav-item[data-tab="connectors"]')[0].click());
  grid.appendChild(svcCard);

  // Blockers
  const blockers = st.blockers || [];
  $("#ovBlockerCount").textContent = `${blockers.length} blocker${blockers.length === 1 ? "" : "s"}`;
  const bl = $("#blockerList");
  if (!blockers.length) {
    bl.innerHTML = '<div class="item-card connected"><div class="item-title">All checks clear for current gate!</div><div class="muted small">Ready for AI or Human gate approval.</div></div>';
  } else {
    bl.innerHTML = blockers
      .map(
        (b) => `
      <div class="item-card waiting">
        <div class="item-head">
          <span class="badge ${b.owner === "You" ? "badge-cyan" : "badge-amber"}">${esc(b.owner)}</span>
        </div>
        <div class="small">${esc(b.text)}</div>
      </div>`
      )
      .join("");
  }

  // External-AI Co-Builder Activity Card
  const cb = state.workflow?.cobuilder || { totalEvents: 0, recent: [] };
  const cbCnt = $("#ovCobuilderCount");
  if (cbCnt) cbCnt.textContent = `${cb.totalEvents || 0} event${cb.totalEvents === 1 ? "" : "s"}`;
  const cbList = $("#cobuilderList");
  if (cbList) {
    const items = cb.recent || [];
    if (!items.length) {
      cbList.innerHTML = '<div class="muted small">No external AI Co-Builder steps logged yet. External agents (Antigravity / MCP / CLI) can call <code>cobuilder_tool</code> to build directly in-the-loop with $0 inner LLM cost.</div>';
    } else {
      cbList.innerHTML = items
        .slice(0, 12)
        .map((it) => {
          const badgeCls = it.status === "fail" ? "badge-red" : it.status === "pass" || it.kind === "deliverable" ? "badge-green" : "badge-cyan";
          const filesHtml = (it.files || []).length
            ? `<div class="small muted">Files: ${(it.files || []).map((f) => `<code>${esc(f)}</code>`).join(" ")}</div>`
            : "";
          return `
          <div class="item-card ${it.status === "fail" ? "rejected" : "connected"}">
            <div class="item-head">
              <div>
                <span class="item-title">${esc(it.title)}</span>
                <span class="badge ${badgeCls}">${esc(it.kind)} | ${esc(it.status)}</span>
                <span class="badge badge-muted">${esc(it.department)} | ${esc(it.by)}</span>
              </div>
              <span class="muted small">${esc((it.at || "").slice(11, 19))}</span>
            </div>
            ${it.summary ? `<div class="small">${esc(it.summary)}</div>` : ""}
            ${filesHtml}
          </div>`;
        })
        .join("");
    }
  }
}

function renderWorkflowTab() {
  const pol = state.workflow?.policy || {};
  $("#polMode").value = pol.mode || "ai_first";
  if ($("#polGateProfile")) $("#polGateProfile").value = pol.gate_profile || "strict";
  if ($("#polBuilderMode")) $("#polBuilderMode").value = pol.builder_mode || "hybrid";
  $("#polStopGate").value = pol.stop_before_gate ?? "G5";
  $("#polMaxSpend").value = pol.max_spend_usd ?? 20;
  $("#polFindings").value = pol.auto_decide_findings || "fix_high_med";
  $("#polAutoBridges").checked = pol.auto_connect_bridges !== false;
  $("#polAutoSkills").checked = Boolean(pol.auto_approve_skills);
  $("#polAutoConfirm").checked = pol.auto_confirm_verified !== false;
  $("#polPaused").checked = Boolean(pol.paused);

  const list = $("#directiveList");
  const dirs = state.workflow?.directives || [];
  if (!dirs.length) {
    list.innerHTML = '<div class="muted small">No custom directives yet. Add a workflow guardrail above-departments automatically read it on every run.</div>';
    return;
  }
  list.innerHTML = "";
  for (const d of dirs) {
    const el = document.createElement("div");
    el.className = `item-card ${d.authority === "human" ? "human-lock" : ""}`;
    el.innerHTML = `
      <div class="item-head">
        <div>
          <span class="item-title">${esc(d.title)}</span>
          <span class="badge ${d.authority === "human" ? "badge-cyan" : "badge-purple"}">${esc(d.authority)}</span>
          ${d.locked ? '<span class="badge badge-amber">LOCKED</span>' : ""}
          <span class="badge badge-muted">${esc(d.target)} | ${esc(d.stage)} | P${d.priority}</span>
          ${!d.enabled ? '<span class="badge badge-red">DISABLED</span>' : ""}
        </div>
        <div class="btn-row">
          <button class="btn btn-sm btn-secondary" data-toggle="${esc(d.id)}">${d.enabled ? "Disable" : "Enable"}</button>
          <button class="btn btn-sm btn-danger" data-del="${esc(d.id)}">Delete</button>
        </div>
      </div>
      <div class="small">${esc(d.instruction)}</div>
    `;
    el.querySelector("[data-toggle]").addEventListener("click", async () => {
      try {
        await api(`/api/projects/${encodeURIComponent(state.projectId)}/workflow/directives`, {
          method: "POST",
          body: JSON.stringify({ ...d, enabled: !d.enabled, actor: "human" }),
        });
        toast(`Directive ${d.enabled ? "disabled" : "enabled"}.`);
        await refreshAll();
      } catch (err) { toast(err.message, true); }
    });
    el.querySelector("[data-del]").addEventListener("click", async () => {
      try {
        await api(`/api/projects/${encodeURIComponent(state.projectId)}/workflow/directives/${encodeURIComponent(d.id)}`, { method: "DELETE" });
        toast("Directive removed.");
        await refreshAll();
      } catch (err) { toast(err.message, true); }
    });
    list.appendChild(el);
  }
}

function renderConnectorsTab() {
  const conns = state.workflow?.connections || [];
  const bridges = state.workflow?.bridges || [];
  $("#connSummary").textContent = `${conns.filter((c) => c.state === "connected").length} connected / ${conns.length} total`;
  $("#bridgeSummary").textContent = `${bridges.length} authored bridge${bridges.length === 1 ? "" : "s"}`;

  // Connections List
  const cList = $("#connectionsList");
  if (!conns.length) {
    cList.innerHTML = '<div class="muted small">No connectors yet. Ask External Service above to create and auto-connect any app!</div>';
  } else {
    cList.innerHTML = "";
    for (const c of conns) {
      const card = document.createElement("div");
      card.className = `item-card ${c.state === "connected" ? "connected" : "waiting"}`;
      const ops = c.operations || [];
      const readOps = ops.filter((o) => !o.writes);
      const missing = c.missing_keys || [];
      card.innerHTML = `
        <div class="item-head">
          <div>
            <span class="item-title">${esc(c.name || c.id)}</span>
            <span class="badge ${c.state === "connected" ? "badge-green" : "badge-amber"}">${esc(c.state)}</span>
            <span class="badge badge-muted">${esc(c.kind || "mcp")}</span>
          </div>
          <div class="btn-row">
            ${c.state !== "connected" ? `<button class="btn btn-sm btn-success" data-approve-conn="${esc(c.id)}">Approve</button>` : ""}
            <button class="btn btn-sm btn-danger" data-rm-conn="${esc(c.id)}">Remove</button>
          </div>
        </div>
        <div class="muted small">${esc(c.summary || "")}</div>
        <div class="small"><strong>Departments:</strong> ${(c.departments || []).map(esc).join(", ") || "-"}</div>
        <div class="small"><strong>Operations:</strong> ${ops.map((o) => `<code>${esc(o.name)}${o.writes ? "*" : ""}</code>`).join(" ") || "-"}</div>
        ${missing.length ? `<div class="small" style="color:var(--amber)"><strong>Missing config fields:</strong> ${missing.map(esc).join(", ")}</div>` : ""}
      `;

      // Auth/Config Fields Editor
      if ((c.fields || []).length && c.state === "connected") {
        const box = document.createElement("div");
        box.className = "sub-box";
        box.innerHTML = '<div class="small"><strong>Configure Connector Keys / Paths (saved in keyring):</strong></div>';
        for (const f of c.fields) {
          const row = document.createElement("div");
          row.className = "key-row";
          row.innerHTML = `
            <span class="small" title="${esc(f.where || "")}">${esc(f.label || f.id)} <code>(${esc(f.id.toUpperCase())})</code></span>
            <input type="${f.secret ? "password" : "text"}" class="input input-sm" style="width:100%" placeholder="${esc(f.where || f.id)}" />
            <button class="btn btn-sm btn-secondary">Save</button>
          `;
          row.querySelector("button").addEventListener("click", async () => {
            const val = row.querySelector("input").value.trim();
            if (!val) return toast("Enter a value first.", true);
            try {
              await api(`/api/connections/${encodeURIComponent(c.id)}/key`, {
                method: "POST",
                body: JSON.stringify({ field: f.id, value: val }),
              });
              row.querySelector("input").value = "";
              toast(`Saved ${f.id} for ${c.id}.`);
              await refreshAll();
            } catch (err) { toast(err.message, true); }
          });
          box.appendChild(row);
        }
        card.appendChild(box);
      }

      // Quick Read-Only Test Call Playground
      if (c.state === "connected" && readOps.length) {
        const play = document.createElement("div");
        play.className = "sub-box";
        play.innerHTML = `
          <div class="btn-row">
            <select class="input input-sm" style="width:auto">${readOps.map((o) => `<option value="${esc(o.name)}">${esc(o.name)}</option>`).join("")}</select>
            <input class="input input-sm" style="flex:1" value="{}" placeholder='{"param":"value"}' />
            <button class="btn btn-sm btn-primary">Test Call</button>
          </div>
          <pre class="code-out hidden" style="max-height:140px"></pre>
        `;
        play.querySelector("button").addEventListener("click", async () => {
          const op = play.querySelector("select").value;
          const out = play.querySelector("pre");
          let params = {};
          try { params = JSON.parse(play.querySelector("input").value || "{}"); } catch { return toast("Invalid JSON params", true); }
          out.classList.remove("hidden");
          out.textContent = "Calling...";
          try {
            const res = await api(`/api/connections/${encodeURIComponent(c.id)}/call`, {
              method: "POST",
              body: JSON.stringify({ project_id: state.projectId, operation: op, params }),
            });
            out.textContent = JSON.stringify(res, null, 2);
          } catch (err) { out.textContent = `Error: ${err.message}`; }
        });
        card.appendChild(play);
      }

      const appBtn = card.querySelector("[data-approve-conn]");
      if (appBtn) {
        appBtn.addEventListener("click", async () => {
          try {
            await api(`/api/connections/${encodeURIComponent(c.id)}/decide`, { method: "POST", body: JSON.stringify({ approve: true, reason: "Approved in GUI" }) });
            toast(`Approved ${c.id}.`);
            await refreshAll();
          } catch (err) { toast(err.message, true); }
        });
      }
      card.querySelector("[data-rm-conn]").addEventListener("click", async () => {
        try {
          await api(`/api/connections/${encodeURIComponent(c.id)}/remove`, { method: "DELETE" });
          toast(`Removed ${c.id}.`);
          await refreshAll();
        } catch (err) { toast(err.message, true); }
      });
      cList.appendChild(card);
    }
  }

  // Bridges List
  const bList = $("#bridgesList");
  if (!bridges.length) {
    bList.innerHTML = '<div class="muted small">No custom FastMCP bridges authored yet.</div>';
  } else {
    bList.innerHTML = "";
    for (const b of bridges) {
      const card = document.createElement("div");
      const cls = b.status === "approved" ? "connected" : b.status === "rejected" ? "rejected" : "waiting";
      const auditOk = b.audit?.ok;
      const revOk = b.review?.verdict === "pass" && b.review?.safe;
      card.className = `item-card ${cls}`;
      card.innerHTML = `
        <div class="item-head">
          <div>
            <span class="item-title">${esc(b.name || b.id)}</span>
            <span class="badge ${b.status === "approved" ? "badge-green" : b.status === "rejected" ? "badge-red" : "badge-amber"}">${esc(b.status)}</span>
            <span class="badge ${auditOk ? "badge-green" : "badge-red"}">AST ${auditOk ? "PASS" : "FAIL"}</span>
            <span class="badge ${revOk ? "badge-green" : "badge-amber"}">Review ${esc(b.review?.verdict || "pending")}</span>
          </div>
          <div class="btn-row">
            <button class="btn btn-sm btn-secondary" data-code="${esc(b.id)}">Inspect Code</button>
            ${b.status !== "approved" ? `<button class="btn btn-sm btn-primary" data-autoconn="${esc(b.id)}">Auto-Connect</button>` : ""}
            ${b.status !== "approved" ? `<button class="btn btn-sm btn-success" data-approve-brg="${esc(b.id)}">Human Approve</button>` : ""}
            ${b.status === "approved" ? `<button class="btn btn-sm btn-danger" data-revoke-brg="${esc(b.id)}">Revoke</button>` : ""}
          </div>
        </div>
        <div class="muted small">${esc(b.summary || "")}</div>
        <div class="small"><strong>By:</strong> ${esc(b.decision?.by || b.proposed_by || "-")} | <strong>Hash:</strong> <code>${esc(b.hash || "")}</code></div>
      `;
      card.querySelector("[data-code]").addEventListener("click", async () => {
        try {
          const all = await api("/api/services/bridges");
          const item = (all.bridges || []).find((x) => x.id === b.id);
          openInspectModal(`Bridge: ${b.id}`, JSON.stringify(item, null, 2));
        } catch (err) { toast(err.message, true); }
      });
      const acBtn = card.querySelector("[data-autoconn]");
      if (acBtn) {
        acBtn.addEventListener("click", async () => {
          try {
            const res = await api(`/api/services/bridges/${encodeURIComponent(b.id)}/auto-connect`, { method: "POST", body: "{}" });
            toast(res.connected ? `Auto-connected ${b.id}!` : (res.reason || "Could not auto-connect."), !res.connected);
            await refreshAll();
          } catch (err) { toast(err.message, true); }
        });
      }
      const apBtn = card.querySelector("[data-approve-brg]");
      if (apBtn) {
        apBtn.addEventListener("click", async () => {
          try {
            await api(`/api/services/bridges/${encodeURIComponent(b.id)}/decide`, {
              method: "POST",
              body: JSON.stringify({ approve: true, reason: "Approved by human in Mission Control GUI" }),
            });
            toast(`Approved & connected ${b.id}.`);
            await refreshAll();
          } catch (err) { toast(err.message, true); }
        });
      }
      const rvBtn = card.querySelector("[data-revoke-brg]");
      if (rvBtn) {
        rvBtn.addEventListener("click", async () => {
          try {
            await api(`/api/services/bridges/${encodeURIComponent(b.id)}/revoke`, {
              method: "POST",
              body: JSON.stringify({ reason: "Revoked by human override in Mission Control GUI" }),
            });
            toast(`Revoked ${b.id}.`);
            await refreshAll();
          } catch (err) { toast(err.message, true); }
        });
      }
      bList.appendChild(card);
    }
  }
}

function renderActivity() {
  const st = state.workflow?.status;
  const spendBy = st?.telemetry?.spendByArea || {};
  const maxSpend = Math.max(0.01, ...Object.values(spendBy).map(Number));
  $("#spendBars").innerHTML = Object.entries(spendBy)
    .sort((a, b) => b[1] - a[1])
    .map(
      ([area, usd]) => `
      <div class="spend-item">
        <div class="item-head"><span class="small"><strong>${esc(area)}</strong></span><span class="small">$${Number(usd).toFixed(3)}</span></div>
        <div class="spend-bar-track"><div class="spend-bar-fill" style="width:${Math.min(100, (Number(usd) / maxSpend) * 100)}%"></div></div>
      </div>`
    )
    .join("") || '<div class="muted small">No AI spend recorded yet.</div>';

  const events = (state.workflow?.activity || []).filter((e) => {
    if (state.activityFilter === "cobuilder") return e.kind.startsWith("cobuilder.");
    if (state.activityFilter === "agents") return ["spend.recorded", "report.filed", "dept.message", "command.sent"].includes(e.kind);
    if (state.activityFilter === "connectors") return e.kind.startsWith("conn.") || e.kind.startsWith("mcp_bridge.") || e.kind === "bridges.auto_set";
    if (state.activityFilter === "workflow") return e.kind.startsWith("workflow.") || e.kind.startsWith("gate.") || e.kind === "hq.paused";
    return true;
  });

  const explainableKinds = new Set([
    "cobuilder.deliverable", "cobuilder.test_result", "cobuilder.completed",
    "gate.approved", "hq.finished", "dept.message", "protocol.report",
  ]);
  const feedEl = $("#activityFeed");
  feedEl.innerHTML = events
    .map((e) => {
      const t = (e.at || "").slice(11, 19);
      const canExplain = e.id && explainableKinds.has(e.kind);
      return `
      <div class="ev-row">
        <span class="ev-time">${esc(t)}</span>
        <span class="ev-kind">${esc(e.kind)}</span>
        <span>${esc(e.summary)}</span>
        ${canExplain ? `<button class="btn btn-xs btn-purple" data-explain-ev="${esc(e.id)}">Explain</button>` : `<span></span>`}
      </div>`;
    })
    .join("") || '<div class="muted small">No matching events yet.</div>';

  feedEl.querySelectorAll("[data-explain-ev]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const evId = btn.dataset.explainEv;
      if (!state.projectId || !evId) return;
      btn.disabled = true;
      btn.textContent = "...";
      setMentorOpen(true);
      try {
        const res = await api(`/api/projects/${encodeURIComponent(state.projectId)}/mentor/explain`, {
          method: "POST",
          body: JSON.stringify({ event_id: evId, force: true }),
        });
        if (state.workflow) state.workflow.mentor = res;
        renderMentor();
        toast("Mentor explained event.");
      } catch (err) {
        toast(err.message, true);
      } finally {
        btn.disabled = false;
        btn.textContent = "Explain";
      }
    });
  });
}

// ---- Parallel Interactive Mentor Panel ----
function setMentorOpen(open) {
  state.mentorOpen = Boolean(open);
  const drawer = $("#mentorDrawer");
  const toggleBtn = $("#btnMentorToggle");
  if (drawer) drawer.classList.toggle("collapsed", !state.mentorOpen);
  if (toggleBtn) toggleBtn.classList.toggle("active", state.mentorOpen);
}

function deptOutlineClass(dept) {
  const d = String(dept || "").toLowerCase();
  if (d.includes("mech")) return "dept-mechanical";
  if (d.includes("elec")) return "dept-electrical";
  if (d.includes("soft")) return "dept-software";
  if (d.includes("gate")) return "dept-gate";
  return "dept-cobuilder";
}

function deptBadgeClass(dept) {
  const d = String(dept || "").toLowerCase();
  if (d.includes("mech")) return "badge-cyan";
  if (d.includes("elec")) return "badge-amber";
  if (d.includes("soft")) return "badge-cyan";
  if (d.includes("gate")) return "badge-green";
  return "badge-purple";
}

async function jumpToDeliverableFile(relPath) {
  state.activeTab = "files";
  $$(".nav-item").forEach((b) => b.classList.toggle("active", b.dataset.tab === "files"));
  $$(".tab-panel").forEach((p) => p.classList.toggle("active", p.id === "tab-files"));
  const dir = relPath.includes("/") ? relPath.slice(0, relPath.lastIndexOf("/")) : "";
  await loadFiles(dir);
  await previewFile(relPath, null);
}

async function askMentorQuestion(question, noteId = "") {
  if (!state.projectId || !question.trim()) return;
  try {
    const res = await api(`/api/projects/${encodeURIComponent(state.projectId)}/mentor/ask`, {
      method: "POST",
      body: JSON.stringify({ question: question.trim(), note_id: noteId }),
    });
    if (res.mentor && state.workflow) {
      state.workflow.mentor = res.mentor;
      renderMentor();
    }
    toast("Mentor answered.");
  } catch (err) {
    toast(err.message, true);
  }
}

function renderMentor() {
  const m = state.workflow?.mentor;
  const feed = $("#mentorFeed");
  if (!feed) return;
  if (!m) {
    $("#hdrMentorCount").textContent = "0";
    $("#mentorPendingCnt").textContent = "0";
    feed.innerHTML = '<div class="muted small">Select a project to inspect live Mentor explanations.</div>';
    return;
  }

  const cfg = m.config || {};
  const notes = m.notes || [];
  const generalQa = m.generalQa || [];
  $("#hdrMentorCount").textContent = String(notes.length);
  $("#mentorPendingCnt").textContent = String(m.unexplainedCount || 0);

  const autoOn = cfg.enabled !== false && cfg.auto_explain !== false;
  const autoBtn = $("#btnMentorAuto");
  if (autoBtn) {
    autoBtn.textContent = autoOn ? "Auto: ON" : "Auto: OFF";
    autoBtn.classList.toggle("off", !autoOn);
  }
  $$(".depth-btn").forEach((b) => b.classList.toggle("active", b.dataset.depth === (cfg.depth || "plain")));
  $$("#mentorDeptFilters .m-filter").forEach((b) => b.classList.toggle("active", b.dataset.mdept === state.mentorDeptFilter));

  const filtered = notes.filter((n) => {
    if (state.mentorDeptFilter === "all") return true;
    return String(n.department || "").toLowerCase() === state.mentorDeptFilter.toLowerCase();
  });

  feed.innerHTML = "";

  // Show recent general Q&A at top if any exist
  if (generalQa.length) {
    const qaWrap = document.createElement("div");
    qaWrap.className = "mentor-card";
    qaWrap.innerHTML = `
      <div class="mentor-card-head">
        <span class="badge badge-purple">Project Q&amp;A</span>
        <span class="muted small">${generalQa.length} exchange(s)</span>
      </div>
      <div class="mentor-qa-list">
        ${generalQa.slice(-4).reverse().map((q) => `
          <div class="qa-bubble">
            <div class="qa-q">Q: ${esc(q.question)}</div>
            <div class="qa-a">${esc(q.answer)}</div>
          </div>
        `).join("")}
      </div>
    `;
    feed.appendChild(qaWrap);
  }

  if (!filtered.length) {
    const empty = document.createElement("div");
    empty.className = "mentor-card";
    empty.innerHTML = `
      <div class="mentor-headline">No Mentor notes ${state.mentorDeptFilter !== "all" ? `for ${esc(state.mentorDeptFilter)}` : "yet"}</div>
      <p class="muted small">
        Whenever a department finishes a task, Mentor automatically runs in parallel to explain what was done and why.
        ${m.unexplainedCount ? `There are <strong>${m.unexplainedCount}</strong> completed task(s) ready to explain now.` : ""}
      </p>
      ${m.unexplainedCount ? `<div class="btn-row"><button class="btn btn-sm btn-purple" id="btnMentorEmptyExplain">Explain Recent Tasks Now</button></div>` : ""}
    `;
    feed.appendChild(empty);
    empty.querySelector("#btnMentorEmptyExplain")?.addEventListener("click", () => $("#btnMentorBackfill")?.click());
    return;
  }

  for (const n of filtered) {
    const card = document.createElement("article");
    card.className = `mentor-card ${deptOutlineClass(n.department)}`;
    const t = (n.at || "").slice(11, 19);
    const depthLabel = (n.depth || "plain").replace("_", " ");
    card.innerHTML = `
      <div class="mentor-card-head">
        <div class="btn-row">
          <span class="badge ${deptBadgeClass(n.department)}">${esc(n.department)}</span>
          <span class="badge badge-muted">${esc(depthLabel)}</span>
        </div>
        <div class="btn-row">
          <span class="ev-time">${esc(t)}</span>
          ${n.triggerEventId ? `<button class="btn btn-xs btn-ghost" data-reexplain="${esc(n.triggerEventId)}" title="Re-explain at current depth">Redo</button>` : ""}
        </div>
      </div>

      <div class="mentor-headline">${esc(n.headline)}</div>

      ${(n.whatHappened || []).length ? `
        <ul class="mentor-bullets">
          ${n.whatHappened.map((b) => `<li>${esc(b)}</li>`).join("")}
        </ul>` : ""}

      <div class="mentor-reason">
        <div class="mentor-reason-label">Why | Reasoning</div>
        <div>${esc(n.reasoning)}</div>
      </div>

      ${(n.concepts || []).length ? `
        <div class="chip-row">
          ${n.concepts.map((c) => `<button class="concept-chip" data-concept="${esc(c)}" title="Click to ask Mentor about this concept">${esc(c)}</button>`).join("")}
        </div>` : ""}

      ${(n.files || []).length ? `
        <div class="chip-row">
          ${n.files.slice(0, 6).map((f) => `<button class="file-chip" data-file="${esc(f)}" title="Open in Deliverables & Visuals">${esc(f.split("/").pop())}</button>`).join("")}
        </div>` : ""}

      ${n.watchOut ? `<div class="mentor-watch"><strong>Watch out:</strong> ${esc(n.watchOut)}</div>` : ""}

      ${(n.qa || []).length ? `
        <div class="mentor-qa-list">
          ${n.qa.map((q) => `
            <div class="qa-bubble">
              <div class="qa-q">Q: ${esc(q.question)}</div>
              <div class="qa-a">${esc(q.answer)}</div>
            </div>
          `).join("")}
        </div>` : ""}

      <form class="mentor-inline-ask" data-note-id="${esc(n.id)}">
        <input class="input" placeholder="Ask Mentor about this step..." />
        <button type="submit" class="btn btn-xs btn-purple">Ask</button>
      </form>
    `;

    card.querySelector("[data-reexplain]")?.addEventListener("click", async (ev) => {
      const btn = ev.currentTarget;
      btn.disabled = true;
      try {
        const res = await api(`/api/projects/${encodeURIComponent(state.projectId)}/mentor/explain`, {
          method: "POST",
          body: JSON.stringify({ event_id: n.triggerEventId, force: true, depth: cfg.depth || "plain" }),
        });
        if (state.workflow) state.workflow.mentor = res;
        renderMentor();
        toast(`Re-explained at ${depthLabel} depth.`);
      } catch (err) { toast(err.message, true); }
      finally { btn.disabled = false; }
    });

    card.querySelectorAll("[data-concept]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        btn.disabled = true;
        await askMentorQuestion(`Explain "${btn.dataset.concept}" and why we used it here.`, n.id);
      });
    });

    card.querySelectorAll("[data-file]").forEach((btn) => {
      btn.addEventListener("click", () => jumpToDeliverableFile(btn.dataset.file));
    });

    card.querySelector(".mentor-inline-ask").addEventListener("submit", async (e) => {
      e.preventDefault();
      const form = e.currentTarget;
      const inp = form.querySelector("input");
      const btn = form.querySelector("button");
      const q = inp.value.trim();
      if (!q) return;
      btn.disabled = true;
      btn.textContent = "...";
      try {
        await askMentorQuestion(q, n.id);
        inp.value = "";
      } finally {
        btn.disabled = false;
        btn.textContent = "Ask";
      }
    });

    feed.appendChild(card);
  }
}

function renderReviewTab() {
  const recs = state.workflow?.pending?.records || [];
  $("#revPendingCount").textContent = recs.length;
  const rList = $("#pendingRecordsList");
  if (!recs.length) {
    rList.innerHTML = '<div class="muted small">No pending records awaiting confirmation.</div>';
  } else {
    rList.innerHTML = "";
    for (const r of recs.slice(0, 40)) {
      const div = document.createElement("div");
      div.className = "item-card waiting";
      div.innerHTML = `
        <div class="item-head">
          <span><span class="badge badge-cyan">${esc(r.type)}</span> <code>${esc(r.id)}</code></span>
          <div class="btn-row">
            <button class="btn btn-sm btn-success" data-ok="${esc(r.id)}">Confirm</button>
            <button class="btn btn-sm btn-danger" data-no="${esc(r.id)}">Reject</button>
          </div>
        </div>
        <div class="small">${esc(r.summary || JSON.stringify(r.fields || {}))}</div>
      `;
      div.querySelector("[data-ok]").addEventListener("click", async () => {
        try {
          await api(`/api/projects/${encodeURIComponent(state.projectId)}/records/confirm-batch`, {
            method: "POST", body: JSON.stringify({ ids: [r.id], only_verified: false, actor: "human" }),
          });
          toast(`Confirmed ${r.id}`);
          await refreshAll();
        } catch (err) { toast(err.message, true); }
      });
      div.querySelector("[data-no]").addEventListener("click", async () => {
        try {
          await api(`/api/projects/${encodeURIComponent(state.projectId)}/records/reject-batch`, {
            method: "POST", body: JSON.stringify({ ids: [r.id], actor: "human" }),
          });
          toast(`Rejected ${r.id}`);
          await refreshAll();
        } catch (err) { toast(err.message, true); }
      });
      rList.appendChild(div);
    }
  }

  const qs = state.workflow?.status?.openQuestions || [];
  $("#revQuestionCount").textContent = qs.length;
  $("#openQuestionsList").innerHTML = qs.length
    ? qs.map((q) => `<div class="item-card"><div class="item-head"><span class="badge badge-amber">${esc(q.from)}</span><code>${esc(q.id)}</code></div><div class="small">${esc(q.question)}</div></div>`).join("")
    : '<div class="muted small">No open questions.</div>';
}

// ---- Files & Visual Preview ----
async function loadFiles(path = state.filePath || "") {
  if (!state.projectId) return;
  try {
    const qs = path ? `?path=${encodeURIComponent(path)}` : "";
    const res = await api(`/api/projects/${encodeURIComponent(state.projectId)}/files${qs}`);
    state.filePath = res.path || "";
    state.files = Array.isArray(res) ? res : (res.entries || res.files || []);
    renderFileList();
  } catch (err) { toast(err.message, true); }
}

function renderFileList() {
  const q = ($("#fileFilter").value || "").toLowerCase();
  const list = $("#fileList");
  list.innerHTML = "";
  if (state.filePath) {
    const up = document.createElement("button");
    up.className = "file-row";
    const parent = state.filePath.includes("/") ? state.filePath.slice(0, state.filePath.lastIndexOf("/")) : "";
    up.innerHTML = `<span>[UP] .. (${esc(state.filePath)})</span>`;
    up.addEventListener("click", () => loadFiles(parent));
    list.appendChild(up);
  }
  const filtered = state.files.filter((f) => {
    const p = typeof f === "string" ? f : (f.path || f.name || "");
    return !q || p.toLowerCase().includes(q);
  });
  for (const f of filtered.slice(0, 200)) {
    const isDir = Boolean(typeof f === "object" && f.dir);
    const name = typeof f === "string" ? f : (f.name || f.path || "");
    const p = typeof f === "string" ? f : (f.path || f.name || "");
    const btn = document.createElement("button");
    btn.className = "file-row";
    btn.innerHTML = `<span>${isDir ? "[DIR] " : "[FILE] "}${esc(name)}</span>`;
    btn.addEventListener("click", () => (isDir ? loadFiles(p) : previewFile(p, btn)));
    list.appendChild(btn);
  }
}

async function previewFile(path, btnEl) {
  $$(".file-row").forEach((b) => b.classList.remove("active"));
  if (btnEl) btnEl.classList.add("active");
  $("#previewTitle").textContent = path;
  const rawUrl = `/api/projects/${encodeURIComponent(state.projectId)}/files/raw?path=${encodeURIComponent(path)}`;
  $("#previewRawLink").href = rawUrl;
  $("#previewRawLink").classList.remove("hidden");
  const box = $("#filePreview");

  if (/\.(png|jpg|jpeg|gif|webp)$/i.test(path)) {
    box.innerHTML = `<img src="${rawUrl}" alt="${esc(path)}" />`;
    return;
  }
  box.textContent = "Loading...";
  try {
    const res = await api(`/api/projects/${encodeURIComponent(state.projectId)}/files/content?path=${encodeURIComponent(path)}`);
    if (res.kind === "image" && res.data) {
      box.innerHTML = `<img src="${res.data}" alt="${esc(path)}" />`;
    } else if (res.kind === "text") {
      box.innerHTML = `<pre class="code-out code-tall">${esc(res.pretty || res.text || "")}</pre>`;
    } else if (res.kind === "table" && Array.isArray(res.sheets)) {
      const sheet = res.sheets[0] || { rows: [] };
      const rowsHtml = (sheet.rows || []).slice(0, 60).map((r) => `<tr>${r.map((c) => `<td style="padding:4px 8px;border-bottom:1px solid var(--border)">${esc(c)}</td>`).join("")}</tr>`).join("");
      box.innerHTML = `<div style="overflow:auto;max-height:500px"><table style="border-collapse:collapse;font-size:12px;width:100%">${rowsHtml}</table></div>`;
    } else {
      box.innerHTML = `<pre class="code-out code-tall">${esc(res.content || JSON.stringify(res, null, 2))}</pre>`;
    }
  } catch (err) {
    box.innerHTML = `<div class="muted small">Binary or non-text file (${esc(err.message)}). Use Open Raw to download.</div>`;
  }
}

async function inspectGateReport(gate) {
  if (!state.projectId) return;
  try {
    const res = await api(`/api/projects/${encodeURIComponent(state.projectId)}/gates/${encodeURIComponent(gate)}/report`);
    openInspectModal(`Gate ${gate} Report`, res.markdown || res.report || JSON.stringify(res, null, 2));
  } catch (err) { toast(err.message, true); }
}

function openInspectModal(title, body) {
  $("#inspectModalTitle").textContent = title;
  $("#inspectModalBody").textContent = body;
  $("#modalInspect").classList.remove("hidden");
}

// ---- Wire Controls ----
$("#projectSelect").addEventListener("change", (e) => {
  state.projectId = e.target.value || null;
  state.filePath = "";
  refreshAll();
  connectSSE();
  if (state.activeTab === "files") loadFiles("");
});

$("#btnAutoConnectTop").addEventListener("click", async () => {
  const next = state.workflow?.policy?.auto_connect_bridges === false;
  try {
    await api("/api/services/bridges/auto-connect", { method: "POST", body: JSON.stringify({ on: next }) });
    toast(`Auto-Connect Verified MCP Bridges: ${next ? "ON" : "MANUAL APPROVAL"}`);
    await refreshAll();
  } catch (err) { toast(err.message, true); }
});

$("#btnPauseTop").addEventListener("click", async () => {
  if (!state.projectId) return;
  const next = !Boolean(state.workflow?.policy?.paused);
  try {
    await api(`/api/projects/${encodeURIComponent(state.projectId)}/workflow/policy`, {
      method: "POST",
      body: JSON.stringify({ paused: next }),
    });
    toast(next ? "HQ Paused (Human Kill-Switch)." : "HQ Resumed.");
    await refreshAll();
  } catch (err) { toast(err.message, true); }
});

$("#btnAdvanceTop").addEventListener("click", async () => {
  if (!state.projectId) return;
  $("#btnAdvanceTop").disabled = true;
  toast("Stepping AI workflow...");
  try {
    const res = await api(`/api/projects/${encodeURIComponent(state.projectId)}/hq/advance`, {
      method: "POST", body: JSON.stringify({ max_steps: 1, immediate: true }),
    });
    toast(`Step complete: ${res.action || "advanced"}`);
    await refreshAll();
  } catch (err) { toast(err.message, true); }
  finally { $("#btnAdvanceTop").disabled = false; }
});

$("#btnRunAutopilot").addEventListener("click", async () => {
  if (!state.projectId) return;
  const pol = state.workflow?.policy || {};
  $("#btnRunAutopilot").disabled = true;
  toast("AI Autopilot running...");
  try {
    const res = await api(`/api/projects/${encodeURIComponent(state.projectId)}/autopilot`, {
      method: "POST",
      body: JSON.stringify({
        stop_before_gate: pol.stop_before_gate || "G5",
        max_spend_usd: Number(pol.max_spend_usd || 20),
        auto_confirm_verified: pol.auto_confirm_verified !== false,
        auto_decide_findings: pol.auto_decide_findings || "fix_high_med",
        max_cycles: 4,
      }),
    });
    toast(`Autopilot stopped: ${res.stoppedReason || "done"}`);
    await refreshAll();
  } catch (err) { toast(err.message, true); }
  finally { $("#btnRunAutopilot").disabled = false; }
});

$("#btnApproveGate").addEventListener("click", async () => {
  const gate = state.workflow?.status?.currentGate;
  if (!state.projectId || !gate) return;
  try {
    await api(`/api/projects/${encodeURIComponent(state.projectId)}/gates/${encodeURIComponent(gate)}/approve`, { method: "POST" });
    toast(`Approved gate ${gate}!`);
    await refreshAll();
  } catch (err) { toast(err.message, true); }
});

$("#policyForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  if (!state.projectId) return;
  try {
    await api(`/api/projects/${encodeURIComponent(state.projectId)}/workflow/policy`, {
      method: "POST",
      body: JSON.stringify({
        mode: $("#polMode").value,
        gate_profile: $("#polGateProfile")?.value || "strict",
        builder_mode: $("#polBuilderMode")?.value || "hybrid",
        stop_before_gate: $("#polStopGate").value,
        max_spend_usd: Number($("#polMaxSpend").value || 20),
        auto_decide_findings: $("#polFindings").value,
        auto_connect_bridges: $("#polAutoBridges").checked,
        auto_approve_skills: $("#polAutoSkills").checked,
        auto_confirm_verified: $("#polAutoConfirm").checked,
        paused: $("#polPaused").checked,
      }),
    });
    toast("Authority policy saved.");
    await refreshAll();
  } catch (err) { toast(err.message, true); }
});

$("#directiveForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  if (!state.projectId) return;
  try {
    await api(`/api/projects/${encodeURIComponent(state.projectId)}/workflow/directives`, {
      method: "POST",
      body: JSON.stringify({
        title: $("#dirTitle").value,
        target: $("#dirTarget").value,
        stage: $("#dirStage").value,
        priority: Number($("#dirPriority").value || 50),
        locked: $("#dirLocked").checked,
        instruction: $("#dirInstruction").value,
        actor: "human",
      }),
    });
    $("#dirTitle").value = "";
    $("#dirInstruction").value = "";
    toast("Workflow directive saved & injected.");
    await refreshAll();
  } catch (err) { toast(err.message, true); }
});

$("#deptCmdForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  if (!state.projectId) return;
  const dept = $("#cmdDept").value;
  const message = $("#cmdMessage").value.trim();
  if (!message) return;
  const btn = $("#btnSendDeptCmd");
  const out = $("#cmdReplyBox");
  btn.disabled = true;
  out.classList.remove("hidden");
  out.textContent = `Running ${dept}...`;
  try {
    const res = await api(`/api/projects/${encodeURIComponent(state.projectId)}/departments/${encodeURIComponent(dept)}/run`, {
      method: "POST",
      body: JSON.stringify({
        message,
        tier: $("#cmdTier").value || undefined,
        max_turns: Number($("#cmdTurns").value || 12),
      }),
    });
    const text = res.reply?.text || JSON.stringify(res.reply || res, null, 2);
    out.textContent = text;
    toast(`${dept} finished.`);
    await refreshAll();
  } catch (err) {
    out.textContent = `Error: ${err.message}`;
    toast(err.message, true);
  } finally { btn.disabled = false; }
});

$("#externalServiceForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const message = $("#extPrompt").value.trim();
  if (!message) return;
  const btn = $("#btnAskExternal");
  const out = $("#extReplyBox");
  btn.disabled = true;
  out.classList.remove("hidden");
  out.textContent = "External Service researching, authoring, auditing & connecting...";
  try {
    const res = await api("/api/services/external", {
      method: "POST",
      body: JSON.stringify({ message, project_id: state.projectId }),
    });
    out.textContent = res.reply || JSON.stringify(res, null, 2);
    toast("External Service completed!");
    await refreshAll();
  } catch (err) {
    out.textContent = `Error: ${err.message}`;
    toast(err.message, true);
  } finally { btn.disabled = false; }
});

$("#btnConfirmVerified").addEventListener("click", async () => {
  if (!state.projectId) return;
  try {
    const res = await api(`/api/projects/${encodeURIComponent(state.projectId)}/records/confirm-batch`, {
      method: "POST", body: JSON.stringify({ only_verified: true, actor: "human" }),
    });
    toast(`Confirmed ${res.confirmedCount || 0} verified record(s).`);
    await refreshAll();
  } catch (err) { toast(err.message, true); }
});

$("#btnRefreshConnectors").addEventListener("click", refreshAll);
$("#btnRefreshFiles").addEventListener("click", loadFiles);
$("#fileFilter").addEventListener("input", renderFileList);

// Modals
$("#btnNewProject").addEventListener("click", () => $("#modalNewProject").classList.remove("hidden"));
$("#btnCloseNewProject").addEventListener("click", () => $("#modalNewProject").classList.add("hidden"));
$("#btnCloseInspect").addEventListener("click", () => $("#modalInspect").classList.add("hidden"));

$("#newProjectForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  try {
    const created = await api("/api/projects", {
      method: "POST",
      body: JSON.stringify({
        name: $("#npName").value,
        aim: $("#npAim").value,
        scope: $("#npScope").value,
        gate_profile: $("#npGateProfile")?.value || "strict",
        builder_mode: $("#npBuilderMode")?.value || "hybrid",
      }),
    });
    $("#modalNewProject").classList.add("hidden");
    $("#npName").value = ""; $("#npAim").value = ""; $("#npScope").value = "";
    toast(`Created project ${created.id}`);
    await loadProjects(created.id);
  } catch (err) { toast(err.message, true); }
});

// Mentor Panel Controls
$("#btnMentorToggle")?.addEventListener("click", () => setMentorOpen(!state.mentorOpen));
$("#btnMentorClose")?.addEventListener("click", () => setMentorOpen(false));

$("#btnMentorAuto")?.addEventListener("click", async () => {
  if (!state.projectId) return;
  const cur = state.workflow?.mentor?.config || {};
  const nextAuto = !(cur.enabled !== false && cur.auto_explain !== false);
  try {
    const res = await api(`/api/projects/${encodeURIComponent(state.projectId)}/mentor/config`, {
      method: "POST",
      body: JSON.stringify({ enabled: nextAuto, auto_explain: nextAuto }),
    });
    if (res.mentor && state.workflow) state.workflow.mentor = res.mentor;
    renderMentor();
    toast(`Parallel Mentor auto-explain ${nextAuto ? "enabled" : "paused"}.`);
  } catch (err) { toast(err.message, true); }
});

$$(".depth-btn").forEach((btn) => {
  btn.addEventListener("click", async () => {
    if (!state.projectId) return;
    try {
      const res = await api(`/api/projects/${encodeURIComponent(state.projectId)}/mentor/config`, {
        method: "POST",
        body: JSON.stringify({ depth: btn.dataset.depth }),
      });
      if (res.mentor && state.workflow) state.workflow.mentor = res.mentor;
      renderMentor();
      toast(`Mentor depth set to ${btn.textContent}.`);
    } catch (err) { toast(err.message, true); }
  });
});

$$("#mentorDeptFilters .m-filter").forEach((btn) => {
  btn.addEventListener("click", () => {
    state.mentorDeptFilter = btn.dataset.mdept;
    renderMentor();
  });
});

$("#btnMentorBackfill")?.addEventListener("click", async () => {
  if (!state.projectId) return;
  const btn = $("#btnMentorBackfill");
  btn.disabled = true;
  toast("Mentor explaining recent completed tasks...");
  try {
    const res = await api(`/api/projects/${encodeURIComponent(state.projectId)}/mentor/explain`, {
      method: "POST",
      body: JSON.stringify({ limit: 6 }),
    });
    if (state.workflow) state.workflow.mentor = res;
    renderMentor();
    toast("Mentor updated with recent task explanations.");
  } catch (err) { toast(err.message, true); }
  finally { btn.disabled = false; }
});

$$(".quick-q").forEach((btn) => {
  btn.addEventListener("click", async () => {
    const q = btn.dataset.q;
    if (!q || !state.projectId) return;
    btn.disabled = true;
    try { await askMentorQuestion(q, ""); }
    finally { btn.disabled = false; }
  });
});

$("#mentorGeneralForm")?.addEventListener("submit", async (e) => {
  e.preventDefault();
  const inp = $("#mentorGeneralInput");
  const btn = $("#btnMentorGeneralAsk");
  const q = inp.value.trim();
  if (!q || !state.projectId) return;
  btn.disabled = true;
  btn.textContent = "...";
  try {
    await askMentorQuestion(q, "");
    inp.value = "";
  } finally {
    btn.disabled = false;
    btn.textContent = "Ask";
  }
});

// Boot
loadProjects().catch((err) => toast(err.message, true));
