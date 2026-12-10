/** SMART callback — exchange authorization code via POST; strip secrets from the location bar. */
(async function handleLaunchCallback() {
  const path = window.location.pathname.replace(/\/$/, "");
  if (!path.endsWith("/launch/callback")) return;
  const params = new URLSearchParams(window.location.search);
  const iss = params.get("iss");
  const launch = params.get("launch");
  if (!launch) return;
  const status = document.getElementById("status");
  try {
    const auth = await fetch("/api/medx/workflow/hospital-launch/demo/authorize", {
      method: "POST",
      credentials: "include",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        launch,
        scope: "launch launch/patient launch/encounter openid fhirUser",
      }),
    });
    if (!auth.ok) throw new Error(await auth.text());
    const { authorization_code: code } = await auth.json();
    const ex = await fetch("/api/medx/workflow/hospital-launch/demo/session/exchange", {
      method: "POST",
      credentials: "include",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ code }),
    });
    if (!ex.ok) throw new Error(await ex.text());
    window.location.replace("/medx-hospital-workbench/");
    return;
  } catch (err) {
    if (status) status.textContent = "Launch failed: " + err;
  }
})();