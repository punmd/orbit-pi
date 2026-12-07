let currentDomain = "";

function setMsg(text, isErr = false) {
  const el = document.getElementById("msg");
  el.textContent = text;
  el.style.color = isErr ? "#F08078" : "#69D195";
}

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
  const syncBtn = document.getElementById("syncPiBtn");

  document.getElementById("piUrl").value = state.piUrl || "http://100.114.148.34:8053";
  document.getElementById("piKey").value = state.piKey || "";

  badge.textContent = state.enabled ? "Active" : "Paused";
  badge.className = "badge " + (state.enabled ? "on" : "off");
  toggleBtn.textContent = state.enabled ? "ปิดชั่วคราว" : "เปิดใช้งาน Ad Blocker";

  if (!currentDomain) {
    siteBtn.disabled = true;
    syncBtn.disabled = true;
    siteBtn.textContent = "ไม่รองรับหน้านี้";
  } else {
    const isWL = (state.whitelist || []).includes(currentDomain);
    siteBtn.disabled = false;
    syncBtn.disabled = false;
    siteBtn.textContent = isWL ? `เลิกยกเว้น ${currentDomain}` : `ยกเว้น ${currentDomain} (ในเบราว์เซอร์)`;
  }
}

document.getElementById("toggleGlobalBtn").addEventListener("click", async () => {
  await chrome.runtime.sendMessage({ type: "TOGGLE_ENABLED" });
  setMsg("อัปเดตสถานะแล้ว");
  refreshUI();
});

document.getElementById("toggleSiteBtn").addEventListener("click", async () => {
  if (!currentDomain) return;
  const r = await chrome.runtime.sendMessage({ type: "TOGGLE_WHITELIST", domain: currentDomain });
  setMsg(r.whitelisted ? `ยกเว้น ${currentDomain} แล้ว (รีเฟรชหน้าเว็บ)` : `กลับไปบล็อก ${currentDomain} แล้ว`);
  refreshUI();
});

document.getElementById("syncPiBtn").addEventListener("click", async () => {
  if (!currentDomain) return;
  setMsg("กำลังส่งไป Pi 4 DNS...");
  const r = await chrome.runtime.sendMessage({ type: "SYNC_PI_WHITELIST", domain: currentDomain });
  if (r && r.ok) {
    setMsg(`ซิงก์ยกเว้น ${currentDomain} บน Pi 4 สำเร็จ!`);
  } else {
    setMsg(`ซิงก์ไม่สำเร็จ: ${r?.error || "ตรวจสอบ Key/URL"}`, true);
  }
});

document.getElementById("savePiBtn").addEventListener("click", async () => {
  const piUrl = document.getElementById("piUrl").value.trim();
  const piKey = document.getElementById("piKey").value.trim();
  await chrome.runtime.sendMessage({ type: "SAVE_PI_CONFIG", piUrl, piKey });
  setMsg("บันทึกค่า Pi 4 แล้ว");
});

refreshUI();
