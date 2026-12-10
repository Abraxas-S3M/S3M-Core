const API = "/api/medx/workflow/hospital-launch/demo";

async function api(path, options = {}) {
  const res = await fetch(API + path, { credentials: "include", ...options });
  if (!res.ok) throw new Error(res.status + " " + (await res.text()));
  return res.json();
}

function showView(name) {
  for (const id of ["home", "timeline", "follow-up", "report", "patient"]) {
    const viewId = id === "patient" ? "patient-responses" : id;
    document.getElementById("view-" + viewId).classList.toggle("hidden", id !== name);
    const navKey = id === "patient" ? "patient-responses" : id;
    document.getElementById("nav-" + navKey).classList.toggle("active", id === name);
  }
}

document.querySelectorAll(".nav-tabs a").forEach((a) => {
  a.addEventListener("click", (e) => {
    e.preventDefault();
    const slug = a.id.replace("nav-", "");
    showView(slug === "patient-responses" ? "patient" : slug);
  });
});

function renderFollowUp(follow) {
  const obId = follow.authoritative_obligation_id;
  const focused = follow.focused_obligation;
  let html = `<p><strong>Unresolved:</strong> ${follow.unresolved_count} · finding <code>${follow.finding_id}</code></p>`;
  if (obId) {
    html += `<p><strong>Authoritative obligation:</strong> <code id="obligation-stable-id">${obId}</code></p>`;
    html += `<button type="button" id="btn-open-obligation">Open obligation detail</button>`;
    html += `<pre id="obligation-detail" class="hidden"></pre>`;
  }
  if (focused) {
    html += `<p>Focused inbox row status: <code>${focused.status}</code></p>`;
  }
  html += `<details><summary>Full inbox JSON</summary><pre>${JSON.stringify(follow, null, 2)}</pre></details>`;
  return html;
}

async function bindObligationOpen(obId) {
  const btn = document.getElementById("btn-open-obligation");
  if (!btn || !obId) return;
  btn.addEventListener("click", async () => {
    const detail = await api(`/workbench/follow-up/obligations/${encodeURIComponent(obId)}`);
    const pre = document.getElementById("obligation-detail");
    pre.textContent = JSON.stringify(detail, null, 2);
    pre.classList.remove("hidden");
  });
}

async function refreshAll() {
  const session = await api("/session");
  const home = await api("/workbench/home");
  const timeline = await api("/workbench/timeline?patient_id=FORGED_SHOULD_IGNORE");
  const follow = await api("/workbench/follow-up");
  const correlation = home.case_correlation || {};
  document.getElementById("view-home").innerHTML = `
    <h2>Active launch context</h2>
    <p><strong>Site:</strong> ${session.site_id}</p>
    <p><strong>Encounter:</strong> ${session.encounter_display} (${session.encounter_id})</p>
    <p><strong>Patient:</strong> ${session.patient_id} · mapping ${session.mapping_id}</p>
    <p><strong>Clinician:</strong> ${session.clinician_id}</p>
    ${
      correlation.integrated
        ? `<p><strong>Case:</strong> ${correlation.case_id} · finding <code>${correlation.finding_id}</code> · obligation <code>${correlation.obligation_id || "—"}</code></p>`
        : `<p><em>No authoritative demo06 correlation for this patient.</em></p>`
    }
  `;
  document.getElementById("view-timeline").innerHTML = `
    <p>Sources: ${JSON.stringify(timeline.data_sources || {})}</p>
    <ul>${(timeline.events || [])
      .map((e) => `<li><code>${e.kind || e.entry_kind || "?"}</code> — ${e.title || e.summary || JSON.stringify(e).slice(0, 120)}</li>`)
      .join("")}</ul>
    <details><summary>Raw timeline</summary><pre>${JSON.stringify(timeline, null, 2)}</pre></details>
  `;
  document.getElementById("view-follow-up").innerHTML = renderFollowUp(follow);
  await bindObligationOpen(follow.authoritative_obligation_id);
  const responses = await api("/workbench/patient-responses");
  document.getElementById("view-patient-responses").innerHTML = `
    <p>${responses.empty_note || `${responses.items.length} patient contribution(s)`}</p>
    <ul>${(responses.items || [])
      .map(
        (i) =>
          `<li><code>${i.contribution_id || i.revision_id}</code> · ${i.review_status || i.submission_status || ""}</li>`
      )
      .join("")}</ul>
    <details><summary>Raw responses</summary><pre>${JSON.stringify(responses, null, 2)}</pre></details>
  `;
  document.getElementById("status").textContent = "Session active — browser patient overrides ignored.";
  document.getElementById("return-ehr").href = home.deep_links.return_to_ehr;
  try {
    const report = await api("/workbench/amended-report");
    const src = report.source_passage || {};
    document.getElementById("cited-passage").innerHTML = `
      <p>${report.cited_passage || "(no passage)"}</p>
      <p class="meta">Evidence revision <code>${src.evidence_revision_id || "—"}</code> · upstream <code>${src.upstream_version || "—"}</code></p>
    `;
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