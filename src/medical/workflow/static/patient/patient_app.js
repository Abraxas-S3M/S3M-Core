const FIXTURE_TOKEN = "medx-synthetic-fixture-v1";
const ACTOR = "synthetic-patient-demo";
const API = "/api/medx/workflow/patient-companion/demo";
const WORKFLOW_DEMO = "/api/medx/workflow/demo";

function headers() {
  return {
    "X-Medx-Fixture-Actor": ACTOR,
    "X-Medx-Fixture-Token": FIXTURE_TOKEN,
    "Content-Type": "application/json",
  };
}

function setStatus(text, kind) {
  const el = document.getElementById("status");
  el.textContent = text;
  el.className = "status " + (kind || "");
}

function fmtWhen(iso) {
  if (!iso) return "";
  try {
    return new Date(iso).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
  } catch {
    return iso;
  }
}

function reviewLabel(state, submission) {
  if (submission === "validation_failed") return "MEDX received — validation issue";
  if (state === "pending_review") return "MEDX received — awaiting care-team review";
  if (state === "accepted") return "Reviewed by care team";
  if (state === "discrepancy_noted") return "Care team noted discrepancy";
  if (state === "rejected") return "Not accepted into clinical record";
  return state;
}

async function api(path, options) {
  const res = await fetch(API + path, { ...options, headers: { ...headers(), ...(options && options.headers) } });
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

function renderEntries(rows) {
  const root = document.getElementById("entries");
  if (!rows.length) {
    root.innerHTML = "<p>No entries yet.</p>";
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
        <strong>${r.contribution_type.replace(/_/g, " ")}</strong>
        <div>Happened: ${fmtWhen(r.occurred_at)}</div>
        <div>Submitted: ${fmtWhen(r.submitted_at)}</div>
        <div>${reviewLabel(r.review_status, r.submission_status)}</div>
        ${errs ? `<p class="err">${errs}</p>` : ""}
        <button type="button" data-cid="${r.contribution_id}" class="correct-btn">Correct / add note</button>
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
  return document.getElementById("locale-select").value || "en";
}

function applyLocaleWording(item) {
  const req = item?.request || {};
  const wordings = req.locale_wordings || {};
  const locale = selectedLocale();
  const text = wordings[locale] || req.patient_visible_wording || "";
  const el = document.getElementById("request-wording");
  el.textContent = text;
  el.dir = locale === "ar" ? "rtl" : "ltr";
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
  const session = await api("/session");
  document.getElementById("session-meta").textContent =
    `Bound patient ${session.patient_id} (binding ${session.binding_id})`;
  await loadInfoRequests(session.patient_id);
  return session;
}

async function refreshList() {
  const rows = await api("/contributions");
  renderEntries(rows);
}

document.getElementById("entry-type").addEventListener("change", toggleFields);

document.getElementById("submit-form").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  const errEl = document.getElementById("form-errors");
  errEl.textContent = "";
  const type = document.getElementById("entry-type").value;
  const occurredLocal = document.getElementById("occurred-at").value;
  if (!occurredLocal) {
    errEl.textContent = "Enter when it happened.";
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
      errEl.textContent = "Symptom label is required.";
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
      errEl.textContent = "Target contribution and note are required.";
      return;
    }
  }
  try {
    setStatus("Submitting…");
    const result = await api("/contributions", { method: "POST", body: JSON.stringify(body) });
  if (result.idempotent_replay) setStatus("MEDX already had this request (retry).", "state-ready");
  else if (result.revision && result.revision.submission_status === "validation_failed")
      setStatus("MEDX received entry with validation issues.", "state-stale");
    else setStatus("MEDX received your entry.", "state-ready");
    await refreshList();
  } catch (e) {
    setStatus("Submit failed", "state-restricted");
    errEl.textContent = String(e.message || e);
  }
});

document.getElementById("locale-select").addEventListener("change", () => {
  const pid = document.getElementById("session-meta").textContent.match(/patient ([^\s]+)/);
  if (pid) loadInfoRequests(pid[1]);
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
  try {
    await loadSession();
    await refreshList();
    setStatus("Ready (offline-safe with demo seed).", "state-ready");
  } catch (e) {
    setStatus("Seed demo workflow first (/api/medx/workflow/demo/seed).", "state-restricted");
  }
})();