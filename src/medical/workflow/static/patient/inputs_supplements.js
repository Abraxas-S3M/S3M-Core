const API = "/api/medx/patient-inputs";
const PATIENT_ID = "urn:medx:internal:patient:verified-001";

document.getElementById("supp-form").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  const body = {
    patient_id: PATIENT_ID,
    dsld_product_id: document.getElementById("dsld").value,
    free_text_botanical: document.getElementById("botanical").value,
    provenance: {
      source: "patient",
      measured_at: new Date(document.getElementById("measured-at").value).toISOString(),
      verified: false,
    },
  };
  const resp = await fetch(`${API}/supplements`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  document.getElementById("result").textContent = JSON.stringify(await resp.json(), null, 2);
});