const FIXTURE_TOKEN = "medx-synthetic-fixture-v1";
const API = "/api/medx/workflow/demo";

let meta = { default_task_id: "", default_record_id: "", default_route_decision_id: "" };
let actionGeneration = 0;
let reviewView = null;
let selectedCandidateId = null;

function actorHeaders() {
  const actor = document.getElementById("actor-select").value;
  return {
    "X-Medx-Fixture-Actor": actor,
    "X-Medx-Fixture-Token": FIXTURE_TOKEN,
    "Content-Type": "application/json",
  };
}

function setStatus(text, kind = "") {
  const el = document.getElementById("status");
  el.textContent = text;
  el.className = "status " + kind;
}

async function api(path, options = {}) {
  const gen = actionGeneration;
  const res = await fetch(API + path, {
    ...options,
    headers: { ...actorHeaders(), ...(options.headers || {}) },
  });
  if (gen !== actionGeneration) {
    const err = new Error("stale");
    err.stale = true;
    throw err;
  }
  if (!res.ok) {
    const body = await res.text();
    throw new Error(res.status + " " + body);
  }
  return res.json();
}

function showView(name) {
  for (const v of ["timeline", "change-brief", "inbox", "review"]) {
    document.getElementById("view-" + v).classList.toggle("hidden", v !== name);
    document.getElementById("nav-" + v).classList.toggle("active", v === name);
  }
}

function statePill(state) {
  const map = {
    ready: "state-ready",
    stale_evidence: "state-stale",
    pending_comparison: "state-stale",
    restricted_evidence: "state-restricted",
    completed_review: "state-completed",
    specialist_abstention: "state-abstained",
  };
  const cls = map[state] || "state-abstained";
  return `<span class="state-pill ${cls}">${state.replaceAll("_", " ")}</span>`;
}

function renderReview(data) {
  reviewView = data;
  const statusEl = document.getElementById("review-route-status");
  const root = document.getElementById("review-content");
  if (!data || !data.proposals || !data.proposals.length) {
    statusEl.textContent = "No open route decision — submit a material amendment first.";
    root.innerHTML = "<p>Review queue empty.</p>";
    return;
  }
  statusEl.textContent = `Route ${data.route_decision_id} — status ${data.status}. Evidence revision ${data.current_evidence_revision_id}.`;
  const history = (data.review_history || [])
    .map(
      (h) =>
        `<li>${h.recorded_at}: ${h.action} by ${h.actor_id} (read-only snapshot retained)</li>`
    )
    .join("");
  const proposals = data.proposals
    .map((p) => {
      const selected = p.candidate_id === selectedCandidateId ? "true" : "false";
      const passages = (p.passages || [])
        .map((pass) => {
          if (pass.restricted) {
            return `<p><strong>${pass.field_path}:</strong> <em>restricted — passage withheld</em></p>`;
          }
          return `<p><strong>${pass.field_path}:</strong> <span class="passage">${pass.passage || "—"}</span></p>`;
        })
        .join("");
      return `<article class="proposal-card" tabindex="0" role="button" data-candidate="${p.candidate_id}" aria-selected="${selected}" aria-label="Proposal ${p.producer_id}">
      <h3>${p.producer_id} <small>(${p.producer_version})</small></h3>
      ${statePill(p.comparison_state)}
      <p>${p.summary}</p>
      <p><strong>Disposition:</strong> ${p.comparison_disposition || "—"}</p>
      <div>${passages}</div>
    </article>`;
    })
    .join("");
  root.innerHTML = `
    <h3>Prior finding revision</h3>
    <pre>${data.prior_finding_revision ? JSON.stringify(data.prior_finding_revision, null, 2) : "—"}</pre>
    <h3>Specialist proposals</h3>
    ${proposals}
    <h3>Review history</h3>
    <ul>${history || "<li>None yet</li>"}</ul>
  `;
  root.querySelectorAll(".proposal-card").forEach((card) => {
    card.addEventListener("click", () => {
      selectedCandidateId = card.getAttribute("data-candidate");
      renderReview(reviewView);
    });
    card.addEventListener("keydown", (ev) => {
      if (ev.key === "Enter" || ev.key === " ") {
        ev.preventDefault();
        selectedCandidateId = card.getAttribute("data-candidate");
        renderReview(reviewView);
      }
    });
  });
}

async function loadReviewPanel() {
  if (!meta.default_route_decision_id) {
    setStatus("Review route id missing from meta.", "error");
    return;
  }
  const data = await api(`/route-decisions/${meta.default_route_decision_id}`);
  renderReview(data);
  showView("review");
}

function renderTimeline(data) {
  const root = document.getElementById("timeline-content");
  if (!data.records || !data.records.length) {
    root.innerHTML = "<p>Empty — seed the demo to populate synthetic records.</p>";
    return;
  }
  root.innerHTML = data.records
    .map(
      (r) => `
    <article class="record-card">
      <h3>${r.title}</h3>
      <p><strong>Event time:</strong> ${r.event_time}</p>
      <p><strong>Receipt time:</strong> ${r.receipt_time}</p>
      <p><strong>Source:</strong> ${r.source_system}</p>
      <details><summary>Source history</summary><pre>${JSON.stringify(r.source_history, null, 2)}</pre></details>
      <p><strong>Findings:</strong> ${(r.findings || []).map((f) => f.cited_text).join("; ") || "—"}</p>
    </article>`
    )
    .join("");
}

function renderChangeBrief(data) {
  const root = document.getElementById("change-brief-content");
  if (!data.amendment) {
    root.innerHTML = "<p>No material change brief yet. Submit a material amendment to populate.</p>";
    return;
  }
  root.innerHTML = `
    <p><strong>Reconsideration:</strong> ${data.reconsideration_reason || "—"}</p>
    <h3>Original cited passage</h3>
    <div class="passage">${data.original_cited_passage}</div>
    <h3>Amended passage</h3>
    <div class="passage">${data.amended_passage || "—"}</div>
    <h3>Prior review</h3>
    <pre>${data.prior_review ? JSON.stringify(data.prior_review, null, 2) : "—"}</pre>
  `;
}

function renderInbox(data) {
  const root = document.getElementById("inbox-content");
  const tasks = data.tasks || [];
  if (!tasks.length) {
    root.innerHTML = "<p>Inbox empty.</p>";
    return;
  }
  root.innerHTML = tasks
    .map(
      (t) => `
    <article class="record-card">
      <h3>Task ${t.task_id}</h3>
      <p><strong>Status:</strong> ${t.status}</p>
      <p><strong>Owner:</strong> ${t.owner_display_name || t.owner_actor_id}</p>
      <p><strong>Due:</strong> ${t.due_at}</p>
      <p><strong>Reopen reason:</strong> ${t.reopen_reason || "—"}</p>
      <p><strong>Closure requirements:</strong> ${(t.closure_requirements || []).join(", ")}</p>
      <p><strong>Acknowledged:</strong> ${t.acknowledged_at || "not yet"}</p>
    </article>`
    )
    .join("");
}

async function refreshAll() {
  setStatus("Loading…");
  try {
    const [timeline, brief, inbox] = await Promise.all([
      api("/timeline"),
      api("/change-brief"),
      api("/follow-up-inbox"),
    ]);
    renderTimeline(timeline);
    renderChangeBrief(brief);
    renderInbox(inbox);
    setStatus("Loaded synthetic workflow state.", "ok");
  } catch (e) {
    if (e.stale) {
      setStatus("Stale action ignored — newer request in flight.", "stale");
      return;
    }
    setStatus(String(e.message), "error");
  }
}

async function runAction(fn) {
  actionGeneration += 1;
  setStatus("Working…");
  try {
    const result = await fn();
    await refreshAll();
    return result;
  } catch (e) {
    if (!e.stale) setStatus(String(e.message), "error");
    throw e;
  }
}

document.getElementById("nav-timeline").addEventListener("click", (e) => {
  e.preventDefault();
  showView("timeline");
});
document.getElementById("nav-change-brief").addEventListener("click", (e) => {
  e.preventDefault();
  showView("change-brief");
});
document.getElementById("nav-inbox").addEventListener("click", (e) => {
  e.preventDefault();
  showView("inbox");
});
document.getElementById("nav-review").addEventListener("click", (e) => {
  e.preventDefault();
  showView("review");
  if (!reviewView) loadReviewPanel().catch((e) => setStatus(String(e.message), "error"));
});

document.getElementById("btn-reset").addEventListener("click", () =>
  runAction(() => api("/reset", { method: "POST" }))
);
document.getElementById("btn-unrelated").addEventListener("click", () =>
  runAction(() =>
    api("/controls/unrelated-edit", {
      method: "POST",
      body: JSON.stringify({ record_id: meta.default_record_id }),
    })
  )
);
document.getElementById("btn-material").addEventListener("click", () =>
  runAction(() =>
    api("/controls/material-amendment", {
      method: "POST",
      body: JSON.stringify({ record_id: meta.default_record_id }),
    })
  )
);
document.getElementById("btn-replay").addEventListener("click", () =>
  runAction(() =>
    api("/controls/replay-amendment", {
      method: "POST",
      body: JSON.stringify({ record_id: meta.default_record_id }),
    })
  )
);
document.getElementById("btn-load-review").addEventListener("click", () =>
  runAction(() => loadReviewPanel())
);
document.getElementById("btn-refresh-comparison").addEventListener("click", () =>
  runAction(async () => {
    await api(`/route-decisions/${meta.default_route_decision_id}/refresh-comparison`, { method: "POST" });
    return loadReviewPanel();
  })
);
document.getElementById("btn-submit-correct").addEventListener("click", () =>
  runAction(async () => {
    if (!reviewView) await loadReviewPanel();
    const cand = (reviewView.proposals || []).find((p) => p.candidate_id === selectedCandidateId) ||
      reviewView.proposals[0];
    if (!cand) throw new Error("Select a proposal to correct.");
    const corrected = `Clinician-corrected: ${cand.summary.slice(0, 120)}…`;
    await api(`/route-decisions/${meta.default_route_decision_id}/review`, {
      method: "POST",
      body: JSON.stringify({
        action: "correct",
        expected_candidate_id: cand.candidate_id,
        expected_candidate_revision: cand.candidate_revision,
        expected_evidence_revision_id: reviewView.current_evidence_revision_id,
        corrected_summary: corrected,
        idempotency_key: `ui-${Date.now()}`,
      }),
    });
    await loadReviewPanel();
  })
);

document.getElementById("btn-ack").addEventListener("click", () =>
  runAction(() => api(`/tasks/${meta.default_task_id}/acknowledge`, { method: "POST" }))
);
document.getElementById("btn-transfer").addEventListener("click", () =>
  runAction(() =>
    api(`/tasks/${meta.default_task_id}/transfer`, {
      method: "POST",
      body: JSON.stringify({ new_owner_actor_id: "care-team-coordinator" }),
    })
  )
);
document.getElementById("btn-close").addEventListener("click", () =>
  runAction(async () => {
    const inbox = await api("/follow-up-inbox");
    const followup = inbox.tasks?.[0];
    const recordId = meta.followup_record_id || "rec-followup-ct-chest-demo";
    return api(`/tasks/${meta.default_task_id}/close`, {
      method: "POST",
      body: JSON.stringify({
        closing_record_id: recordId,
        review_notes: "Synthetic closure after interval change review.",
      }),
    });
  })
);

document.addEventListener("keydown", (ev) => {
  if (ev.target.matches("input, textarea, select")) return;
  const key = ev.key.toLowerCase();
  const map = {
    r: "btn-reset",
    u: "btn-unrelated",
    m: "btn-material",
    p: "btn-replay",
    a: "btn-ack",
    t: "btn-transfer",
    c: "btn-close",
    v: "btn-load-review",
    f: "btn-refresh-comparison",
    x: "btn-submit-correct",
  };
  const id = map[key];
  if (id) document.getElementById(id)?.click();
});

async function boot() {
  showView("timeline");
  try {
    meta = await api("/meta");
    await refreshAll();
  } catch (e) {
    setStatus("Failed to load demo. Is workflow enabled?", "error");
  }
}

boot();