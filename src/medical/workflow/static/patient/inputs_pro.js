const API = "/api/medx/patient-inputs";
const PATIENT_ID = "urn:medx:internal:patient:verified-001";

document.getElementById("pro-form").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  const body = {
    patient_id: PATIENT_ID,
    instrument_key: "phq9",
    questionnaire_version: "synthetic-v1",
    answers: [{ link_id: "phq9-q9", value: Number(document.getElementById("q9").value) }],
    provenance: {
      source: "patient",
      measured_at: new Date(document.getElementById("measured-at").value).toISOString(),
      verified: false,
    },
  };
  const resp = await fetch(`${API}/pro`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  document.getElementById("result").textContent = JSON.stringify(await resp.json(), null, 2);
});