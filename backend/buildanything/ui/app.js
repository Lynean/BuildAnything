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
    if (state.activeTab === "tests" && state.projectId) loadTests();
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
  connectSSE();          // start the live stream first: it must not wait behind a slow first load
  await refreshAll();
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
    const pid = encodeURIComponent(state.projectId);
    const forProject = state.projectId;
    // The inbox can be slow while departments work; draw the project as soon as its workflow arrives, and the inbox when it comes.
    const inboxCall = api(`/api/projects/${pid}/inbox`).catch(() => null);
    state.workflow = await api(`/api/projects/${pid}/workflow`);
    renderAll();
    const inbox = await inboxCall;
    if (state.projectId === forProject) {
      state.inbox = inbox;
      renderAll();
    }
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
        if (payload.agentCalls) state.workflow.agentCalls = payload.agentCalls;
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
  $("#cntEvents").textContent = wf.agentCalls?.total ?? 0;
  const revCount = (wf.pending?.count || 0) + inboxCount(state.inbox) + (state.inbox ? 0 : st?.openQuestions?.length || 0);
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

  const BAD = new Set(["FAILED", "BLOCKED", "PARTIAL", "ERROR", "STOPPED"]);
  const rows = (state.workflow?.agentCalls?.rows || []).filter((r) => {
    if (state.activityFilter === "jobs") return r.kind === "job";
    if (state.activityFilter === "calls") return r.kind === "call";
    if (state.activityFilter === "problems") return BAD.has(r.outcome);
    return true;
  });

  const feedEl = $("#activityFeed");
  const open = new Set([...feedEl.querySelectorAll("details[open]")].map((d) => d.dataset.id));
  const list = (title, items) => (items || []).length
    ? `<div class="call-section"><div class="call-label">${esc(title)}</div><ul class="call-list">${items.map((x) => `<li>${esc(x)}</li>`).join("")}</ul></div>` : "";
  feedEl.innerHTML = rows
    .map((r) => {
      const t = (r.at || "").slice(11, 19);
      const outcomeClass = BAD.has(r.outcome) ? "badge-amber" : r.outcome === "RUNNING" ? "badge-cyan" : "badge-green";
      const rep = r.report || {};
      const calls = (r.calls || []).map((c) => `${c.at.slice(11, 19)}  ${c.agent}  ${c.model} (${c.tier})  $${Number(c.usd).toFixed(4)}  ${c.requests ?? "-"} req`);
      const attempts = r.count > 1 ? r.attempts.map((a) => `${a.at.slice(11, 19)}  ${a.outcome}  $${Number(a.usd).toFixed(4)}`) : [];
      return `
      <details class="call-row" data-id="${esc(r.id)}"${open.has(r.id) ? " open" : ""}>
        <summary>
          <span class="ev-time">${esc(t)}</span>
          <span class="badge ${deptBadgeClass(r.agent)}">${esc(r.agent)}</span>
          <span class="call-title">${esc(r.title)}</span>
          ${r.count > 1 ? `<span class="badge badge-amber">x${r.count}</span>` : ""}
          ${(r.crashes || []).length ? `<span class="badge badge-red">${r.crashes.length} crash${r.crashes.length > 1 ? "es" : ""}</span>` : ""}
          <span class="badge ${outcomeClass}">${esc(r.outcome)}</span>
          <span class="call-cost">$${Number(r.usd).toFixed(3)}</span>
        </summary>
        <div class="call-body">
          ${list("Why it stopped", r.reason ? [r.reason] : [])}
          ${list("Tool crashes", r.crashes)}
          ${list("Task", r.items)}
          ${rep.type ? `<div class="call-section"><div class="call-label">Report</div><div class="small">${esc(rep.type)}</div></div>` : ""}
          ${list("Done", rep.done)}
          ${list("Not checked", rep.not_checked)}
          ${list("Needs", rep.needs)}
          ${list("Checks", rep.checks)}
          ${list(r.count > 1 ? `Attempts (${r.count})` : "Attempts", attempts)}
          ${list(`AI calls (${calls.length})`, calls)}
          ${r.seconds ? `<div class="muted small">Took ${Number(r.seconds).toFixed(0)} s</div>` : ""}
        </div>
      </details>`;
    })
    .join("") || '<div class="muted small">No agent calls yet.</div>';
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

      <div class="mentor-title-line">
        <div class="mentor-headline">${esc(n.headline)}</div>
        <button class="btn btn-xs btn-purple" data-explain-note="${esc(n.id)}">Explain on this</button>
      </div>

      ${(n.qa || []).length ? `
        <div class="mentor-qa-list">
          ${n.qa.map((q) => `<div class="qa-bubble"><div class="qa-a">${esc(q.answer)}</div></div>`).join("")}
        </div>` : ""}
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

    card.querySelector("[data-explain-note]").addEventListener("click", async (e) => {
      const btn = e.currentTarget;
      btn.disabled = true;
      btn.textContent = "...";
      try {
        await askMentorQuestion(`Explain this step in more detail: what was done, why, and what it means for the project. Step: ${n.headline}`, n.id);
      } finally {
        btn.disabled = false;
        btn.textContent = "Explain on this";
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

  const qs = state.inbox?.questions || state.workflow?.status?.openQuestions || [];
  $("#revQuestionCount").textContent = qs.length;
  const qList = $("#openQuestionsList");
  qList.innerHTML = qs.length ? "" : '<div class="muted small">No open questions.</div>';
  for (const q of qs) {
    const div = document.createElement("div");
    div.className = "item-card waiting";
    div.innerHTML = `
      <div class="item-head"><span class="badge badge-amber">${esc(q.from)}</span><code>${esc(q.id)}</code></div>
      <div class="small">${esc(q.question)}</div>
      <textarea class="input" rows="2" placeholder="Your answer"></textarea>
      <div class="btn-row"><button class="btn btn-sm btn-success">Send answer</button></div>
    `;
    div.querySelector("button").addEventListener("click", async () => {
      const answer = div.querySelector("textarea").value.trim();
      if (!answer) return toast("Write an answer first.", true);
      try {
        await api(`/api/projects/${encodeURIComponent(state.projectId)}/inbox/answers`, {
          method: "POST", body: JSON.stringify({ answers: [{ request_id: q.id, answer }] }),
        });
        toast("Answer sent");
        await refreshAll();
      } catch (err) { toast(err.message, true); }
    });
    qList.appendChild(div);
  }
  renderInbox();
}

// ---- Your Actions inbox: every decision waiting on the person ----
function inboxCount(ib) {
  if (!ib) return 0;
  const programsOff = (ib.programs || []).filter((p) => !p.run_allowed).length;
  const tools = (ib.needs || []).filter((n) => n.kind === "tool").length;
  const acks = (ib.acks || []).length;
  const blockers = (ib.blockers || []).filter((b) => b.owner === "You" && !(acks && b.text.startsWith("These still need to acknowledge"))).length;
  return blockers + acks + (ib.writes || []).length + (ib.changes || []).length + programsOff + (ib.testsNeedingApproval ? 1 : 0) + tools;
}

function inboxRow(badge, badgeClass, title, body = "") {
  const div = document.createElement("div");
  div.className = "item-card waiting";
  div.innerHTML = `<div class="item-head"><span><span class="badge ${badgeClass}">${esc(badge)}</span> ${esc(title)}</span><div class="btn-row"></div></div>${body}`;
  return div;
}

function inboxButton(row, label, cls, onClick) {
  const b = document.createElement("button");
  b.className = `btn btn-sm ${cls}`;
  b.textContent = label;
  b.addEventListener("click", async () => {
    b.disabled = true;
    try { await onClick(); await refreshAll(); } catch (err) { toast(err.message, true); b.disabled = false; }
  });
  row.querySelector(".btn-row").appendChild(b);
}

function renderInbox() {
  const ib = state.inbox;
  const list = $("#inboxList");
  if (!list) return;
  const pid = encodeURIComponent(state.projectId || "");
  $("#inboxCount").textContent = inboxCount(ib);
  list.innerHTML = "";
  if (!ib) {
    list.innerHTML = '<div class="muted small">Couldn\'t load your actions.</div>';
    return;
  }

  const acks = ib.acks || [];
  for (const b of (ib.blockers || []).filter((x) => x.owner === "You" && !(acks.length && x.text.startsWith("These still need to acknowledge")))) {
    list.appendChild(inboxRow("Blocker", "badge-amber", b.text));
  }

  for (const a of acks) {
    const changes = (a.changes || []).map((c) => `<li>${esc(c)}</li>`).join("");
    const row = inboxRow("Interface", "badge-amber", `${a.consumer} must accept ${a.packet} v${a.version}`,
      `<div class="muted small">Confirm that ${esc(a.consumer)}'s side handles this version of the message${a.producer ? ` from ${esc(a.producer)}` : ""}. Only you can do this.</div>${changes ? `<ul class="small">${changes}</ul>` : ""}`);
    inboxButton(row, "Acknowledge", "btn-success", async () => {
      await api(`/api/projects/${pid}/inbox/ack`, { method: "POST", body: JSON.stringify({ packet: a.packet, consumer: a.consumer }) });
      toast(`${a.consumer} acknowledged ${a.packet}`);
    });
    list.appendChild(row);
  }

  if (ib.testsNeedingApproval) {
    const row = inboxRow("Tests", "badge-cyan", `${ib.testsNeedingApproval} proposed tests need your approval before the gate can pass.`);
    inboxButton(row, "Review tests", "btn-ghost", async () => inspectTests());
    inboxButton(row, "Approve all", "btn-success", async () => {
      await api(`/api/projects/${pid}/inbox/tests/approve`, { method: "POST", body: "{}" });
      toast("Tests approved");
    });
    list.appendChild(row);
  }

  for (const c of ib.changes || []) {
    const d = c.details || {};
    const detail = Object.entries(d).map(([k, v]) => `<div class="small"><b>${esc(k)}:</b> ${esc(typeof v === "string" ? v : JSON.stringify(v))}</div>`).join("");
    const rev = c.review || {};
    const review = rev.summary ? `<div class="muted small">Headquarters review (${esc(rev.recommendation || "")}): ${esc(rev.summary)}</div>` : '<div class="muted small">Headquarters has not reviewed this yet.</div>';
    const row = inboxRow(`Change ${c.number}`, "badge-amber", c.title || "Change request",
      `<div class="small">${esc(c.why || "")}</div>${detail}${review}`);
    const decide = (approve) => async () => {
      const reason = approve ? "Approved in Your Actions" : (prompt("Why reject? The department sees this.", "") || "Rejected in Your Actions");
      await api(`/api/projects/${pid}/changes/${encodeURIComponent(c.id)}/${approve ? "approve" : "reject"}`, { method: "POST", body: JSON.stringify({ reason }) });
      toast(approve ? `Change ${c.number} approved` : `Change ${c.number} rejected`);
    };
    if (rev.summary) {
      inboxButton(row, "Approve", "btn-success", decide(true));
      inboxButton(row, "Reject", "btn-danger", decide(false));
    }
    list.appendChild(row);
  }

  for (const w of ib.writes || []) {
    const params = w.params || {};
    const script = typeof params.script === "string" ? params.script : JSON.stringify(params, null, 1);
    const row = inboxRow(w.department || "Agent", "badge-cyan", `wants to run ${w.operation} on ${w.id}`,
      `<div class="small">${esc(w.why || "")}</div><details><summary class="small">What it will run</summary><pre class="code-block">${esc(script.slice(0, 20000))}</pre></details>`);
    const decide = (approve) => async () => {
      const reason = approve ? "Approved in Your Actions" : (prompt("Why reject? The agent sees this so it can fix the request.", "Duplicate of an earlier request") || "Rejected in Your Actions");
      await api(`/api/connections/requests/${encodeURIComponent(w.request)}/decide`, { method: "POST", body: JSON.stringify({ approve, reason }) });
      toast(approve ? "Approved and run" : "Rejected");
    };
    inboxButton(row, "Approve", "btn-success", decide(true));
    inboxButton(row, "Reject", "btn-danger", decide(false));
    list.appendChild(row);
  }

  for (const p of ib.programs || []) {
    const what = p.kind === "simulation" ? "run its simulations and save the results" : "build and test its code after each change";
    const row = inboxRow("Run code", p.run_allowed ? "badge-green" : "badge-muted", `${p.device}: ${p.run_allowed ? "allowed" : "not allowed"} to ${what}`,
      '<div class="muted small">Python packages go into this project\'s own environment.</div>');
    inboxButton(row, p.run_allowed ? "Stop allowing" : "Allow", p.run_allowed ? "btn-ghost" : "btn-success", async () => {
      await api(`/api/projects/${pid}/inbox/autotest`, { method: "POST", body: JSON.stringify({ device: p.device, allowed: !p.run_allowed }) });
      toast(`${p.device}: ${p.run_allowed ? "stopped" : "allowed"}`);
    });
    list.appendChild(row);
  }

  for (const n of (ib.needs || []).filter((x) => x.kind === "tool")) {
    list.appendChild(inboxRow("Tool request", "badge-amber", n.text, `<div class="muted small">Handled by ${esc(n.goto || "Reception")}. Ask External Service in Connectors, or tell the department how to do without it.</div>`));
  }

  for (const n of (ib.needs || []).filter((x) => x.kind === "waiting")) {
    list.appendChild(inboxRow("Paused", "badge-amber", n.text, ""));
  }

  if (!list.children.length) list.innerHTML = '<div class="muted small">Nothing is waiting on you.</div>';
}

async function inspectTests() {
  const tv = await api(`/api/projects/${encodeURIComponent(state.projectId)}/inbox/tests`);
  const NL = String.fromCharCode(10);
  const lines = (tv.tests || []).map((t) => [`${t.key} [${t.status}] ${t.title}`, `  covers: ${(t.covers || []).join(", ")}  owner: ${t.owner}`, `  pass if: ${t.pass_if}`].join(NL));
  const gaps = (tv.untestable || []).map((u) => `- ${u}`);
  openInspectModal("Proposed tests", lines.join(NL + NL) + (gaps.length ? NL + NL + "Can't be fully tested yet:" + NL + gaps.join(NL) : ""));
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
  if (state.activeTab === "tests") loadTests();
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

// ---- Tests & Laptop Bench ----
const TEST_BADGE = { partial: "badge-amber", blocked: "badge-amber", outdated: "badge-amber", passed: "badge-green", failed: "badge-red", retest: "badge-amber", deviated: "badge-amber", not_tested: "badge-muted", proven: "badge-green", needs_approval: "badge-cyan", no_test: "badge-red" };
const TEST_WORD = { partial: "Needs stronger proof", blocked: "Couldn't be tested", outdated: "Outdated", passed: "Passed", failed: "Failed", retest: "Test again", deviated: "Accepted deviation", not_tested: "Not tested", proven: "Proven", needs_approval: "Needs approval", no_test: "No test" };

function testRange(t) {
  if (!t.metric) return "";
  const lo = t.min ?? null, hi = t.max ?? null;
  const range = lo !== null && hi !== null ? (lo === hi ? `= ${lo}` : `${lo} to ${hi}`) : lo !== null ? `at least ${lo}` : hi !== null ? `at most ${hi}` : "";
  return `${t.metric} ${range} ${t.unit || ""}`.trim();
}

function resultText(r) {
  if (!r) return "";
  if (typeof r === "string") return r;
  const v = r.value !== null && r.value !== undefined ? ` (${r.value})` : "";
  return `${r.outcome || ""}${v}${r.auto ? " - recorded automatically from tool output" : ""}: ${r.evidence || ""}`;
}

async function loadTests() {
  if (!state.projectId) return;
  const pid = encodeURIComponent(state.projectId);
  $("#btnTestsCsv").href = `/api/projects/${pid}/tests.csv`;
  try {
    const [tv, bv] = await Promise.all([api(`/api/projects/${pid}/tests`), api(`/api/projects/${pid}/bench`).catch(() => null)]);
    state.tests = tv;
    state.bench = bv;
    renderTests();
    renderBench();
  } catch (err) {
    toast(`Tests: ${err.message}`, true);
  }
}

function renderTests() {
  const tv = state.tests;
  if (!tv) return;
  const c = tv.counts || {};
  $("#testsSummary").textContent = `${c.proven || 0} of ${tv.total || 0} proven`;
  const open = (tv.tests || []).filter((t) => !["passed"].includes(t.state));
  $("#cntTestsOpen").textContent = open.length;
  $("#reqList").innerHTML = (tv.rows || []).map((r) => `
    <details class="call-row">
      <summary><span class="badge ${TEST_BADGE[r.status] || "badge-muted"}">${esc(TEST_WORD[r.status] || r.status)}</span>
        <strong>${esc(r.key)}</strong> <span class="muted small">${esc((r.text || "").slice(0, 140))}${(r.text || "").length > 140 ? "..." : ""}</span>
        <span class="muted small">Tests: ${esc((r.tests || []).join(", ") || "none")}</span></summary>
      <p class="small">${esc(r.text)}</p>
      ${r.deviation ? `<p class="small muted">Deviation: ${esc(typeof r.deviation === "string" ? r.deviation : r.deviation.reason || JSON.stringify(r.deviation))}</p>` : ""}
    </details>`).join("") + (tv.untestable || []).map((u) => `<p class="small" style="color:var(--amber)">Can't be tested as written: ${esc(u)}</p>`).join("");
  const list = $("#testsFilter").value === "all" ? tv.tests || [] : open;
  $("#testList").innerHTML = list.length ? list.map((t) => `
    <details class="call-row" data-test="${esc(t.id)}">
      <summary><span class="badge ${TEST_BADGE[t.state] || "badge-muted"}">${esc(TEST_WORD[t.state] || t.state)}</span>
        <strong>${esc(t.key)}</strong> ${esc(t.title)}
        <span class="muted small">${esc(t.owner)} | ${esc(t.stage)}${t.metric ? " | " + esc(testRange(t)) : ""}${t.proposals?.length ? ` | ${t.proposals.length} result waiting` : ""}</span></summary>
      <p class="small"><strong>Covers:</strong> ${esc((t.covers || []).join(", "))} &nbsp; <strong>Relies on:</strong> ${esc((t.relies || []).join("; ") || "nothing listed")}</p>
      <p class="small"><strong>How:</strong> ${esc(t.procedure)}</p>
      <p class="small"><strong>Passes if:</strong> ${esc(t.pass_if)}</p>
      ${t.outdatedBecause ? `<div class="card" style="padding:8px"><p class="small" style="color:var(--amber)">${esc(t.outdatedBecause)}</p>
        <div class="btn-row"><button class="btn btn-secondary" data-rewrite="${esc(t.id)}">Rewrite this test</button><button class="btn btn-ghost" data-keep="${esc(t.id)}">Keep: it still fits</button></div></div>` : ""}
      ${(t.staleBecause || []).length ? `<p class="small" style="color:var(--amber)">Test again because: ${esc(t.staleBecause.join("; "))}</p>` : ""}
      ${t.result ? `<p class="small"><strong>Result:</strong> ${esc(resultText(t.result))}</p>` : ""}
      ${(t.proposals || []).map((p) => `
        <div class="card" style="padding:8px">
          <p class="small"><strong>Proposed by ${esc(p.by || p.department || "a department")}:</strong> ${esc(resultText(p))}</p>
          <div class="btn-row"><button class="btn btn-success" data-accept="${esc(p.id)}">Accept result</button><button class="btn btn-ghost" data-dismiss="${esc(p.id)}">Dismiss</button></div>
        </div>`).join("")}
      <div class="btn-row" style="flex-wrap:wrap;gap:6px">
        <select class="select-input input-sm" data-outcome><option value="passed">Passed</option><option value="failed">Failed</option></select>
        ${t.metric ? `<input class="input input-sm" data-value type="number" step="any" placeholder="${esc(t.unit || "value")}" />` : ""}
        <input class="input" data-evidence placeholder="What you saw: measurement, file, photo, log..." style="flex:1;min-width:220px" />
        <button class="btn btn-secondary" data-record="${esc(t.id)}">Record result</button>
      </div>
    </details>`).join("") : `<p class="muted small">Nothing left to do here.</p>`;
}

function renderBench() {
  const bv = state.bench;
  const box = $("#benchList");
  if (!bv) { box.innerHTML = `<p class="muted small">No bench information.</p>`; return; }
  $("#benchCompiler").textContent = bv.compiler ? "g++ found" : "No g++ compiler";
  box.innerHTML = (bv.devices || []).map((d) => {
    const res = d.results || {};
    const scen = res.scenarios || [];
    const pid = encodeURIComponent(state.projectId);
    const dev = encodeURIComponent(d.device);
    const state_ = d.accepted ? `<span class="badge badge-green">Results in use</span>` : `<span class="badge badge-amber">Waiting for your look</span>`;
    return `<div class="card" style="padding:10px">
      <div class="card-head"><h3>${esc(d.device)}</h3><span>${state_} ${d.stale ? `<span class="badge badge-amber">Code changed since the last run</span>` : ""}</span></div>
      ${!d.ready ? `<p class="small muted">No bench yet.</p>` : ""}
      ${res.stage && !res.ok && res.error ? `<p class="small" style="color:var(--red)">${esc(res.error)}</p>` : ""}
      ${scen.map((s) => `
        <details class="call-row"><summary><span class="badge ${s.passed ? "badge-green" : "badge-red"}">${s.passed ? "Passed" : "Failed"}</span> ${esc(s.title)} <span class="muted small">${esc(s.covers || "")} | ${Math.round(s.sim_ms || 0)} ms simulated</span></summary>
          ${(s.checks || []).map((ck) => `<p class="small" style="color:${ck.ok ? "var(--emerald)" : "var(--red)"}">${esc(ck.who)}: ${esc(ck.text)}</p>`).join("")}
          ${(s.measures || []).map((m) => `<p class="small muted">${esc(m.name)}: ${esc(m.value)} ${esc(m.unit || "")}</p>`).join("")}
          ${s.error ? `<p class="small" style="color:var(--red)">${esc(s.error)}</p>` : ""}
          ${(s.screens || []).map((n) => `<figure><img src="/api/projects/${pid}/bench/${dev}/screens/${s.index}/${encodeURIComponent(n)}" alt="${esc(n)}" style="max-width:260px;image-rendering:pixelated" /><figcaption class="small muted">${esc(n)}</figcaption></figure>`).join("")}
        </details>`).join("")}
      <details class="call-row"><summary><strong>Fake parts</strong> <span class="muted small">${(d.fakes || []).length} - what each one assumes</span></summary>
        ${(d.fakes || []).map((f) => `<div class="small" style="margin:6px 0"><strong>${esc(f.part_number || f.instance)}</strong> <span class="muted">(${esc(f.file)})</span>
          ${(f.rules || []).length ? `<div class="muted">Enforces: ${esc(f.rules.join(" "))}</div>` : ""}
          ${(f.gaps || []).length ? `<div style="color:var(--amber)">Assumes or can't check: ${esc(f.gaps.join(" "))}</div>` : ""}</div>`).join("")}
      </details>
      ${d.coverage?.not_covered?.length ? `<details class="call-row"><summary><strong>Not covered by the bench</strong> <span class="muted small">${d.coverage.not_covered.length}</span></summary>${d.coverage.not_covered.map((n) => `<p class="small muted">${esc(n.requirement)}: ${esc(n.reason)}</p>`).join("")}</details>` : ""}
      <div class="btn-row">
        ${d.ready ? `<button class="btn btn-secondary" data-bench-run="${esc(d.device)}">Run again (free)</button>` : ""}
        ${d.ready && !d.accepted ? `<button class="btn btn-success" data-bench-accept="${esc(d.device)}">Use these results</button>` : ""}
        <button class="btn btn-ghost" data-bench-build="${esc(d.device)}">${d.ready ? "Rebuild the bench (costs AI money)" : "Build the bench (costs AI money)"}</button>
      </div>
    </div>`;
  }).join("") || `<p class="muted small">No firmware devices yet.</p>`;
}

$("#tab-tests").addEventListener("click", async (e) => {
  const b = e.target.closest("button");
  if (!b || !state.projectId) return;
  const pid = encodeURIComponent(state.projectId);
  const run = async (label, fn) => {
    b.disabled = true;
    try { await fn(); toast(label); } catch (err) { toast(err.message, true); } finally { b.disabled = false; }
  };
  if (b.dataset.record) {
    const row = b.closest("[data-test]");
    const evidence = row.querySelector("[data-evidence]").value.trim();
    if (!evidence) return toast("Say what you saw, so the result can be traced.", true);
    const vIn = row.querySelector("[data-value]");
    const body = { outcome: row.querySelector("[data-outcome]").value, evidence };
    if (vIn && vIn.value !== "") body.value = Number(vIn.value);
    return run("Result recorded", async () => { state.tests = await api(`/api/projects/${pid}/tests/${encodeURIComponent(b.dataset.record)}/result`, { method: "POST", body: JSON.stringify(body) }); renderTests(); });
  }
  if (b.dataset.rewrite) {
    if (!confirm("Retire this test so a new one is written for the current wording?")) return;
    return run("Test retired; a new one will be planned", async () => { state.tests = await api(`/api/projects/${pid}/tests/${encodeURIComponent(b.dataset.rewrite)}/rewrite`, { method: "POST", body: "{}" }); renderTests(); });
  }
  if (b.dataset.keep) return run("Kept", async () => { state.tests = await api(`/api/projects/${pid}/tests/${encodeURIComponent(b.dataset.keep)}/keep`, { method: "POST", body: "{}" }); renderTests(); });
  if (b.dataset.accept) return run("Result accepted", async () => { state.tests = await api(`/api/projects/${pid}/tests/proposals/${encodeURIComponent(b.dataset.accept)}/accept`, { method: "POST", body: "{}" }); renderTests(); });
  if (b.dataset.dismiss) {
    const reason = prompt("Why dismiss this result? (optional)") ?? "";
    return run("Result dismissed", async () => { state.tests = await api(`/api/projects/${pid}/tests/proposals/${encodeURIComponent(b.dataset.dismiss)}/dismiss`, { method: "POST", body: JSON.stringify({ reason }) }); renderTests(); });
  }
  const dev = b.dataset.benchRun || b.dataset.benchAccept || b.dataset.benchBuild;
  if (dev) {
    const action = b.dataset.benchRun ? "run" : b.dataset.benchAccept ? "accept" : "build";
    if (action === "build" && !confirm("Rebuilding writes new fakes and scenarios with AI and costs money. Go ahead?")) return;
    b.textContent = action === "accept" ? "Saving..." : "Running...";
    return run(action === "accept" ? "Bench results now in use" : "Bench finished", async () => { state.bench = await api(`/api/projects/${pid}/bench/${encodeURIComponent(dev)}/${action}`, { method: "POST", body: "{}" }); renderBench(); });
  }
});
$("#btnRefreshTests").addEventListener("click", loadTests);
$("#testsFilter").addEventListener("change", renderTests);

// Boot
loadProjects().catch((err) => toast(err.message, true));
