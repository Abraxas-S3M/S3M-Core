const FIXTURE_TOKEN = "medx-synthetic-fixture-v1";
const ACTOR = "synthetic-patient-demo";
const API = "/api/medx/workflow/patient-companion/demo";
const WORKFLOW_DEMO = "/api/medx/workflow/demo";

let uiStrings = {};
let currentLanguage = "en";
let infoLoadGeneration = 0;

function s(key, fallback) {
  const val = uiStrings[key];
  return val !== undefined && val !== "" ? val : fallback || key;
}

function onLanguageSelectPreview() {
  const locale = selectedLocale();
  currentLanguage = locale;
  document.documentElement.lang = locale === "ar" ? "ar" : "en";
  document.documentElement.dir = locale === "ar" ? "rtl" : "ltr";
  if (activeInfoRequest) {
    applyLocaleWording({ request: activeInfoRequest });
  }
}

function headers() {
  return {
    "X-Medx-Fixture-Actor": ACTOR,
    "X-Medx-Fixture-Token": FIXTURE_TOKEN,
    "Content-Type": "application/json",
  };
}

function escapeHtml(text) {
  return String(text)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function applyLayout(session) {
  const lang = session.language_preference || "en";
  currentLanguage = lang;
  document.documentElement.lang = lang === "ar" ? "ar" : "en";
  document.documentElement.dir = session.layout_direction || (lang === "ar" ? "rtl" : "ltr");
  uiStrings = session.ui_strings || {};
  document.getElementById("patient-banner").textContent =
    uiStrings.banner ||
    "SYNTHETIC patient companion — not for clinical use.";
  document.getElementById("page-heading").textContent =
    uiStrings.contributions_heading || "My contributions";
  document.getElementById("messages-heading").textContent =
    uiStrings.messages_heading || "Care messages";
  document.getElementById("new-entry-heading").textContent =
    uiStrings.submit_entry || "Submit entry";
  document.getElementById("language-label").textContent =
    uiStrings.language_label || "Language";
  document.getElementById("submit-button").textContent = s("btn_submit", "Submit");
  document.getElementById("btn-apply-language").textContent = s("language_apply", "Apply");
  document.getElementById("language-select").value = lang;
  const sample =
    lang === "ar"
      ? s("mixed_direction_sample_ar", s("mixed_direction_sample", ""))
      : s("mixed_direction_sample", "");
  const sampleEl = document.getElementById("mixed-direction-sample");
  sampleEl.textContent = sample;
  sampleEl.dir = lang === "ar" ? "rtl" : "ltr";
}

function setStatus(text, kind) {
  const el = document.getElementById("status");
  el.textContent = text;
  el.className = "status " + (kind || "");
}

function fmtWhen(iso) {
  if (!iso) return "";
  if (window.MedxLocale && typeof MedxLocale.formatWhen === "function") {
    return MedxLocale.formatWhen(iso, { locale: currentLanguage });
  }
  try {
    const loc = currentLanguage === "ar" ? "ar" : undefined;
    return new Date(iso).toLocaleString(loc, { dateStyle: "medium", timeStyle: "short" });
  } catch {
    return iso;
  }
}

function reviewLabel(state, submission) {
  if (submission === "validation_failed") return s("review.validation_failed");
  if (state === "pending_review") return s("review.pending");
  if (state === "accepted") return s("review.accepted");
  if (state === "discrepancy_noted") return s("review.discrepancy");
  if (state === "rejected") return s("review.rejected");
  return state;
}

async function api(path, options) {
  const res = await fetch(API + path, {
    ...options,
    headers: { ...headers(), ...(options && options.headers) },
  });
  const text = await res.text();
  if (!res.ok) throw new Error(res.status + " " + text);
  return text ? JSON.parse(text) : {};
}

function randomRequestId() {
  return "cr-" + crypto.randomUUID().replace(/-/g, "").slice(0, 24);
}

function toggleFields() {
  const t = document.getElementById("entry-type").value;
  document.getElementById("symptom-fields").classList.toggle("hidden", t !== "symptom_diary");
  document.getElementById("measurement-fields").classList.toggle("hidden", t !== "home_measurement");
  document.getElementById("correction-fields").classList.toggle("hidden", t !== "correction");
}

function renderCareMessages(inbox) {
  const root = document.getElementById("care-messages");
  const cards = inbox.care_messages || [];
  if (!cards.length) {
    root.innerHTML = `<p>${escapeHtml(s("messages.empty", "No care messages yet."))}</p>`;
    return;
  }
  root.innerHTML = cards
    .map((c) => {
      const cls =
        c.delivery_status === "stale_needs_review"
          ? "stale"
          : c.delivered_at
            ? "delivered"
            : "pending";
      const fallback = c.used_fallback
        ? `<p class="err">${escapeHtml(uiStrings.fallback_notice || "Showing English fallback.")}</p>`
        : "";
      return `<article class="message-card ${cls}" dir="${escapeHtml(c.layout_direction || "ltr")}">
        <p><strong>${escapeHtml(c.episode_phase_label || c.episode_phase)}</strong></p>
        <div class="mixed-sample">${escapeHtml(c.text_shown || "")}</div>
        <div>${fmtWhen(c.delivered_at)}</div>
        ${fallback}
      </article>`;
    })
    .join("");
}

function renderEntries(rows) {
  const root = document.getElementById("entries");
  if (!rows.length) {
    root.innerHTML = `<p>${escapeHtml(s("entries.empty", "No entries yet."))}</p>`;
    return;
  }
  root.innerHTML = rows
    .map((r) => {
      const cls =
        r.submission_status === "validation_failed"
          ? "failed"
          : r.review_status === "pending_review"
            ? "pending"
            : "received";
      const errs = (r.validation_errors || []).join("; ");
      return `<article class="entry-card ${cls}">
        <strong>${escapeHtml(r.contribution_type.replace(/_/g, " "))}</strong>
        <div>${fmtWhen(r.occurred_at)}</div>
        <div>${fmtWhen(r.submitted_at)}</div>
        <div>${reviewLabel(r.review_status, r.submission_status)}</div>
        ${errs ? `<p class="err">${escapeHtml(errs)}</p>` : ""}
        <button type="button" data-cid="${r.contribution_id}" class="correct-btn">${escapeHtml(
          s("btn_correct", "Correct / add note")
        )}</button>
      </article>`;
    })
    .join("");
  root.querySelectorAll(".correct-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.getElementById("entry-type").value = "correction";
      document.getElementById("target-id").value = btn.getAttribute("data-cid");
      toggleFields();
      document.getElementById("correction-text").focus();
    });
  });
}

let activeInfoRequest = null;

function selectedLocale() {
  return document.getElementById("language-select")?.value || currentLanguage || "en";
}

function applyLocaleWording(item) {
  const req = item?.request || {};
  const wordings = req.locale_wordings || {};
  const locale = selectedLocale();
  const text = wordings[locale] || req.patient_visible_wording || "";
  const el = document.getElementById("request-wording");
  if (el) {
    el.textContent = text;
    el.dir = locale === "ar" ? "rtl" : "ltr";
  }
  const phaseEl = document.getElementById("info-phase");
  if (phaseEl) {
    phaseEl.textContent = `${s("info.phase", "Phase")}: ${req.patient_phase || "—"}`;
  }
  activeInfoRequest = req;
}

async function loadInfoRequests(patientId) {
  const generation = ++infoLoadGeneration;
  const res = await fetch(
    `${WORKFLOW_DEMO}/patient-companion/follow-up/home?patient_id=${encodeURIComponent(patientId)}`,
    { headers: headers() }
  );
  if (!res.ok) {
    if (activeInfoRequest) applyLocaleWording({ request: activeInfoRequest });
    return;
  }
  const home = await res.json();
  if (generation !== infoLoadGeneration) return;
  const first = (home.information_requests || [])[0];
  if (first) {
    applyLocaleWording(first);
  } else if (activeInfoRequest) {
    applyLocaleWording({ request: activeInfoRequest });
  }
}

async function loadSession() {
  const session = await api("/session");
  applyLayout(session);
  document.getElementById("session-meta").textContent =
    `${s("session.bound_patient", "Bound patient")} ${session.patient_id} (${session.binding_id})`;
  await loadInfoRequests(session.patient_id);
  return session;
}

async function refreshMessages() {
  try {
    const inbox = await api("/messages/inbox");
    applyLayout({
      language_preference: inbox.language_preference,
      layout_direction: inbox.layout_direction,
      ui_strings: inbox.ui_strings,
    });
    renderCareMessages(inbox);
  } catch {
    renderCareMessages({ care_messages: [] });
  }
}

async function refreshList() {
  const rows = await api("/contributions");
  renderEntries(rows);
}

document.getElementById("entry-type").addEventListener("change", toggleFields);

["change", "input"].forEach((evt) => {
  document.getElementById("language-select")?.addEventListener(evt, onLanguageSelectPreview);
});

document.getElementById("btn-apply-language").addEventListener("click", async () => {
  const language = document.getElementById("language-select").value;
  // Update follow-up request copy synchronously (browser acceptance tests apply locale before fetch settles).
  if (activeInfoRequest) {
    applyLocaleWording({ request: activeInfoRequest });
  }
  try {
    const result = await api("/messages/language-preference", {
      method: "POST",
      body: JSON.stringify({ language }),
    });
    applyLayout({
      language_preference: result.preference.language,
      layout_direction: language === "ar" ? "rtl" : "ltr",
      ui_strings: result.ui,
    });
    if (activeInfoRequest) {
      applyLocaleWording({ request: activeInfoRequest });
    }
    await refreshMessages();
    const session = await api("/session");
    await loadInfoRequests(session.patient_id);
    if (activeInfoRequest) {
      applyLocaleWording({ request: activeInfoRequest });
    }
    setStatus(uiStrings.status_ready || "Ready.", "state-ready");
  } catch (e) {
    setStatus(String(e.message || e), "state-restricted");
  }
});

document.getElementById("submit-form").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  const errEl = document.getElementById("form-errors");
  errEl.textContent = "";
  const type = document.getElementById("entry-type").value;
  const occurredLocal = document.getElementById("occurred-at").value;
  if (!occurredLocal) {
    errEl.textContent = s("error.enter_time", "Enter when it happened.");
    return;
  }
  const occurred_at = new Date(occurredLocal).toISOString();
  const client_request_id = randomRequestId();
  const body = {
    client_request_id,
    contribution_type: type,
    occurred_at,
    stated_source: "patient_portal",
  };
  if (type === "symptom_diary") {
    body.symptom_diary = {
      symptom_label: document.getElementById("symptom-label").value.trim(),
      severity: Number(document.getElementById("severity").value),
      notes: document.getElementById("symptom-notes").value,
    };
    if (!body.symptom_diary.symptom_label) {
      errEl.textContent = s("error.symptom_required", "Symptom label is required.");
      return;
    }
  } else if (type === "home_measurement") {
    body.home_measurement = {
      value: document.getElementById("measure-value").value.trim(),
      unit: document.getElementById("measure-unit").value,
      device_label: document.getElementById("device-label").value.trim() || "home_glucometer",
      stated_source: "home_glucometer",
    };
  } else {
    body.correction = {
      targets_contribution_id: document.getElementById("target-id").value.trim(),
      correction_text: document.getElementById("correction-text").value.trim(),
    };
    if (!body.correction.targets_contribution_id || !body.correction.correction_text) {
      errEl.textContent = s("error.correction_required", "Target contribution and note are required.");
      return;
    }
  }
  try {
    setStatus(s("status.submitting", "Submitting…"));
    const result = await api("/contributions", { method: "POST", body: JSON.stringify(body) });
    if (result.idempotent_replay)
      setStatus(s("status.duplicate", "MEDX already had this request (retry)."), "state-ready");
    else if (result.revision && result.revision.submission_status === "validation_failed")
      setStatus(s("status.validation_issues", "MEDX received entry with validation issues."), "state-stale");
    else setStatus(s("status.received", "MEDX received your entry."), "state-ready");
    await refreshList();
  } catch (e) {
    setStatus(s("status.submit_failed", "Submit failed"), "state-restricted");
    errEl.textContent = String(e.message || e);
  }
});

document.getElementById("info-response-form").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  if (!activeInfoRequest?.request_id) {
    setStatus(s("info.no_request", "No active information request."), "state-restricted");
    return;
  }
  const body = document.getElementById("info-response-body").value.trim();
  if (!body) return;
  try {
    const session = await api("/session");
    const res = await fetch(
      `${WORKFLOW_DEMO}/patient-companion/follow-up/requests/${activeInfoRequest.request_id}/responses`,
      {
        method: "POST",
        headers: headers(),
        body: JSON.stringify({
          body,
          command_key: `info-${Date.now()}`,
          patient_id: session.patient_id,
        }),
      }
    );
    if (!res.ok) throw new Error(await res.text());
    setStatus(s("info.response_recorded", "Response recorded — awaiting care-team review."), "state-ready");
    await loadInfoRequests(session.patient_id);
  } catch (e) {
    setStatus(String(e.message || e), "state-restricted");
  }
});

(async function init() {
  toggleFields();
  if (window.MedxLocale) {
    try {
      const hijriToggle = document.getElementById("hijri-toggle");
      if (hijriToggle) {
        hijriToggle.checked = localStorage.getItem("medx_show_hijri") === "1";
        hijriToggle.addEventListener("change", () => {
          MedxLocale.setShowHijri(hijriToggle.checked);
        });
        MedxLocale.setShowHijri(hijriToggle.checked);
      }
    } catch (_e) {
      /* optional */
    }
  }
  try {
    await loadSession();
    await refreshMessages();
    await refreshList();
    setStatus(uiStrings.status_ready || "Ready (offline-safe with demo seed).", "state-ready");
  } catch {
    setStatus(s("seed.required", "Seed demo workflow first."), "state-restricted");
  }
})();