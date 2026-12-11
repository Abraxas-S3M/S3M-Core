/** Bootstrap en/ar labels for MX-09 patient input static pages. */
(async function bootPatientInputsI18n() {
  if (!window.MedxLocale) return;
  const params = new URLSearchParams(window.location.search);
  const stored = localStorage.getItem("medx_locale") || "en";
  const locale = params.get("locale") || stored;
  await MedxLocale.init({ domains: ["patient_inputs", "workflow"], locale, applyDom: false });
  document.querySelectorAll("[data-pi18n]").forEach((el) => {
    const key = el.getAttribute("data-pi18n");
    if (!key) return;
    const text = MedxLocale.t(`patient_inputs.${key}`, el.textContent);
    if (el.tagName === "INPUT" || el.tagName === "TEXTAREA") {
      if (el.hasAttribute("placeholder")) el.placeholder = text;
    } else if (el.tagName === "BUTTON") {
      el.textContent = text;
    } else {
      el.textContent = text;
    }
  });
  const home = document.querySelector("[data-pi18n-home]");
  if (home) home.textContent = MedxLocale.t("patient_inputs.home_link", home.textContent);
})();