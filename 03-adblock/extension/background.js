const RULESET_ID = "orbitpi_rules";

async function initExtension() {
  const data = await chrome.storage.local.get(["enabled", "whitelist", "piUrl", "piKey"]);
  const defaults = {};
  if (typeof data.enabled !== "boolean") defaults.enabled = true;
  if (!Array.isArray(data.whitelist)) defaults.whitelist = [];
  if (!data.piUrl) defaults.piUrl = "http://100.114.148.34:8053";
  if (Object.keys(defaults).length) {
    await chrome.storage.local.set(defaults);
  }
  // Enable native MV3 live badge counter per tab (zero performance overhead)
  if (chrome.declarativeNetRequest.setExtensionActionOptions) {
    await chrome.declarativeNetRequest.setExtensionActionOptions({
      displayActionCountAsBadgeText: true
    });
  }
  await chrome.action.setBadgeBackgroundColor({ color: "#E08263" });
}

chrome.runtime.onInstalled.addListener(initExtension);
chrome.runtime.onStartup.addListener(initExtension);

async function syncWhitelistRules(whitelist) {
  const existing = await chrome.declarativeNetRequest.getDynamicRules();
  const removeRuleIds = existing.map((r) => r.id);
  const addRules = whitelist.map((domain, idx) => ({
    id: 100000 + idx,
    priority: 100,
    action: { type: "allowAllRequests" },
    condition: {
      urlFilter: `||${domain}^`,
      resourceTypes: ["main_frame"]
    }
  }));
  await chrome.declarativeNetRequest.updateDynamicRules({ removeRuleIds, addRules });
}

async function syncDomainToPi4(domain) {
  const { piUrl = "http://100.114.148.34:8053", piKey = "" } = await chrome.storage.local.get(["piUrl", "piKey"]);
  const headers = { "Content-Type": "application/json" };
  if (piKey) headers["X-API-Key"] = piKey;
  const resp = await fetch(`${piUrl.replace(/\/$/, "")}/whitelist`, {
    method: "POST",
    headers,
    body: JSON.stringify({ domain })
  });
  if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
  return await resp.json();
}

chrome.runtime.onMessage.addListener((msg, _sender, sendResponse) => {
  (async () => {
    try {
      if (msg.type === "GET_STATE") {
        const state = await chrome.storage.local.get(["enabled", "whitelist", "piUrl", "piKey"]);
        sendResponse({
          enabled: state.enabled !== false,
          whitelist: state.whitelist || [],
          piUrl: state.piUrl || "http://100.114.148.34:8053",
          piKey: state.piKey || ""
        });
      } else if (msg.type === "TOGGLE_ENABLED") {
        const { enabled = true } = await chrome.storage.local.get(["enabled"]);
        const next = !enabled;
        await chrome.storage.local.set({ enabled: next });
        await chrome.declarativeNetRequest.updateEnabledRulesets(
          next ? { enableRulesetIds: [RULESET_ID] } : { disableRulesetIds: [RULESET_ID] }
        );
        sendResponse({ enabled: next });
      } else if (msg.type === "TOGGLE_WHITELIST" && msg.domain) {
        const dom = msg.domain.toLowerCase();
        const { whitelist = [] } = await chrome.storage.local.get(["whitelist"]);
        const exists = whitelist.includes(dom);
        const next = exists ? whitelist.filter((d) => d !== dom) : [...whitelist, dom];
        await chrome.storage.local.set({ whitelist: next });
        await syncWhitelistRules(next);
        sendResponse({ whitelisted: !exists, whitelist: next });
      } else if (msg.type === "SYNC_PI_WHITELIST" && msg.domain) {
        const res = await syncDomainToPi4(msg.domain.toLowerCase());
        sendResponse({ ok: true, result: res });
      } else if (msg.type === "SAVE_PI_CONFIG") {
        await chrome.storage.local.set({ piUrl: msg.piUrl, piKey: msg.piKey });
        sendResponse({ ok: true });
      }
    } catch (err) {
      sendResponse({ ok: false, error: err.message });
    }
  })();
  return true;
});
