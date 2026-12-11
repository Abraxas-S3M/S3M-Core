const FIXTURE_TOKEN = "medx-synthetic-fixture-v1";
const ACTOR = "synthetic-patient-demo";
const API = "/api/medx/workflow/patient-companion/demo";
const WORKFLOW_DEMO = "/api/medx/workflow/demo";

let uiStrings = {};
let currentLanguage = "en";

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
  document.getElementById("submit-button").textContent =
    lang === "ar" ? "إرسال" : "Submit";
  document.getElementById("language-select").value = lang;
  const sample =
    lang === "ar"
      ? "عينة مختلطة الاتجاه: تقرير MR-CT-2024-0008 · 2026-05-01 · 8 mm · 6.8 %"
      : "Mixed-direction sample: report MR-CT-2024-0008 · 2026-05-01 · 8 mm · 6.8 %";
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
  try {
    const loc = currentLanguage === "ar" ? "ar" : undefined;
    return new Date(iso).toLocaleString(loc, { dateStyle: "medium", timeStyle: "short" });
  } catch {
    return iso;
  }
}

function reviewLabel(state, submission) {
  if (submission === "validation_failed")
    return currentLanguage === "ar" ? "استلام مع مشكلة تحقق" : "MEDX received — validation issue";
  if (state === "pending_review")
    return currentLanguage === "ar" ? "بانتظار مراجعة الفريق" : "MEDX received — awaiting care-team review";
  if (state === "accepted") return currentLanguage === "ar" ? "راجعه الفريق" : "Reviewed by care team";
  if (state === "discrepancy_noted")
    return currentLanguage === "ar" ? "ملاحظة اختلاف" : "Care team noted discrepancy";
  if (state === "rejected") return currentLanguage === "ar" ? "غير مقبول" : "Not accepted into clinical record";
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
    root.innerHTML =
      currentLanguage === "ar" ? "<p>لا توجد رسائل بعد.</p>" : "<p>No care messages yet.</p>";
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
    root.innerHTML = currentLanguage === "ar" ? "<p>لا إدخالات بعد.</p>" : "<p>No entries yet.</p>";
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
        <button type="button" data-cid="${r.contribution_id}" class="correct-btn">${
          currentLanguage === "ar" ? "تصحيح" : "Correct / add note"
        }</button>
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
let sessionLoadGeneration = 0;

function selectedLocale() {
  return document.getElementById("language-select")?.value || currentLanguage || "en";
}

function applyLocaleWording(item) {
  const req = item?.request || {};
  const wordings = req.locale_wordings || {};
  const locale = selectedLocale();
  const baseLocale = locale.split("-")[0];
  const text = wordings[locale] || wordings[baseLocale] || req.patient_visible_wording || "";
  const el = document.getElementById("request-wording");
  if (el) {
    el.textContent = text;
    el.dir = locale === "ar" ? "rtl" : "ltr";
  }
  document.getElementById("info-phase").textContent = `Phase: ${req.patient_phase || "—"}`;
  activeInfoRequest = req;
}

async function loadInfoRequests(patientId) {
  const res = await fetch(
    `${WORKFLOW_DEMO}/patient-companion/follow-up/home?patient_id=${encodeURIComponent(patientId)}`,
    { headers: headers() }
  );
  if (!res.ok) return;
  const home = await res.json();
  const first = (home.information_requests || [])[0];
  if (first) applyLocaleWording(first);
}

async function loadSession() {
  const gen = sessionLoadGeneration;
  const session = await api("/session");
  if (gen !== sessionLoadGeneration) {
    return session;
  }
  const locale = selectedLocale();
  applyLayout({
    language_preference: locale,
    layout_direction: locale === "ar" ? "rtl" : "ltr",
    ui_strings: session.ui_strings,
  });
  document.getElementById("session-meta").textContent =
    (currentLanguage === "ar" ? "مريض مرتبط " : "Bound patient ") +
    `${session.patient_id} (${session.binding_id})`;
  await loadInfoRequests(session.patient_id);
  if (gen !== sessionLoadGeneration) {
    return session;
  }
  if (activeInfoRequest) {
    applyLocaleWording({ request: activeInfoRequest });
  }
  return session;
}

async function refreshMessages() {
  try {
    const inbox = await api("/messages/inbox");
    const locale = selectedLocale();
    applyLayout({
      language_preference: locale,
      layout_direction: locale === "ar" ? "rtl" : "ltr",
      ui_strings: inbox.ui_strings,
    });
    renderCareMessages(inbox);
    if (activeInfoRequest) {
      applyLocaleWording({ request: activeInfoRequest });
    }
  } catch {
    renderCareMessages({ care_messages: [] });
  }
}

async function refreshList() {
  const rows = await api("/contributions");
  renderEntries(rows);
}

document.getElementById("entry-type").addEventListener("change", toggleFields);

document.getElementById("btn-apply-language").addEventListener("click", async () => {
  const language = document.getElementById("language-select").value;
  sessionLoadGeneration += 1;
  const gen = sessionLoadGeneration;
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
    if (gen !== sessionLoadGeneration) {
      return;
    }
    await refreshMessages();
    if (gen !== sessionLoadGeneration) {
      return;
    }
    const session = await api("/session");
    await loadInfoRequests(session.patient_id);
    if (gen !== sessionLoadGeneration) {
      return;
    }
    if (activeInfoRequest) {
      applyLocaleWording({ request: activeInfoRequest });
    }
    setStatus(uiStrings.status_ready || "Ready.", "state-ready");
    document.body.dataset.sessionReady = "true";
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
    errEl.textContent = currentLanguage === "ar" ? "أدخل الوقت." : "Enter when it happened.";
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
      errEl.textContent = currentLanguage === "ar" ? "العرض مطلوب." : "Symptom label is required.";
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
      errEl.textContent =
        currentLanguage === "ar" ? "الهدف والملاحظة مطلوبان." : "Target contribution and note are required.";
      return;
    }
  }
  try {
    setStatus(currentLanguage === "ar" ? "جاري الإرسال…" : "Submitting…");
    const result = await api("/contributions", { method: "POST", body: JSON.stringify(body) });
    if (result.idempotent_replay)
      setStatus(currentLanguage === "ar" ? "طلب مكرر." : "MEDX already had this request (retry).", "state-ready");
    else if (result.revision && result.revision.submission_status === "validation_failed")
      setStatus(
        currentLanguage === "ar" ? "استلام مع مشاكل." : "MEDX received entry with validation issues.",
        "state-stale"
      );
    else setStatus(currentLanguage === "ar" ? "تم الاستلام." : "MEDX received your entry.", "state-ready");
    await refreshList();
  } catch (e) {
    setStatus(currentLanguage === "ar" ? "فشل الإرسال" : "Submit failed", "state-restricted");
    errEl.textContent = String(e.message || e);
  }
});

document.getElementById("info-response-form").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  if (!activeInfoRequest?.request_id) {
    setStatus("No active information request.", "state-restricted");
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
    setStatus("Response recorded — awaiting care-team review.", "state-ready");
    await loadInfoRequests(session.patient_id);
  } catch (e) {
    setStatus(String(e.message || e), "state-restricted");
  }
});

(async function init() {
  toggleFields();
  const gen = sessionLoadGeneration;
  try {
    await loadSession();
    if (gen !== sessionLoadGeneration) {
      return;
    }
    await refreshMessages();
    if (gen !== sessionLoadGeneration) {
      return;
    }
    await refreshList();
    if (gen !== sessionLoadGeneration) {
      return;
    }
    setStatus(uiStrings.status_ready || "Ready (offline-safe with demo seed).", "state-ready");
    document.body.dataset.sessionReady = "true";
  } catch {
    setStatus("Seed demo workflow first (/api/medx/workflow/demo/seed).", "state-restricted");
  }
})();