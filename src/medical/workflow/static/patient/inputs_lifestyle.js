const API = "/api/medx/patient-inputs";
const PATIENT_ID = "urn:medx:internal:patient:verified-001";

document.getElementById("life-form").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  const body = {
    patient_id: PATIENT_ID,
    category: "activity",
    schema_type: "omnh:StepCount",
    payload: { step_count: Number(document.getElementById("steps").value) },
    provenance: {
      source: "device",
      source_detail: "synthetic-wearable",
      measured_at: new Date(document.getElementById("measured-at").value).toISOString(),
      verified: false,
    },
  };
  const resp = await fetch(`${API}/lifestyle`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  document.getElementById("result").textContent = JSON.stringify(await resp.json(), null, 2);
});