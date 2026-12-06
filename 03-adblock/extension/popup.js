let currentDomain = "";

async function refreshUI() {
  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  if (tab && tab.url && tab.url.startsWith("http")) {
    currentDomain = new URL(tab.url).hostname.replace(/^www\./, "");
  }
  document.getElementById("currentDomain").textContent = currentDomain || "N/A";

  const state = await chrome.runtime.sendMessage({ type: "GET_STATE" });
  const badge = document.getElementById("statusBadge");
  const toggleBtn = document.getElementById("toggleGlobalBtn");
  const siteBtn = document.getElementById("toggleSiteBtn");

  badge.textContent = state.enabled ? "Active" : "Paused";
  badge.className = "badge " + (state.enabled ? "on" : "off");
  toggleBtn.textContent = state.enabled ? "ปิดชั่วคราว" : "เปิดใช้งาน Ad Blocker";

  if (!currentDomain) {
    siteBtn.disabled = true;
    siteBtn.textContent = "ไม่รองรับหน้านี้";
  } else {
    const isWL = (state.whitelist || []).includes(currentDomain);
    siteBtn.disabled = false;
    siteBtn.textContent = isWL ? `เลิกยกเว้น ${currentDomain}` : `ยกเว้น ${currentDomain}`;
  }
}

document.getElementById("toggleGlobalBtn").addEventListener("click", async () => {
  await chrome.runtime.sendMessage({ type: "TOGGLE_ENABLED" });
  refreshUI();
});

document.getElementById("toggleSiteBtn").addEventListener("click", async () => {
  if (!currentDomain) return;
  await chrome.runtime.sendMessage({ type: "TOGGLE_WHITELIST", domain: currentDomain });
  refreshUI();
});

refreshUI();
