const API = "/api/medx/patient-inputs";
const PATIENT_ID = "urn:medx:internal:patient:verified-001";

async function loadCultural() {
  const sel = document.getElementById("cultural");
  const resp = await fetch(`${API}/cultural-foods`);
  const data = await resp.json();
  sel.innerHTML = '<option value="">—</option>';
  for (const food of data.foods || []) {
    const opt = document.createElement("option");
    opt.value = food.id;
    opt.textContent = food.name_en;
    sel.appendChild(opt);
  }
}

document.getElementById("meal-form").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  const measuredAt = document.getElementById("measured-at").value;
  const body = {
    patient_id: PATIENT_ID,
    free_text: document.getElementById("free-text").value,
    barcode: document.getElementById("barcode").value || null,
    cultural_food_id: document.getElementById("cultural").value || null,
    provenance: {
      source: "patient",
      measured_at: new Date(measuredAt).toISOString(),
      verified: false,
    },
  };
  const resp = await fetch(`${API}/meals/json`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  document.getElementById("result").textContent = JSON.stringify(await resp.json(), null, 2);
});

loadCultural();