const API = "/api/medical/precision";
const PATIENT_ACTOR = "demo-patient-alex";
const FIXTURE_TOKEN = "medx-synthetic-fixture-v1";
let caseId = "syn-precision-001";
let locale = "en";

function headers() {
  return {
    "X-Medx-Fixture-Actor": PATIENT_ACTOR,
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

function applyDir() {
  document.documentElement.lang = locale === "ar" ? "ar" : "en";
  document.documentElement.dir = locale === "ar" ? "rtl" : "ltr";
}

function statusClass(status) {
  if (status === "unsafe") return "unsafe";
  if (status === "hold") return "unsafe";
  if (status === "unproven") return "";
  return "proven";
}

async function loadPatientView() {
  const statusEl = document.getElementById("status");
  const content = document.getElementById("content");
  content.hidden = true;
  applyDir();
  try {
    const def = await fetch(`${API}/cases/default`).then((r) => r.json());
    caseId = def.case_id || caseId;
    const res = await fetch(
      `${API}/cases/${encodeURIComponent(caseId)}/patient?locale=${encodeURIComponent(locale)}`,
      { headers: headers() }
    );
    if (res.status === 403) {
      const notice =
        locale === "ar"
          ? "يجب أن يوافق الطبيب على هذا الملخص قبل عرضه في بوابة المريض."
          : "Your clinician must approve this summary before it appears here.";
      document.getElementById("approval-notice").textContent = notice;
      statusEl.textContent =
        locale === "ar"
          ? "في انتظار موافقة الطبيب — لا يمكن عرض الملخص بعد."
          : "Waiting for clinician approval — summary not released yet.";
      return;
    }
    if (!res.ok) throw new Error(res.status + " " + (await res.text()));
    const data = await res.json();
    const exp = data.explanation;
    document.getElementById("approval-notice").textContent = data.draft_notice;
    content.innerHTML = `
      <h2>${escapeHtml(exp.headline)}</h2>
      <section class="patient-block proven" aria-labelledby="proven-h">
        <h3 id="proven-h">${locale === "ar" ? "مثبت / معروف" : "What is supported"}</h3>
        <ul>${exp.proven.map((t) => `<li>${escapeHtml(t)}</li>`).join("")}</ul>
      </section>
      <section class="patient-block" aria-labelledby="unproven-h">
        <h3 id="unproven-h">${locale === "ar" ? "غير مؤكد" : "What is not proven here"}</h3>
        <ul>${exp.unproven.map((t) => `<li>${escapeHtml(t)}</li>`).join("")}</ul>
      </section>
      <section class="patient-block unsafe" aria-labelledby="unsafe-h">
        <h3 id="unsafe-h">${locale === "ar" ? "غير آمن في هذا العرض" : "Marked unsafe in this demo"}</h3>
        <ul>${exp.unsafe.map((t) => `<li>${escapeHtml(t)}</li>`).join("")}</ul>
      </section>
      <section aria-labelledby="options-h">
        <h3 id="options-h">${locale === "ar" ? "الخيارات بلغة بسيطة" : "Options in plain language"}</h3>
        ${exp.options_plain
          .map(
            (o) =>
              `<div class="patient-block ${statusClass(o.status)}"><strong>${escapeHtml(
                o.title
              )}</strong> <span>(${escapeHtml(o.status)})</span></div>`
          )
          .join("")}
      </section>`;
    content.hidden = false;
    statusEl.textContent = locale === "ar" ? "تم تحميل الملخص المعتمد." : "Loaded clinician-approved summary.";
  } catch (err) {
    statusEl.textContent = String(err);
  }
}

document.getElementById("language-select").addEventListener("change", (ev) => {
  locale = ev.target.value;
  loadPatientView();
});

loadPatientView();