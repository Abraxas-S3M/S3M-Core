const FIXTURE_TOKEN = "medx-synthetic-fixture-v1";
const API = "/api/medx/workflow/demo";

let meta = { default_task_id: "", default_record_id: "" };
let actionGeneration = 0;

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
  for (const v of ["timeline", "change-brief", "inbox", "multimodal-review"]) {
    document.getElementById("view-" + v).classList.toggle("hidden", v !== name);
    document.getElementById("nav-" + v).classList.toggle("active", v === name);
  }
}

let multimodalState = null;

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
    i: "btn-refresh-multimodal",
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