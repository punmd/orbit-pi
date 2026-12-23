const RULESET_ID = "orbitpi_rules";
const STREAMING_SCRIPT_IDS = ["orbitpi-streaming-js", "orbitpi-streaming-css"];
const SPONSORBLOCK_SCRIPT_ID = "orbitpi-sponsorblock-js";
const BUILT_IN_SAFE_HOSTS = ["localhost", "127.0.0.1", "100.114.148.34", "192.168.1.11"];

// Player core URLs allowed when streaming bypass is active so JWPlayer/Video.js
// initializes cleanly (prevents Error 101102) while streaming-bypass.js strips ads.
const PLAYER_CORE_ALLOW_PATTERNS = [
  "||imasdk.googleapis.com/js/sdkloader/ima3.js",
  "||ssl.p.jwpcdn.com^",
  "||content.jwplatform.com^",
  "||cdn.jwplayer.com^"
];

function buildExcludeMatches(whitelist, extraList = []) {
  const excludes = new Set();
  for (const h of BUILT_IN_SAFE_HOSTS) {
    excludes.add(`*://${h}/*`);
  }
  for (const raw of [...(whitelist || []), ...(extraList || [])]) {
    const dom = String(raw || "").trim().toLowerCase().replace(/^www\./, "");
    if (!dom) continue;
    excludes.add(`*://${dom}/*`);
    if (!/^\d+\.\d+\.\d+\.\d+$/.test(dom) && dom !== "localhost") {
      excludes.add(`*://*.${dom}/*`);
    }
  }
  return Array.from(excludes);
}

async function registerScriptsSafe(scripts) {
  try {
    await chrome.scripting.registerContentScripts(
      scripts.map((s) => ({ ...s, matchOriginAsFallback: true }))
    );
  } catch (_) {
    await chrome.scripting.registerContentScripts(scripts);
  }
}

async function syncStreamingScripts(enabled, streamingBypass, whitelist, streamingWhitelist = []) {
  if (!chrome.scripting || !chrome.scripting.registerContentScripts) return;
  try {
    await chrome.scripting.unregisterContentScripts({ ids: STREAMING_SCRIPT_IDS });
  } catch (_) {}

  if (!enabled || !streamingBypass) return;

  const excludeMatches = buildExcludeMatches(whitelist, streamingWhitelist);
  await registerScriptsSafe([
    {
      id: "orbitpi-streaming-css",
      matches: ["http://*/*", "https://*/*"],
      excludeMatches,
      allFrames: true,
      runAt: "document_start",
      css: ["streaming-cleaner.css"]
    },
    {
      id: "orbitpi-streaming-js",
      matches: ["http://*/*", "https://*/*"],
      excludeMatches,
      allFrames: true,
      runAt: "document_start",
      world: "MAIN",
      js: ["streaming-bypass.js"]
    }
  ]);
}

async function syncSponsorBlockScript(enabled, sponsorBlock, whitelist) {
  if (!chrome.scripting || !chrome.scripting.registerContentScripts) return;
  try {
    await chrome.scripting.unregisterContentScripts({ ids: [SPONSORBLOCK_SCRIPT_ID] });
  } catch (_) {}

  const ytWhitelisted = (whitelist || []).some((d) => String(d).toLowerCase().endsWith("youtube.com"));
  if (!enabled || !sponsorBlock || ytWhitelisted) return;

  await chrome.scripting.registerContentScripts([
    {
      id: SPONSORBLOCK_SCRIPT_ID,
      matches: ["https://www.youtube.com/*", "https://m.youtube.com/*", "https://youtube.com/*"],
      allFrames: false,
      runAt: "document_idle",
      js: ["sponsorblock.js"]
    }
  ]);
}

async function syncDynamicRules(enabled, streamingBypass, whitelist) {
  const existing = await chrome.declarativeNetRequest.getDynamicRules();
  const removeRuleIds = existing.map((r) => r.id);
  const addRules = (whitelist || []).map((domain, idx) => ({
    id: 100000 + idx,
    priority: 100,
    action: { type: "allowAllRequests" },
    condition: {
      urlFilter: `||${domain}^`,
      resourceTypes: ["main_frame"]
    }
  }));

  if (enabled && streamingBypass) {
    PLAYER_CORE_ALLOW_PATTERNS.forEach((pattern, idx) => {
      addRules.push({
        id: 200000 + idx,
        priority: 200,
        action: { type: "allow" },
        condition: {
          urlFilter: pattern,
          resourceTypes: ["script", "xmlhttprequest", "sub_frame"]
        }
      });
    });
  }

  await chrome.declarativeNetRequest.updateDynamicRules({ removeRuleIds, addRules });
}

async function getStoredState() {
  const data = await chrome.storage.local.get([
    "enabled",
    "streamingBypass",
    "sponsorBlock",
    "whitelist",
    "streamingWhitelist",
    "piUrl",
    "piKey"
  ]);
  return {
    enabled: data.enabled !== false,
    streamingBypass: data.streamingBypass !== false,
    sponsorBlock: data.sponsorBlock !== false,
    whitelist: Array.isArray(data.whitelist) ? data.whitelist : [],
    streamingWhitelist: Array.isArray(data.streamingWhitelist) ? data.streamingWhitelist : [],
    piUrl: data.piUrl || "http://100.114.148.34:8053",
    piKey: data.piKey || ""
  };
}

async function syncAllRuntime(state) {
  await syncDynamicRules(state.enabled, state.streamingBypass, state.whitelist);
  await syncStreamingScripts(state.enabled, state.streamingBypass, state.whitelist, state.streamingWhitelist);
  await syncSponsorBlockScript(state.enabled, state.sponsorBlock, state.whitelist);
}

async function initExtension() {
  const raw = await chrome.storage.local.get([
    "enabled",
    "streamingBypass",
    "sponsorBlock",
    "whitelist",
    "streamingWhitelist",
    "piUrl"
  ]);
  const defaults = {};
  if (typeof raw.enabled !== "boolean") defaults.enabled = true;
  if (typeof raw.streamingBypass !== "boolean") defaults.streamingBypass = true;
  if (typeof raw.sponsorBlock !== "boolean") defaults.sponsorBlock = true;
  if (!Array.isArray(raw.whitelist)) defaults.whitelist = [];
  if (!Array.isArray(raw.streamingWhitelist)) defaults.streamingWhitelist = [];
  if (!raw.piUrl) defaults.piUrl = "http://100.114.148.34:8053";
  if (Object.keys(defaults).length) {
    await chrome.storage.local.set(defaults);
  }

  const state = await getStoredState();
  await syncAllRuntime(state);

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
        sendResponse(await getStoredState());
      } else if (msg.type === "TOGGLE_ENABLED") {
        const state = await getStoredState();
        state.enabled = !state.enabled;
        await chrome.storage.local.set({ enabled: state.enabled });
        await chrome.declarativeNetRequest.updateEnabledRulesets(
          state.enabled ? { enableRulesetIds: [RULESET_ID] } : { disableRulesetIds: [RULESET_ID] }
        );
        await syncAllRuntime(state);
        sendResponse({ enabled: state.enabled });
      } else if (msg.type === "TOGGLE_STREAMING") {
        const state = await getStoredState();
        state.streamingBypass = !state.streamingBypass;
        await chrome.storage.local.set({ streamingBypass: state.streamingBypass });
        await syncAllRuntime(state);
        sendResponse({ streamingBypass: state.streamingBypass });
      } else if (msg.type === "TOGGLE_SPONSORBLOCK") {
        const state = await getStoredState();
        state.sponsorBlock = !state.sponsorBlock;
        await chrome.storage.local.set({ sponsorBlock: state.sponsorBlock });
        await syncSponsorBlockScript(state.enabled, state.sponsorBlock, state.whitelist);
        sendResponse({ sponsorBlock: state.sponsorBlock });
      } else if (msg.type === "TOGGLE_STREAMING_SITE" && msg.domain) {
        const dom = msg.domain.toLowerCase();
        const state = await getStoredState();
        const exists = state.streamingWhitelist.includes(dom);
        state.streamingWhitelist = exists
          ? state.streamingWhitelist.filter((d) => d !== dom)
          : [...state.streamingWhitelist, dom];
        await chrome.storage.local.set({ streamingWhitelist: state.streamingWhitelist });
        await syncStreamingScripts(state.enabled, state.streamingBypass, state.whitelist, state.streamingWhitelist);
        sendResponse({ excluded: !exists, streamingWhitelist: state.streamingWhitelist });
      } else if (msg.type === "TOGGLE_WHITELIST" && msg.domain) {
        const dom = msg.domain.toLowerCase();
        const state = await getStoredState();
        const exists = state.whitelist.includes(dom);
        state.whitelist = exists ? state.whitelist.filter((d) => d !== dom) : [...state.whitelist, dom];
        await chrome.storage.local.set({ whitelist: state.whitelist });
        await syncAllRuntime(state);
        sendResponse({ whitelisted: !exists, whitelist: state.whitelist });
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
