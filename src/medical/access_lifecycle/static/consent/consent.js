const API_PREFIX = "/api/medx/workflow/patient-companion/consent";
const PATIENT_ID = "patient-demo-alex";
const ACTOR = "demo-patient-alex";

const headers = () => ({
  "Content-Type": "application/json",
  "X-Medx-Fixture-Actor": ACTOR,
  "X-Medx-Fixture-Token": "medx-synthetic-fixture-v1",
});

async function api(path, options = {}) {
  const res = await fetch(`${API_PREFIX}${path}`, {
    ...options,
    headers: { ...headers(), ...(options.headers || {}) },
  });
  if (!res.ok) {
    const body = await res.text();
    throw new Error(body || res.statusText);
  }
  return res.json();
}

function locale() {
  return document.getElementById("locale-select").value || "en";
}

function isRtl() {
  return locale() === "ar";
}

async function loadStrings() {
  const s = await api(`/strings?locale=${encodeURIComponent(locale())}`);
  document.documentElement.lang = locale();
  document.body.dir = isRtl() ? "rtl" : "ltr";
  document.getElementById("title").textContent = s.page_title;
  document.getElementById("banner").textContent = s.banner;
  document.getElementById("grants-heading").textContent = s.grants_heading;
  document.getElementById("access-log-heading").textContent = s.access_log_heading;
  document.getElementById("add-grant-heading").textContent = s.add_grant;
  document.getElementById("btn-refresh").textContent = s.refresh;
  document.getElementById("lbl-grantee-ref").textContent = s.grantee_ref;
  document.getElementById("lbl-grantee-type").textContent = s.grantee_type;
  document.getElementById("lbl-categories").textContent = s.categories;
  document.getElementById("lbl-purposes").textContent = s.purposes;
  document.getElementById("lbl-valid-to").textContent = s.valid_to;
  document.getElementById("btn-submit-grant").textContent = s.submit_grant;
  document.getElementById("language-label").textContent = s.language_label;
  document.getElementById("synthetic-label").textContent = s.synthetic_label;
}

async function loadGrants() {
  const data = await api(`/grants?patient_id=${encodeURIComponent(PATIENT_ID)}`);
  const list = document.getElementById("grant-list");
  const grants = data.grants || [];
  if (!grants.length) {
    list.innerHTML = `<li>${(await api(`/strings?locale=${locale()}`)).no_grants}</li>`;
    return;
  }
  const strings = await api(`/strings?locale=${locale()}`);
  list.innerHTML = grants
    .map(
      (g) => `<li class="grant-row">
        <strong>${g.grant_id}</strong> → ${g.grantee.ref} (${g.grantee.type})
        <br/>${g.categories.join(", ")} · ${g.purposes.join(", ")} · ${g.status}
        ${
          g.status === "active"
            ? `<button type="button" data-revoke="${g.grant_id}">${strings.revoke}</button>`
            : ""
        }
      </li>`
    )
    .join("");
  list.querySelectorAll("[data-revoke]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      await api(
        `/grants/${encodeURIComponent(btn.dataset.revoke)}/revoke?patient_id=${encodeURIComponent(PATIENT_ID)}`,
        { method: "POST" }
      );
      await refresh();
    });
  });
}

async function loadAccessLog() {
  const data = await api(`/access-log?patient_id=${encodeURIComponent(PATIENT_ID)}`);
  const list = document.getElementById("access-log");
  const entries = data.entries || [];
  if (!entries.length) {
    const s = await api(`/strings?locale=${locale()}`);
    list.innerHTML = `<li>${s.no_access_log}</li>`;
    return;
  }
  list.innerHTML = entries
    .map(
      (e) =>
        `<li>${e.occurred_at}: <strong>${e.accessor_actor_id}</strong> — ${e.category} / ${e.purpose}${
          e.grant_id ? ` (${e.grant_id})` : ""
        }</li>`
    )
    .join("");
}

async function refresh() {
  await loadStrings();
  await loadGrants();
  await loadAccessLog();
}

document.getElementById("btn-refresh").addEventListener("click", () => refresh());
document.getElementById("locale-select").addEventListener("change", () => refresh());

document.getElementById("grant-form").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  const categories = [...document.querySelectorAll('input[name="cat"]:checked')].map((el) => el.value);
  const purposes = [...document.querySelectorAll('input[name="purp"]:checked')].map((el) => el.value);
  const validRaw = document.getElementById("valid-to").value;
  const body = {
    grantee_type: document.getElementById("grantee-type").value,
    grantee_ref: document.getElementById("grantee-ref").value,
    categories,
    purposes,
    valid_to: validRaw ? new Date(validRaw).toISOString() : null,
  };
  await api(`/grants?patient_id=${encodeURIComponent(PATIENT_ID)}`, {
    method: "POST",
    body: JSON.stringify(body),
  });
  await refresh();
});

refresh();