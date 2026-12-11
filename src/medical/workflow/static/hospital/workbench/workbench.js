const API = "/api/medx/workflow/hospital-launch/demo";

let uiStrings = {};
let layoutDir = "ltr";
let modelReviewState = null;
let selectedCandidateId = null;
let activeHighlightPassage = "";

async function api(path, options = {}) {
  const res = await fetch(API + path, { credentials: "include", ...options });
  if (!res.ok) throw new Error(res.status + " " + (await res.text()));
  return res.json();
}

function t(key) {
  return uiStrings[key] || key;
}

function applyLanguage(lang) {
  document.documentElement.lang = lang === "ar" ? "ar" : "en";
  document.documentElement.dir = layoutDir;
  const sel = document.getElementById("language-select");
  if (sel) sel.value = lang === "ar" ? "ar" : "en";
}

function escapeHtml(text) {
  return String(text || "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;");
}

function renderProvenanceChip(prov) {
  const engineKey = prov.engine_label_key || "provenance_engine_internal";
  const engine = t(engineKey);
  return `<button type="button" class="provenance-chip" data-testid="provenance-chip" aria-label="${engine}">
    <span class="chip-engine">${escapeHtml(engine)}</span>
    <span class="chip-model">${t("provenance_model")}: <code>${escapeHtml(prov.model_id)}</code></span>
    <span class="chip-revision">${t("provenance_revision")}: <code>${escapeHtml(prov.model_revision)}</code></span>
    <span class="chip-time">${t("provenance_generated_at")}: ${escapeHtml(prov.generated_at)}</span>
    <span class="chip-cost">${t("provenance_cost")}: ${escapeHtml(prov.synthetic_cost_usd)} ${escapeHtml(prov.currency || "USD")}</span>
    <span class="chip-draft">${t("draft_banner")}</span>
  </button>`;
}

function highlightReportPassage(reportText, passage) {
  if (!reportText || !passage) return escapeHtml(reportText || "");
  const idx = reportText.indexOf(passage);
  if (idx < 0) {
    return `${escapeHtml(reportText)}<p class="meta">${escapeHtml(t("highlight_note"))}</p>`;
  }
  const before = reportText.slice(0, idx);
  const after = reportText.slice(idx + passage.length);
  return `${escapeHtml(before)}<mark class="citation-hit" data-testid="citation-highlight">${escapeHtml(passage)}</mark>${escapeHtml(after)}`;
}

function renderModelDrafts(review) {
  const root = document.getElementById("model-drafts-panel");
  if (!root) return;
  modelReviewState = review;
  uiStrings = review.ui_strings || uiStrings;
  layoutDir = review.layout_direction || layoutDir;
  applyLanguage(review.language || "en");
  const items = review.items || [];
  if (!items.length) {
    root.innerHTML = `<p>${escapeHtml(t("empty_model_drafts"))}</p>`;
    return;
  }
  const disagreement = review.disagreement;
  const containerClass = disagreement ? "model-drafts disagreement-grid" : "model-drafts";
  const cards = items
    .map((item) => {
      const prov = item.provenance || {};
      const passage = ((item.passages || []).find((p) => !p.restricted && p.passage) || {}).passage || "";
      return `<article class="model-draft-card" data-candidate="${escapeHtml(item.candidate_id)}" data-passage="${escapeHtml(passage)}">
        ${renderProvenanceChip(prov)}
        <p class="draft-summary">${escapeHtml(item.summary)}</p>
        <p class="meta"><strong>${escapeHtml(item.producer_id)}</strong> · ${escapeHtml(item.comparison_disposition || "")}</p>
      </article>`;
    })
    .join("");
  root.innerHTML = `
    <h2>${escapeHtml(t("model_drafts_heading"))}</h2>
    ${disagreement ? `<p class="disagreement-banner" data-testid="disagreement-banner">${escapeHtml(t("disagreement_heading"))}</p>` : ""}
    <div class="${containerClass}">${cards}</div>
    <div class="review-actions" role="group" aria-label="Clinician review">
      <button type="button" id="btn-accept-draft" data-testid="btn-accept-draft">${escapeHtml(t("btn_accept"))}</button>
      <button type="button" id="btn-edit-draft" data-testid="btn-edit-draft">${escapeHtml(t("btn_edit"))}</button>
      <button type="button" id="btn-reject-draft" data-testid="btn-reject-draft">${escapeHtml(t("btn_reject"))}</button>
    </div>
  `;
  if (!selectedCandidateId && items[0]) selectedCandidateId = items[0].candidate_id;
  root.querySelectorAll(".provenance-chip, .model-draft-card").forEach((el) => {
    el.addEventListener("click", () => {
      const card = el.closest(".model-draft-card");
      if (!card) return;
      selectedCandidateId = card.getAttribute("data-candidate");
      activeHighlightPassage = card.getAttribute("data-passage") || "";
      refreshReportHighlight();
    });
  });
  document.getElementById("btn-accept-draft")?.addEventListener("click", () => submitReview("accept"));
  document.getElementById("btn-edit-draft")?.addEventListener("click", () => submitReview("correct"));
  document.getElementById("btn-reject-draft")?.addEventListener("click", () => submitReview("dismiss"));
}

let lastReportPlain = "";

function refreshReportHighlight() {
  const cited = document.getElementById("cited-passage");
  if (!cited || !activeHighlightPassage) return;
  cited.innerHTML = highlightReportPassage(lastReportPlain, activeHighlightPassage);
}

async function loadModelReview(lang) {
  const language = lang || (document.getElementById("language-select")?.value || "en");
  const review = await api(`/workbench/model-review?language=${encodeURIComponent(language)}`);
  renderModelDrafts(review);
  return review;
}

async function submitReview(action) {
  if (!modelReviewState || !(modelReviewState.items || []).length) return;
  const cand =
    modelReviewState.items.find((p) => p.candidate_id === selectedCandidateId) || modelReviewState.items[0];
  let corrected_summary = null;
  if (action === "correct") {
    const edited = window.prompt("Clinician correction (synthetic):", cand.summary.slice(0, 200));
    if (!edited) return;
    corrected_summary = edited;
  }
  const dismiss_reason = action === "dismiss" ? "Rejected in hospital workbench — do not propagate." : null;
  await api(
    `/workbench/route-decisions/${encodeURIComponent(modelReviewState.route_decision_id)}/review`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        action,
        expected_candidate_id: cand.candidate_id,
        expected_candidate_revision: cand.candidate_revision,
        expected_evidence_revision_id: modelReviewState.current_evidence_revision_id,
        corrected_summary,
        dismiss_reason,
        idempotency_key: `wb-${action}-${Date.now()}`,
      }),
    }
  );
  document.getElementById("status").textContent = t("review_submitted");
  await loadModelReview();
}

function showView(name) {
  for (const id of ["home", "timeline", "follow-up", "report", "rpm", "patient"]) {
    const viewId = id === "patient" ? "patient-responses" : id;
    document.getElementById("view-" + viewId).classList.toggle("hidden", id !== name);
    const navKey = id === "patient" ? "patient-responses" : id;
    document.getElementById("nav-" + navKey).classList.toggle("active", id === name);
  }
}

document.querySelectorAll(".nav-tabs a").forEach((a) => {
  a.addEventListener("click", (e) => {
    e.preventDefault();
    const slug = a.id.replace("nav-", "");
    showView(slug === "patient-responses" ? "patient" : slug);
  });
});

function renderSparkline(values, band) {
  if (!values || !values.length) return "<p><em>No RPM readings yet.</em></p>";
  const min = Math.min(...values, band?.low ?? values[0]);
  const max = Math.max(...values, band?.high ?? values[0]);
  const span = max - min || 1;
  const points = values
    .map((v, i) => {
      const x = (i / Math.max(values.length - 1, 1)) * 280 + 10;
      const y = 90 - ((v - min) / span) * 70;
      return `${x},${y}`;
    })
    .join(" ");
  let bandRect = "";
  if (band && band.low != null && band.high != null) {
    const yHi = 90 - ((band.high - min) / span) * 70;
    const yLo = 90 - ((band.low - min) / span) * 70;
    bandRect = `<rect x="10" y="${yHi}" width="280" height="${Math.max(yLo - yHi, 1)}" fill="rgba(46,125,50,0.15)"/>`;
  }
  return `<svg width="300" height="100" role="img" aria-label="RPM trend chart">
    ${bandRect}
    <polyline fill="none" stroke="#1565c0" stroke-width="2" points="${points}" />
  </svg>`;
}

function renderRpmPanel(panel) {
  const ui = panel.ui_strings || {};
  const draft = ui.rpm_draft_banner || panel.draft_label || "DRAFT — clinician review required";
  const programs = (panel.programs || [])
    .map((p) => {
      const alerts = (p.alerts || [])
        .map((a) => `<li><code>${escapeHtml(a.kind)}</code> — ${escapeHtml(a.detail)}</li>`)
        .join("");
      return `<article class="panel">
        <h3>${escapeHtml(p.program_display || p.program_key)}</h3>
        <p class="meta">${escapeHtml(ui.rpm_trend_heading || "Trend vs personal band")}</p>
        ${renderSparkline(p.values_tail, p.personal_band)}
        <p class="meta">${p.insufficient_baseline ? escapeHtml(ui.rpm_insufficient_baseline || "") : ""}</p>
        <ul>${alerts || `<li>${escapeHtml(ui.rpm_no_alerts || "No alerts")}</li>`}</ul>
      </article>`;
    })
    .join("");
  const billing = (panel.billing_periods || [])
    .map(
      (b) =>
        `<li><code>${escapeHtml(b.period_label)}</code> — ${b.reading_days} reading days · ${b.management_minutes} mgmt min</li>`
    )
    .join("");
  return `<p class="synthetic-tag">${escapeHtml(draft)}</p>
    <h2>${escapeHtml(ui.rpm_panel_title || "Remote monitoring")}</h2>
    ${programs}
    <h3>${escapeHtml(ui.rpm_alerts_heading || "Alerts")}</h3>
    <ul>${(panel.alerts || []).map((a) => `<li><code>${escapeHtml(a.kind)}</code> ${escapeHtml(a.detail)}</li>`).join("") || `<li>${escapeHtml(ui.rpm_no_alerts || "None")}</li>`}</ul>
    <h3>${escapeHtml(ui.rpm_billing_heading || "Billing counters")}</h3>
    <ul>${billing}</ul>`;
}

function renderFollowUp(follow) {
  const obId = follow.authoritative_obligation_id;
  const focused = follow.focused_obligation;
  let html = `<p><strong>Unresolved:</strong> ${follow.unresolved_count} · finding <code>${follow.finding_id}</code></p>`;
  if (obId) {
    html += `<p><strong>Authoritative obligation:</strong> <code id="obligation-stable-id">${obId}</code></p>`;
    html += `<button type="button" id="btn-open-obligation">Open obligation detail</button>`;
    html += `<pre id="obligation-detail" class="hidden"></pre>`;
  }
  if (focused) {
    html += `<p>Focused inbox row status: <code>${focused.status}</code></p>`;
  }
  html += `<details><summary>Full inbox JSON</summary><pre>${JSON.stringify(follow, null, 2)}</pre></details>`;
  return html;
}

async function bindObligationOpen(obId) {
  const btn = document.getElementById("btn-open-obligation");
  if (!btn || !obId) return;
  btn.addEventListener("click", async () => {
    const detail = await api(`/workbench/follow-up/obligations/${encodeURIComponent(obId)}`);
    const pre = document.getElementById("obligation-detail");
    pre.textContent = JSON.stringify(detail, null, 2);
    pre.classList.remove("hidden");
  });
}

async function refreshAll() {
  const session = await api("/session");
  const home = await api("/workbench/home");
  const timeline = await api("/workbench/timeline?patient_id=FORGED_SHOULD_IGNORE");
  const follow = await api("/workbench/follow-up");
  const correlation = home.case_correlation || {};
  document.getElementById("view-home").innerHTML = `
    <h2>Active launch context</h2>
    <p><strong>Site:</strong> ${session.site_id}</p>
    <p><strong>Encounter:</strong> ${session.encounter_display} (${session.encounter_id})</p>
    <p><strong>Patient:</strong> ${session.patient_id} · mapping ${session.mapping_id}</p>
    <p><strong>Clinician:</strong> ${session.clinician_id}</p>
    ${
      correlation.integrated
        ? `<p><strong>Case:</strong> ${correlation.case_id} · finding <code>${correlation.finding_id}</code> · obligation <code>${correlation.obligation_id || "—"}</code></p>`
        : `<p><em>No authoritative demo06 correlation for this patient.</em></p>`
    }
  `;
  document.getElementById("view-timeline").innerHTML = `
    <p>Sources: ${JSON.stringify(timeline.data_sources || {})}</p>
    <ul>${(timeline.events || [])
      .map((e) => `<li><code>${e.kind || e.entry_kind || "?"}</code> — ${e.title || e.summary || JSON.stringify(e).slice(0, 120)}</li>`)
      .join("")}</ul>
    <details><summary>Raw timeline</summary><pre>${JSON.stringify(timeline, null, 2)}</pre></details>
  `;
  document.getElementById("view-follow-up").innerHTML = renderFollowUp(follow);
  await bindObligationOpen(follow.authoritative_obligation_id);
  try {
    const rpmPanel = await api("/workbench/rpm");
    document.getElementById("view-rpm").innerHTML = renderRpmPanel(rpmPanel);
  } catch (rpmErr) {
    document.getElementById("view-rpm").innerHTML = `<p class="meta">RPM panel unavailable: ${escapeHtml(String(rpmErr))}</p>`;
  }
  const responses = await api("/workbench/patient-responses");
  document.getElementById("view-patient-responses").innerHTML = `
    <p>${responses.empty_note || `${responses.items.length} patient contribution(s)`}</p>
    <ul>${(responses.items || [])
      .map(
        (i) =>
          `<li><code>${i.contribution_id || i.revision_id}</code> · ${i.review_status || i.submission_status || ""}</li>`
      )
      .join("")}</ul>
    <details><summary>Raw responses</summary><pre>${JSON.stringify(responses, null, 2)}</pre></details>
  `;
  document.getElementById("status").textContent = "Session active — browser patient overrides ignored.";
  document.getElementById("return-ehr").href = home.deep_links.return_to_ehr;
  try {
    const report = await api("/workbench/amended-report");
    const src = report.source_passage || {};
    lastReportPlain = report.cited_passage || "";
    document.getElementById("cited-passage").innerHTML = `
      <h3>${escapeHtml(t("report_body_heading") || "Cited report passage")}</h3>
      <div class="passage-body">${highlightReportPassage(lastReportPlain, activeHighlightPassage)}</div>
      <p class="meta">Evidence revision <code>${src.evidence_revision_id || "—"}</code> · upstream <code>${src.upstream_version || "—"}</code></p>
    `;
  } catch {
    lastReportPlain = "";
    document.getElementById("cited-passage").textContent = "(no amended report for this encounter)";
  }
  await loadModelReview();
}

async function switchEncounter(encounterId) {
  await api("/session/switch-encounter", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ encounter_id: encounterId, patient_id: "browser-forged-patient" }),
  });
  await refreshAll();
}

document.getElementById("btn-switch-imaging").addEventListener("click", () =>
  switchEncounter("enc-demo06-imaging-2026-02-18").catch((e) => alert(e))
);
document.getElementById("btn-switch-demo07").addEventListener("click", () =>
  switchEncounter("enc-demo07-ambulatory-2026-03-05").catch((e) => alert(e))
);

document.getElementById("language-select")?.addEventListener("change", () => {
  loadModelReview().catch((err) => {
    document.getElementById("status").textContent = String(err);
  });
});

if (!window.location.pathname.endsWith("/launch/callback")) {
  refreshAll().catch((err) => {
    document.getElementById("status").textContent = String(err);
  });
}