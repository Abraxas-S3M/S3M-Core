const pathParts = window.location.pathname.split("/");
const visitId = pathParts[pathParts.length - 1];
const API = "/api/medx/workflow/telehealth";

async function fetchJson(url, opts) {
  const res = await fetch(url, opts);
  if (!res.ok) throw new Error(await res.text());
  return res.json();
}

async function bootstrap() {
  document.getElementById("visitLabel").textContent = `Visit ${visitId} — SYNTHETIC`;
  const visit = await fetchJson(`${API}/visits/${visitId}`);
  const brief = await fetchJson(`${API}/visits/${visitId}/brief`, { method: "POST" });
  document.getElementById("petPanel").textContent = JSON.stringify(
    { pet_refs: visit.pet_fact_refs, brief },
    null,
    2
  );
  const token = await fetchJson(`${API}/visits/${visitId}/join-token`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ participant_identity: visit.clinician_id, ttl_seconds: 600 }),
  });
  document.getElementById("videoContainer").textContent =
    `Room ${token.room_name} — token issued (expires ${token.expires_at})`;
  drawRpm();
}

function drawRpm() {
  const canvas = document.getElementById("rpmChart");
  if (!canvas) return;
  const ctx = canvas.getContext("2d");
  ctx.strokeStyle = "#2563eb";
  ctx.beginPath();
  const points = [72, 74, 73, 75, 76, 74, 75];
  points.forEach((y, i) => {
    const x = 20 + i * 35;
    const py = 100 - y;
    if (i === 0) ctx.moveTo(x, py);
    else ctx.lineTo(x, py);
  });
  ctx.stroke();
}

bootstrap().catch((err) => {
  document.getElementById("petPanel").textContent = String(err);
});