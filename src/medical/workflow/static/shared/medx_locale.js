/**
 * Shared MEDX static locale client (MX-31) — fetches per-domain catalogs, RTL, dates, optional Hijri.
 */
(function (global) {
  const STORAGE_KEY = "medx_locale";
  const HIJRI_KEY = "medx_show_hijri";
  const API_BASE = "/api/medical/i18n";

  let locale = "en";
  let catalogs = {};
  let showHijri = false;

  function normalizeLocale(value) {
    const raw = String(value || "").trim().toLowerCase();
    if (raw === "ar" || raw === "arabic") return "ar";
    return "en";
  }

  function isRtl(lang) {
    return normalizeLocale(lang) === "ar";
  }

  function t(key, fallback) {
    if (catalogs[key]) return catalogs[key];
    const dot = key.indexOf(".");
    if (dot > 0) {
      const domain = key.slice(0, dot);
      const rest = key.slice(dot + 1);
      const bucket = catalogs[domain];
      if (bucket && bucket[rest]) return bucket[rest];
    }
    for (const bucket of Object.values(catalogs)) {
      if (bucket && typeof bucket === "object" && bucket[key]) return bucket[key];
    }
    return fallback !== undefined ? fallback : key;
  }

  async function fetchCatalog(domain, lang) {
    const res = await fetch(
      `${API_BASE}/catalog/${encodeURIComponent(domain)}?locale=${encodeURIComponent(lang)}`
    );
    if (!res.ok) throw new Error(`i18n ${domain}: ${res.status}`);
    return res.json();
  }

  function applyDocumentLocale(lang) {
    locale = normalizeLocale(lang);
    document.documentElement.lang = locale === "ar" ? "ar" : "en";
    document.documentElement.dir = isRtl(locale) ? "rtl" : "ltr";
    try {
      localStorage.setItem(STORAGE_KEY, locale);
    } catch (_e) {
      /* offline demo */
    }
  }

  function gregorianToHijri(year, month, day) {
    if (month < 3) {
      year -= 1;
      month += 12;
    }
    let jd =
      day +
      Math.floor((153 * month - 457) / 5) +
      365 * year +
      Math.floor(year / 4) -
      Math.floor(year / 100) +
      Math.floor(year / 400) +
      1721119;
    let l = jd - 1948440 + 10632;
    const n = Math.floor((l - 1) / 10631);
    l = l - 10631 * n + 354;
    let j =
      Math.floor((10985 - l) / 5316) * Math.floor((50 * l) / 17719) +
      Math.floor(l / 5670) * Math.floor((43 * l) / 15238);
    l =
      l -
      Math.floor((30 - j) / 15) * Math.floor((17719 * j) / 50) -
      Math.floor(j / 16) * Math.floor((15238 * j) / 43) +
      29;
    const hy = 30 * n + j - 30;
    const hm = Math.floor((24 * l) / 709);
    const hd = l - Math.floor((709 * hm) / 24);
    return { hy, hm, hd };
  }

  function toArabicDigits(text) {
    return String(text).replace(/[0-9]/g, (d) => "٠١٢٣٤٥٦٧٨٩"[Number(d)]);
  }

  function formatWhen(iso, opts) {
    if (!iso) return "";
    const lang = (opts && opts.locale) || locale;
    try {
      const dt = new Date(iso);
      const loc = lang === "ar" ? "ar" : undefined;
      let out = dt.toLocaleString(loc, { dateStyle: "medium", timeStyle: "short" });
      if (showHijri || (opts && opts.showHijri)) {
        const parts = dt.toISOString().slice(0, 10).split("-").map(Number);
        const hij = gregorianToHijri(parts[0], parts[1], parts[2]);
        const suffix =
          lang === "ar"
            ? toArabicDigits(`${hij.hd}/${hij.hm}/${hij.hy} هـ`)
            : `${hij.hd}/${hij.hm}/${hij.hy} AH`;
        out = `${out}${lang === "ar" ? "؛ " : "; "}${suffix}`;
      }
      return lang === "ar" ? toArabicDigits(out) : out;
    } catch (_e) {
      return iso;
    }
  }

  function formatDecimal(value, lang) {
    const num = Number(value);
    if (Number.isNaN(num)) return String(value);
    const out = String(Math.round(num * 100) / 100);
    return normalizeLocale(lang || locale) === "ar" ? toArabicDigits(out) : out;
  }

  function applyDom(root) {
    const scope = root || document;
    scope.querySelectorAll("[data-i18n]").forEach((el) => {
      const key = el.getAttribute("data-i18n");
      if (!key) return;
      const text = t(key, el.textContent);
      if (el.tagName === "INPUT" || el.tagName === "TEXTAREA") {
        if (el.hasAttribute("placeholder")) el.placeholder = text;
      } else {
        el.textContent = text;
      }
    });
    scope.querySelectorAll("[data-i18n-placeholder]").forEach((el) => {
      const key = el.getAttribute("data-i18n-placeholder");
      el.placeholder = t(key, el.placeholder || "");
    });
    scope.querySelectorAll("[data-i18n-title]").forEach((el) => {
      const key = el.getAttribute("data-i18n-title");
      el.title = t(key, el.title || "");
    });
  }

  async function init(options) {
    const opts = options || {};
    locale = normalizeLocale(opts.locale || localStorage.getItem(STORAGE_KEY) || "en");
    showHijri = Boolean(opts.showHijri) || localStorage.getItem(HIJRI_KEY) === "1";
    const domains = opts.domains || [];
    if (opts.strings && typeof opts.strings === "object") {
      catalogs._inline = opts.strings;
    }
    for (const domain of domains) {
      catalogs[domain] = await fetchCatalog(domain, locale);
    }
    applyDocumentLocale(locale);
    if (opts.applyDom !== false) applyDom();
    return catalogs;
  }

  function setLocale(lang) {
    applyDocumentLocale(lang);
  }

  function setShowHijri(flag) {
    showHijri = Boolean(flag);
    try {
      localStorage.setItem(HIJRI_KEY, showHijri ? "1" : "0");
    } catch (_e) {
      /* demo */
    }
  }

  const api = {
    init,
    t,
    applyDom,
    formatWhen,
    formatDecimal,
    setLocale,
    setShowHijri,
    get locale() {
      return locale;
    },
    isRtl,
  };
  global.MedxLocale = api;
})(typeof window !== "undefined" ? window : globalThis);