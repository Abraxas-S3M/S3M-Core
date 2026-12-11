const API = "/api/medical/precision";
const FIXTURE_TOKEN = "medx-synthetic-fixture-v1";
const CLINICIAN_ACTOR = "care-team-radiologist";

let ceilingScore = 0.88;
let caseId = "syn-precision-001";

function headers() {
  return {
    "X-Medx-Fixture-Actor": CLINICIAN_ACTOR,
    "X-Medx-Fixture-Token": FIXTURE_TOKEN,
    "Content-Type": "application/json",
  };
}

function escapeHtml(text) {
  return String(text)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function pct(value) {
  return `${Math.round(value * 100)}%`;
}

function renderScoreBar(score, ceiling) {
  const width = Math.round(score * 100);
  const left = Math.round(ceiling * 100);
  return `<div class="score-bar-wrap" role="img" aria-label="Score ${pct(score)}, ceiling ${pct(ceiling)}">
    <div class="score-bar-fill" style="width:${width}%"></div>
    <span class="score-bar-ceiling" style="left:${left}%" aria-hidden="true"></span>
  </div>`;
}

async function loadCase() {
  const status = document.getElementById("status");
  try {
    const def = await fetch(`${API}/cases/default`).then((r) => r.json());
    caseId = def.case_id || caseId;
    const data = await fetch(`${API}/cases/${encodeURIComponent(caseId)}/clinician`, {
      headers: headers(),
    }).then((r) => {
      if (!r.ok) throw new Error(r.status + " " + r.statusText);
      return r.json();
    });
    ceilingScore = data.ceiling_score;
    document.getElementById("draft-banner").textContent = data.draft_notice;
    const sig = data.signature;
    document.getElementById("signature-summary").innerHTML = `
      <h3>${escapeHtml(sig.title)}</h3>
      <p>${escapeHtml(sig.summary)}</p>
      <ul>${(sig.markers || [])
        .map(
          (m) =>
            `<li><strong>${escapeHtml(m.gene)}</strong> ${escapeHtml(m.variant)} — ${escapeHtml(
              m.effect
            )}</li>`
        )
        .join("")}</ul>`;
    const diffBody = document.getElementById("differential-body");
    diffBody.innerHTML = data.differential
      .map(
        (d) =>
          `<tr tabindex="0"><th scope="row">${escapeHtml(d.label)}</th><td>${pct(
            d.probability
          )}</td></tr>`
      )
      .join("");
    document.getElementById("remainder-line").textContent = `Remainder (unlisted hypotheses): ${pct(
      data.remainder_probability
    )}`;
    document.getElementById(
      "next-test-line"
    ).innerHTML = `<strong>Next-best test:</strong> ${escapeHtml(data.next_best_test.name)} — ${escapeHtml(
      data.next_best_test.rationale
    )}`;
  const routesBody = document.getElementById("routes-body");
    routesBody.innerHTML = data.routes
      .map((route, idx) => {
        let scoreCell;
        if (route.gate) {
          const cls = route.gate === "HOLD" ? "gate-label hold" : "gate-label";
          scoreCell = `<span class="${cls}" data-testid="gate-label">${escapeHtml(route.gate)}</span>`;
        } else if (route.score != null) {
          scoreCell = renderScoreBar(route.score, ceilingScore);
        } else {
          scoreCell = "—";
        }
        const dimBtn = route.gate
          ? "—"
          : `<button type="button" data-route-id="${escapeHtml(route.route_id)}" class="dim-open">Breakdown</button>`;
        return `<tr tabindex="0" data-row="${idx}">
          <th scope="row">${escapeHtml(route.name)}</th>
          <td>${escapeHtml(route.role_label)}</td>
          <td>${scoreCell}</td>
          <td>${dimBtn}</td>
        </tr>`;
      })
      .join("");
    routesBody.querySelectorAll(".dim-open").forEach((btn) => {
      btn.addEventListener("click", () => openDrawer(btn.getAttribute("data-route-id")));
    });
    status.textContent = "Loaded synthetic precision case.";
  } catch (err) {
    status.textContent = String(err);
  }
}

async function openDrawer(routeId) {
  const drawer = document.getElementById("dimension-drawer");
  const content = document.getElementById("drawer-content");
  const sens = document.getElementById("sensitivity-list");
  drawer.hidden = false;
  drawer.focus();
  content.textContent = "Loading…";
  const row = await fetch(
    `${API}/cases/${encodeURIComponent(caseId)}/routes/${encodeURIComponent(routeId)}/dimensions`,
    { headers: headers() }
  ).then((r) => r.json());
  content.innerHTML = `<p><strong>${escapeHtml(row.name)}</strong></p>
    <table class="route-table"><thead><tr><th>Dimension</th><th>Weight</th><th>Score</th><th>Citations</th></tr></thead>
    <tbody>${(row.dimension_breakdown || [])
      .map(
        (d) => `<tr>
          <th scope="row">${escapeHtml(d.dimension)}</th>
          <td>${pct(d.weight)}</td>
          <td>${pct(d.score)}</td>
          <td>${(d.citations || []).map((c) => escapeHtml(c.label)).join("; ")}</td>
        </tr>`
      )
      .join("")}</tbody></table>`;
  sens.innerHTML = (row.score_sensitivity || [])
    .map(
      (s) =>
        `<li>${escapeHtml(s.factor)} — ${escapeHtml(s.direction)} (${escapeHtml(s.magnitude)})</li>`
    )
    .join("");
}

document.getElementById("drawer-close").addEventListener("click", () => {
  document.getElementById("dimension-drawer").hidden = true;
});

document.getElementById("btn-approve-patient").addEventListener("click", async () => {
  const res = await fetch(`${API}/cases/${encodeURIComponent(caseId)}/patient-release`, {
    method: "POST",
    headers: headers(),
  });
  const status = document.getElementById("status");
  if (!res.ok) {
    status.textContent = "Release failed: " + (await res.text());
    return;
  }
  status.textContent = "Patient summary approved for portal release (synthetic).";
});

document.addEventListener("keydown", (ev) => {
  if (ev.key === "Escape") {
    document.getElementById("dimension-drawer").hidden = true;
  }
});

loadCase();