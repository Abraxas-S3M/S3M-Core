const API = "/api/medx/workflow/hospital-launch/demo";
const ISS = "https://ehr.sim.local/fhir";

function setStatus(msg, kind = "") {
  const el = document.getElementById("status");
  el.textContent = msg;
  el.className = "status " + kind;
}

async function post(path, body) {
  const res = await fetch(API + path, {
    method: "POST",
    credentials: "include",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!res.ok) throw new Error(await res.text());
  return res.json();
}

document.getElementById("btn-login").addEventListener("click", async () => {
  try {
    await post("/idp/login", {
      username: document.getElementById("username").value,
      password: document.getElementById("password").value,
    });
    document.getElementById("login-section").classList.add("hidden");
    document.getElementById("encounter-section").classList.remove("hidden");
    setStatus("Signed in to simulated hospital IdP.", "ok");
  } catch (err) {
    setStatus(String(err), "err");
  }
});

async function launchEncounter(encounterId) {
  const launch = await post("/ehr/launch", { iss: ISS, encounter_id: encounterId });
  const url = new URL(window.location.origin + "/medx-hospital-workbench/launch/callback/");
  url.searchParams.set("iss", launch.iss || ISS);
  url.searchParams.set("launch", launch.launch);
  window.location.href = url.toString();
}

document.querySelectorAll(".btn-launch").forEach((btn) => {
  btn.addEventListener("click", () => {
    launchEncounter(btn.getAttribute("data-encounter")).catch((err) => setStatus(String(err), "err"));
  });
});