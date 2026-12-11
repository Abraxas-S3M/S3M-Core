const visitId = window.location.pathname.split("/").pop();
const API = "/api/medx/workflow/telehealth";

async function deviceCheck() {
  const preview = document.getElementById("preview");
  try {
    const stream = await navigator.mediaDevices.getUserMedia({ video: true, audio: true });
    preview.srcObject = stream;
    document.getElementById("status").textContent = "Devices OK — SYNTHETIC check";
  } catch (err) {
    document.getElementById("status").textContent = `Device check failed: ${err}`;
  }
}

document.getElementById("joinBtn").addEventListener("click", async () => {
  const visit = await fetch(`${API}/visits/${visitId}`).then((r) => r.json());
  const token = await fetch(`${API}/visits/${visitId}/join-token`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ participant_identity: visit.patient_id, ttl_seconds: 600 }),
  }).then((r) => r.json());
  document.getElementById("status").textContent = `Joined room ${token.room_name} (token expires ${token.expires_at})`;
});

deviceCheck();