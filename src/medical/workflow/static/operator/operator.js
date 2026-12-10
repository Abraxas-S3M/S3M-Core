const FIXTURE_TOKEN = "medx-synthetic-fixture-v1";
const ACTOR = "demo-operator";

function headers(json) {
  const h = {
    "X-Medx-Fixture-Actor": ACTOR,
    "X-Medx-Fixture-Token": FIXTURE_TOKEN,
  };
  if (json) h["Content-Type"] = "application/json";
  return h;
}

function setStatus(msg, kind) {
  const el = document.getElementById("status");
  el.textContent = msg;
  el.className = "status " + (kind || "");
}

async function fetchStatus() {
  const res = await fetch("/api/medx/fhir/staging/operator/status", { headers: headers() });
  if (!res.ok) throw new Error(await res.text());
  return res.json();
}

async function refresh() {
  const snap = await fetchStatus();
  document.getElementById("snapshot").textContent = JSON.stringify(snap, null, 2);
  setStatus(
    `Site state: ${snap.site_observable_state} · blocked stage: ${snap.blocked_stage || "none"}`,
    snap.site_observable_state === "paused_connector" ? "warn" : "ok"
  );
}

document.getElementById("btn-refresh").addEventListener("click", () => refresh().catch((e) => setStatus(String(e), "error")));

document.getElementById("btn-restore").addEventListener("click", async () => {
  try {
    const res = await fetch("/api/medx/workflow/demo/care-episode/operator/restore", {
      method: "POST",
      headers: headers(true),
    });
    if (!res.ok) throw new Error(await res.text());
    const body = await res.json();
    document.getElementById("identities").textContent = JSON.stringify(body.preserved_identities, null, 2);
    setStatus("Service restored — retry preserved task and referral mapping", "ok");
    document.getElementById("status").dataset.restored = "true";
    await refresh();
  } catch (err) {
    setStatus(String(err), "error");
  }
});

document.getElementById("btn-process").addEventListener("click", async () => {
  try {
    const res = await fetch("/api/medx/fhir/staging/operator/process-handoffs", {
      method: "POST",
      headers: headers(true),
    });
    if (!res.ok) throw new Error(await res.text());
    setStatus("Handoff processing invoked", "ok");
    await refresh();
  } catch (err) {
    setStatus(String(err), "error");
  }
});

document.addEventListener("keydown", (ev) => {
  if (ev.target.matches("input, textarea, select")) return;
  const map = { r: "btn-refresh", s: "btn-restore", p: "btn-process" };
  const id = map[ev.key.toLowerCase()];
  if (id) document.getElementById(id)?.click();
});

refresh().catch((e) => setStatus(String(e), "error"));