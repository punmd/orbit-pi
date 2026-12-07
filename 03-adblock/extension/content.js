// OrbitPi Cosmetic Ad Hiding (runs only when extension is active & domain not whitelisted)
(async function () {
  try {
    const host = window.location.hostname.replace(/^www\./, "").toLowerCase();
    const { enabled = true, whitelist = [] } = await chrome.storage.local.get(["enabled", "whitelist"]);
    if (!enabled || whitelist.includes(host)) return;

    const css = `
      ins.adsbygoogle,
      iframe[id^="google_ads_iframe"],
      div[id^="div-gpt-ad"],
      div[data-ad-slot],
      div[data-google-query-id],
      .adsbygoogle,
      .ad-banner,
      .ad-container,
      .ads-box,
      .banner-ads,
      .sponsored-ad,
      .taboola-widget,
      #taboola-below-article-thumbnails,
      .outbrain-widget,
      .mgid-widget {
        display: none !important;
        visibility: hidden !important;
        height: 0 !important;
        min-height: 0 !important;
        margin: 0 !important;
        padding: 0 !important;
      }
    `;
    const style = document.createElement("style");
    style.id = "orbitpi-cosmetic-filter";
    style.textContent = css;
    (document.head || document.documentElement).appendChild(style);
  } catch (_) {}
})();
