const FIXTURE_TOKEN = "medx-synthetic-fixture-v1";
const ACTOR = "synthetic-patient-demo";
const SESSION_API = "/api/medx/workflow/patient-companion/demo/session";

function headers() {
  return {
    "X-Medx-Fixture-Actor": ACTOR,
    "X-Medx-Fixture-Token": FIXTURE_TOKEN,
    "Content-Type": "application/json",
  };
}

async function api(path) {
  const res = await fetch(path, { credentials: "include", headers: headers() });
  if (!res.ok) throw new Error(res.status + " " + (await res.text()));
  return res.json();
}

function escapeHtml(text) {
  return String(text || "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;");
}

async function loadDevices() {
  const session = await api(SESSION_API);
  const patientId = session.patient_id;
  const payload = await api(
    `/api/medx/workflow/rpm/companion/devices?patient_id=${encodeURIComponent(patientId)}`
  );
  const ui = payload.ui_strings || {};
  document.getElementById("page-heading").textContent = ui.rpm_devices_heading || "My connected devices";
  document.getElementById("draft-banner").textContent = ui.rpm_draft_banner || payload.draft_label;

  const devices = payload.devices || [];
  document.getElementById("devices-list").innerHTML = devices.length
    ? `<ul>${devices
        .map(
          (d) =>
            `<li><strong>${escapeHtml(d.manufacturer)}</strong> ${escapeHtml(d.deviceName?.[0]?.name || "")} · <code>${escapeHtml(d.id)}</code></li>`
        )
        .join("")}</ul>`
    : "<p><em>No devices registered yet.</em></p>";

  const enrollments = payload.enrollments || [];
  document.getElementById("programs-list").innerHTML = enrollments.length
    ? `<ul>${enrollments
        .map((e) => `<li><code>${escapeHtml(e.program_key)}</code> — ${escapeHtml(e.status)}</li>`)
        .join("")}</ul>`
    : "<p><em>No active RPM programs.</em></p>";

  document.getElementById("status").textContent = "Synthetic RPM device view loaded.";
}

loadDevices().catch((err) => {
  document.getElementById("status").textContent = String(err);
});