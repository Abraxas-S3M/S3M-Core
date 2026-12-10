const API = "/api/medx/workflow/hospital-launch/demo";

async function api(path, options = {}) {
  const res = await fetch(API + path, { credentials: "include", ...options });
  if (!res.ok) throw new Error(res.status + " " + (await res.text()));
  return res.json();
}

function showView(name) {
  for (const id of ["home", "timeline", "follow-up", "report"]) {
    document.getElementById("view-" + id).classList.toggle("hidden", id !== name);
    document.getElementById("nav-" + id).classList.toggle("active", id === name);
  }
}

document.querySelectorAll(".nav-tabs a").forEach((a) => {
  a.addEventListener("click", (e) => {
    e.preventDefault();
    showView(a.id.replace("nav-", ""));
  });
});

async function refreshAll() {
  const session = await api("/session");
  const home = await api("/workbench/home");
  const timeline = await api("/workbench/timeline?patient_id=FORGED_SHOULD_IGNORE");
  const follow = await api("/workbench/follow-up");
  document.getElementById("view-home").innerHTML = `
    <h2>Active launch context</h2>
    <p><strong>Site:</strong> ${session.site_id}</p>
    <p><strong>Encounter:</strong> ${session.encounter_display} (${session.encounter_id})</p>
    <p><strong>Patient:</strong> ${session.patient_id} · mapping ${session.mapping_id}</p>
    <p><strong>Clinician:</strong> ${session.clinician_id}</p>
  `;
  document.getElementById("view-timeline").innerHTML =
    "<pre>" + JSON.stringify(timeline, null, 2) + "</pre>";
  document.getElementById("view-follow-up").innerHTML =
    "<pre>" + JSON.stringify(follow, null, 2) + "</pre>";
  document.getElementById("status").textContent = "Session active — browser patient overrides ignored.";
  document.getElementById("return-ehr").href = home.deep_links.return_to_ehr;
  try {
    const report = await api("/workbench/amended-report");
    document.getElementById("cited-passage").textContent = report.cited_passage || "(no passage)";
  } catch {
    document.getElementById("cited-passage").textContent = "(no amended report for this encounter)";
  }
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

if (!window.location.pathname.endsWith("/launch/callback")) {
  refreshAll().catch((err) => {
    document.getElementById("status").textContent = String(err);
  });
}