// Cookiemeldingen en toestemmingsvensters wegklikken op een webpagina in de kiosk.
// Kiosk Player voert dit uit (via DevTools) elke keer dat een pagina op het scherm komt, als
// "Cookiemeldingen automatisch accepteren" aanstaat. Het zoekt eerst naar de knoppen van bekende
// toestemmingspakketten, en daarna naar knoppen met een bekende tekst. Het probeert dat 30 seconden.
// Een melding in een iframe van een ander domein kan het niet bereiken; die klik je één keer met de
// hand weg op de kiosk, de browser onthoudt de keuze.
(() => {
  if (window.__kioskConsentBusy) return;
  window.__kioskConsentBusy = true;

  const SELECTORS = [
    "#onetrust-accept-btn-handler", "#accept-recommended-btn-handler",                  // OneTrust
    "#CybotCookiebotDialogBodyLevelButtonLevelOptinAllowAll",                           // Cookiebot
    "#CybotCookiebotDialogBodyButtonAccept",
    "#didomi-notice-agree-button",                                                      // Didomi
    ".qc-cmp2-summary-buttons button[mode='primary']",                                  // Quantcast
    "#truste-consent-button",                                                           // TrustArc
    "[data-testid='uc-accept-all-button']",                                             // Usercentrics
    ".cky-btn-accept",                                                                  // CookieYes
    ".cmplz-accept",                                                                    // Complianz
    ".iubenda-cs-accept-btn",                                                           // iubenda
    "#cn-accept-cookie",                                                                // Cookie Notice
    ".osano-cm-accept-all",                                                             // Osano
    ".cm-btn-success",                                                                  // Klaro
    "[data-cookiefirst-action='accept']",                                               // CookieFirst
    ".fc-cta-consent",                                                                  // Google Funding Choices
    "#L2AGLb",                                                                          // Google
    ".cc-allow", ".cc-accept-all", "#cookie-accept-all", "#accept-all-cookies",
  ];
  const WORDS = new Set([
    "alles accepteren", "alle cookies accepteren", "accepteer alle cookies", "accepteer alles",
    "accepteren", "accepteer", "cookies accepteren", "accepteer cookies", "akkoord", "ik ga akkoord",
    "ja, ik ga akkoord", "akkoord en doorgaan", "alles toestaan", "alle toestaan", "toestaan",
    "alle cookies toestaan", "prima", "oké", "ok",
    "accept all", "accept all cookies", "accept", "accept cookies", "allow all", "allow all cookies",
    "allow cookies", "i agree", "agree", "agree and continue", "i accept", "got it",
    "alle akzeptieren", "akzeptieren", "alle cookies akzeptieren", "einverstanden",
    "tout accepter", "accepter", "j'accepte",
  ]);
  const CLICKABLE = "button, [role='button'], a, input[type='button'], input[type='submit']";

  const visible = (el) => {
    const r = el.getBoundingClientRect();
    if (r.width === 0 || r.height === 0) return false;
    const s = getComputedStyle(el);
    return s.visibility !== "hidden" && s.display !== "none" && s.opacity !== "0";
  };
  const label = (el) => (el.innerText || el.value || el.getAttribute("aria-label") || "")
    .trim().toLowerCase().replace(/\s+/g, " ");

  // Het document, iframes van hetzelfde domein, en shadow roots (sommige pakketten verstoppen zich daarin).
  function roots() {
    const docs = [document];
    for (const frame of document.querySelectorAll("iframe")) {
      try { if (frame.contentDocument) docs.push(frame.contentDocument); } catch { /* ander domein */ }
    }
    const out = [];
    for (const doc of docs) {
      out.push(doc);
      for (const el of doc.querySelectorAll("*")) if (el.shadowRoot) out.push(el.shadowRoot);
    }
    return out;
  }

  function clickIn(root) {
    for (const sel of SELECTORS) {
      const el = root.querySelector(sel);
      if (el && visible(el)) { el.click(); return true; }
    }
    for (const el of root.querySelectorAll(CLICKABLE)) {
      const text = label(el);
      if (text.length <= 40 && WORDS.has(text) && visible(el)) { el.click(); return true; }
    }
    return false;
  }

  let tries = 0, clicks = 0;
  const timer = setInterval(() => {
    let clicked = false;
    try { clicked = roots().some(clickIn); } catch { /* volgende keer */ }
    if (clicked) clicks += 1;
    // Na een klik nog even doorgaan: sommige meldingen hebben een tweede stap.
    if (++tries >= 30 || clicks >= 2) {
      clearInterval(timer);
      window.__kioskConsentBusy = false;
    }
  }, 1000);
})();
