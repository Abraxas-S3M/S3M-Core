const FIXTURE_TOKEN = "medx-synthetic-fixture-v1";
const API = "/api/medx/workflow/demo";

let meta = { default_task_id: "", default_record_id: "", default_route_decision_id: "" };

function wt(key, fallback) {
  return window.MedxLocale ? MedxLocale.t(`workflow.${key}`, fallback) : fallback;
}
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

const PATIENT_COMPANION_PATIENT_ID = "patient-demo-alex";

function showView(name) {
  for (const v of ["timeline", "change-brief", "inbox", "multimodal-review", "review", "patient-companion"]) {
    document.getElementById("view-" + v).classList.toggle("hidden", v !== name);
    document.getElementById("nav-" + v).classList.toggle("active", v === name);
  }
}

let multimodalState = null;
let careEpisodeShift = null;

function authHeadersOnly() {
  const actor = document.getElementById("actor-select").value;
  return {
    "X-Medx-Fixture-Actor": actor,
    "X-Medx-Fixture-Token": FIXTURE_TOKEN,
  };
}

async function authedImageSrc(mediaUrl) {
  const res = await fetch(mediaUrl, { headers: authHeadersOnly() });
  if (!res.ok) return null;
  const blob = await res.blob();
  return URL.createObjectURL(blob);
}

async function renderMultimodalReview(data) {
  multimodalState = data;
  const root = document.getElementById("multimodal-review-content");
  const studySelect = document.getElementById("study-select");
  studySelect.innerHTML = (data.studies || [])
    .map(
      (s) =>
        `<option value="${s.study_key}" ${s.study_key === data.selected_study.study_key ? "selected" : ""}>${s.label_display || s.local_id}</option>`
    )
    .join("");

  const comp = data.comparison_instances || {};
  const frameDefs = [
    ["Prior study", (comp.prior || [])[0]],
    ["Current study", (comp.current || [])[0]],
  ];
  const frameParts = [];
  for (const [title, inst] of frameDefs) {
    if (!inst) {
      frameParts.push(`<div class="imaging-card"><p>No instance for ${title}</p></div>`);
      continue;
    }
    const vs = inst.viewer_state || {};
    if (!vs.available) {
      frameParts.push(
        `<div class="imaging-card unavailable"><h4>${title}</h4><pre>${JSON.stringify(vs, null, 2)}</pre></div>`
      );
      continue;
    }
    const blobUrl = await authedImageSrc(vs.media_url);
    if (!blobUrl) {
      frameParts.push(`<div class="imaging-card unavailable"><h4>${title}</h4><p>Media fetch denied or missing.</p></div>`);
      continue;
    }
    frameParts.push(`<div class="imaging-card"><h4>${title}</h4><img alt="${title}" src="${blobUrl}" /></div>`);
  }
  const frames = frameParts.join("");

  const amendment = data.report?.amendment_explanation
    ? `<div class="amendment-banner" role="note">${data.report.amendment_explanation}</div>`
    : "";

  const pin = data.review_version_pin
    ? `<p><strong>Clinician reviewed at:</strong> report revision ${data.review_version_pin.report_revision_id}, annotation v${data.review_version_pin.annotation_version}, study v${data.review_version_pin.study_version}</p>`
    : "";

  root.innerHTML = `
    <div class="imaging-meta">
      <p><strong>Selected study:</strong> ${data.selected_study.study_key}</p>
      <p><strong>Report revision:</strong> ${data.report.active_revision_id}</p>
      <p><strong>Evidence checkpoint:</strong> ${data.evidence_checkpoint.checkpoint_id} (seq ${data.evidence_checkpoint.evidence_seq})</p>
    </div>
    ${amendment}
    <h3>Cited report passage</h3>
    <div id="cited-passage" class="passage cited" data-testid="cited-passage">${data.report.cited_passage}</div>
    <h3>Prior and current synthetic imagery</h3>
    <div class="imaging-frame">${frames}</div>
    ${pin}
    <h3>Nearby observations</h3>
    <ul>${(data.nearby_observations || []).map((o) => `<li>${o.title} — ${o.event_time}</li>`).join("")}</ul>
    <h3>Annotations (version history)</h3>
    <pre>${JSON.stringify((data.instances || []).flatMap((i) => i.annotations || []), null, 2)}</pre>
  `;
}

async function loadMultimodalReview(studyKey) {
  const qs = studyKey ? `?selected_study_key=${encodeURIComponent(studyKey)}` : "";
  const data = await api("/multimodal-review" + qs);
  await renderMultimodalReview(data);
  return data;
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

function renderBaselineChart(timelineData) {
  const region = document.getElementById("baseline-chart-region");
  const baselines = timelineData.personal_baselines || [];
  if (!baselines.length) {
    region.innerHTML = "<p><strong>Personal baseline:</strong> not computed yet.</p>";
    return;
  }
  const bl = baselines[0];
  const chart = bl.chart || {};
  const points = chart.points || [];
  if (!points.length) {
    region.innerHTML = `<p><strong>${chart.accessible_summary || "Baseline unavailable."}</strong></p>`;
    return;
  }
  const width = 520;
  const height = 200;
  const pad = 30;
  const xs = points.map((p) => new Date(p.effective_at).getTime());
  const ys = points.map((p) => p.value);
  const xmin = Math.min(...xs);
  const xmax = Math.max(...xs);
  const ymin = Math.min(...ys) - 0.3;
  const ymax = Math.max(...ys) + 0.3;
  const xScale = (t) => pad + ((t - xmin) / (xmax - xmin || 1)) * (width - pad * 2);
  const yScale = (v) => height - pad - ((v - ymin) / (ymax - ymin || 1)) * (height - pad * 2);
  const poly = points
    .sort((a, b) => new Date(a.effective_at) - new Date(b.effective_at))
    .map((p) => `${xScale(new Date(p.effective_at).getTime())},${yScale(p.value)}`)
    .join(" ");
  const median = chart.baseline_median;
  const medianY = median ? yScale(parseFloat(median)) : null;
  region.innerHTML = `
    <div class="baseline-chart" role="group" aria-label="${chart.accessible_summary || "HbA1c baseline chart"}">
      <h3>${bl.title || "Personal baseline"}</h3>
      <p id="baseline-summary">${chart.accessible_summary || ""}</p>
      <svg viewBox="0 0 ${width} ${height}" width="${width}" height="${height}" aria-labelledby="baseline-summary">
        <text x="${pad}" y="16" fill="#c8d6e5" font-size="12">${chart.display || ""} (${chart.unit || ""})</text>
        ${medianY !== null ? `<line x1="${pad}" y1="${medianY}" x2="${width - pad}" y2="${medianY}" stroke="#5dade2" stroke-dasharray="4 3" />` : ""}
        <polyline fill="none" stroke="#58d68d" stroke-width="2" points="${poly}" />
        ${points
          .map(
            (p) => `
          <circle cx="${xScale(new Date(p.effective_at).getTime())}" cy="${yScale(p.value)}" r="4" fill="#f7dc6f">
            <title>${p.effective_at}: ${p.value}${p.unit} (${p.source_id})</title>
          </circle>`
          )
          .join("")}
      </svg>
      <div class="baseline-evidence-list" aria-label="Observation evidence links">
        ${points
          .map(
            (p) =>
              `<button type="button" data-revision="${p.revision_id}" aria-label="Open evidence for ${p.effective_at}">Evidence ${p.revision_id.slice(-6)}</button>`
          )
          .join("")}
      </div>
      <pre id="baseline-evidence-detail" class="hidden" aria-live="polite"></pre>
    </div>`;
  region.querySelectorAll("button[data-revision]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const rev = btn.getAttribute("data-revision");
      try {
        const detail = await api(`/observations/${encodeURIComponent(rev)}`);
        const pre = document.getElementById("baseline-evidence-detail");
        pre.classList.remove("hidden");
        pre.textContent = JSON.stringify(detail, null, 2);
      } catch (e) {
        setStatus(String(e.message), "error");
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
  renderBaselineChart(data);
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
  setStatus(wt("status.loading", "Loading…"));
  try {
    const [timeline, brief, inbox, multimodal] = await Promise.all([
      api("/timeline"),
      api("/change-brief"),
      api("/follow-up-inbox"),
      api("/multimodal-review"),
    ]);
    renderTimeline(timeline);
    renderChangeBrief(brief);
    renderInbox(inbox);
    await renderMultimodalReview(multimodal);
    setStatus(wt("status.loaded", "Loaded synthetic workflow state."), "ok");
  } catch (e) {
    if (e.stale) {
      setStatus(wt("status.stale", "Stale action ignored — newer request in flight."), "stale");
      return;
    }
    setStatus(String(e.message), "error");
  }
}

async function runAction(fn) {
  actionGeneration += 1;
  setStatus(wt("status.working", "Working…"));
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
document.getElementById("nav-multimodal-review").addEventListener("click", (e) => {
  e.preventDefault();
  showView("multimodal-review");
});

document.getElementById("study-select")?.addEventListener("change", () =>
  runAction(() => loadMultimodalReview(document.getElementById("study-select").value))
);
document.getElementById("btn-refresh-multimodal")?.addEventListener("click", () =>
  runAction(() => loadMultimodalReview(document.getElementById("study-select").value))
);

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

async function loadCareEpisodeShiftState() {
  careEpisodeShift = await api("/care-episode/state");
  const ob = careEpisodeShift.shift_obligation || {};
  const shiftEl = document.getElementById("shift-status");
  if (shiftEl) {
    const pending = ob.pending_transfer || null;
    shiftEl.textContent = pending
      ? `Shift transfer pending → ${pending.proposed_owner_id} (owner ${ob.accountable_owner_id})`
      : `Shift obligation ${ob.obligation_id || "—"} owned by ${ob.accountable_owner_id || "—"}`;
  }
}

document.getElementById("btn-shift-propose").addEventListener("click", () =>
  runAction(async () => {
    if (!careEpisodeShift) await loadCareEpisodeShiftState();
    const ob = careEpisodeShift.shift_obligation;
    return api("/follow-up/actions", {
      method: "POST",
      body: JSON.stringify({
        action: "propose_transfer",
        obligation_id: ob.obligation_id,
        proposed_owner_id: "care-team-coordinator",
        expected_revision: ob.revision,
        command_key: `shift-propose-${Date.now()}`,
        role: "clinician",
      }),
    }).then(loadCareEpisodeShiftState);
  })
);

document.getElementById("btn-shift-accept").addEventListener("click", () =>
  runAction(async () => {
    if (!careEpisodeShift) await loadCareEpisodeShiftState();
    const ob = careEpisodeShift.shift_obligation;
    const rev = ob.revision + (ob.pending_transfer ? 1 : 0);
    document.getElementById("actor-select").value = "care-team-coordinator";
    return api("/follow-up/actions", {
      method: "POST",
      body: JSON.stringify({
        action: "accept_transfer",
        obligation_id: ob.obligation_id,
        expected_revision: rev,
        command_key: `shift-accept-${Date.now()}`,
        role: "clinician",
      }),
    }).then(loadCareEpisodeShiftState);
  })
);
function escapeHtml(text) {
  return String(text)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

async function renderPatientCompanion() {
  const actor = escapeHtml(document.getElementById("actor-select").value);
  const el = document.getElementById("patient-companion-content");
  try {
    const home = await api(`/patient-companion/follow-up/home?patient_id=${encodeURIComponent(PATIENT_COMPANION_PATIENT_ID)}`);
    const rows = (home.information_requests || [])
      .map((item) => {
        const r = item.request;
        const resps = (item.responses || [])
          .map((x) => {
            const lang = escapeHtml(x.language || "en");
            const dir = lang === "ar" ? "rtl" : "ltr";
            const text = escapeHtml(x.original_text || x.body || "");
            return `<li dir="${dir}">rev ${escapeHtml(x.response_revision)} [${lang}]: ${text}
              <em>(${escapeHtml(x.review_state || x.status)})</em></li>`;
          })
          .join("");
        return `<article class="pc-card"><h3>${escapeHtml(r.patient_visible_wording)}</h3>
          <p>Phase: <strong>${escapeHtml(r.patient_phase)}</strong> · due ${escapeHtml(r.due_at)} · type ${escapeHtml(r.permitted_response_type)}</p>
          <ul>${resps || "<li>No response yet</li>"}</ul></article>`;
      })
      .join("");
    const consents = (home.sharing_consents || [])
      .map(
        (g) =>
          `<li>${escapeHtml(g.scope)} v${escapeHtml(g.grant_version)} — ${g.active ? "active" : "revoked"}</li>`
      )
      .join("");
    el.innerHTML = `<p>Actor: ${actor}</p>${rows || "<p>No requests for this patient.</p>"}<h4>Sharing</h4><ul>${consents || "<li>None</li>"}</ul>`;
  } catch (e) {
    el.textContent = e.message;
  }
}

document.getElementById("nav-patient-companion").addEventListener("click", (ev) => {
  ev.preventDefault();
  showView("patient-companion");
  renderPatientCompanion();
});
document.getElementById("btn-pc-refresh").addEventListener("click", () => runAction(renderPatientCompanion));
document.getElementById("btn-pc-grant-device").addEventListener("click", () =>
  runAction(() =>
    api(`/patient-companion/follow-up/sharing/grant?patient_id=${encodeURIComponent(PATIENT_COMPANION_PATIENT_ID)}`, {
      method: "POST",
      body: JSON.stringify({ scope: "device", command_key: `grant-${Date.now()}` }),
    }).then(renderPatientCompanion)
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
    h: "btn-shift-propose",
    g: "btn-shift-accept",
    c: "btn-close",
    i: "btn-refresh-multimodal",
    v: "btn-load-review",
    y: "btn-pc-refresh",
    f: "btn-refresh-comparison",
    x: "btn-submit-correct",
  };
  const id = map[key];
  if (id) document.getElementById(id)?.click();
});

async function boot() {
  if (window.MedxLocale) {
    const select = document.getElementById("demo-locale-select");
    const locale = (select && select.value) || localStorage.getItem("medx_locale") || "en";
    if (select) select.value = locale;
    await MedxLocale.init({ domains: ["workflow"], locale, applyDom: true });
    select?.addEventListener("change", async () => {
      const lang = select.value;
      localStorage.setItem("medx_locale", lang);
      await MedxLocale.init({ domains: ["workflow"], locale: lang, applyDom: true });
    });
  }
  showView("timeline");
  try {
    meta = await api("/meta");
    await refreshAll();
    await loadCareEpisodeShiftState().catch(() => {});
  } catch (e) {
    setStatus(wt("status.load_failed", "Failed to load demo. Is workflow enabled?"), "error");
  }
}

boot();