const RULESET_ID = "orbitpi_rules";

chrome.runtime.onInstalled.addListener(async () => {
  const data = await chrome.storage.local.get(["enabled", "whitelist"]);
  if (typeof data.enabled !== "boolean") {
    await chrome.storage.local.set({ enabled: true, whitelist: [] });
  }
});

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

chrome.runtime.onMessage.addListener((msg, _sender, sendResponse) => {
  (async () => {
    if (msg.type === "GET_STATE") {
      const { enabled = true, whitelist = [] } = await chrome.storage.local.get(["enabled", "whitelist"]);
      sendResponse({ enabled, whitelist });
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
    }
  })();
  return true;
});
