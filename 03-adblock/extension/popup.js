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
  const streamingBtn = document.getElementById("toggleStreamingBtn");
  const sponsorBtn = document.getElementById("toggleSponsorBtn");
  const streamSiteBtn = document.getElementById("toggleStreamSiteBtn");
  const siteBtn = document.getElementById("toggleSiteBtn");
  const syncBtn = document.getElementById("syncPiBtn");

  document.getElementById("piUrl").value = state.piUrl || "http://100.114.148.34:8053";
  document.getElementById("piKey").value = state.piKey || "";

  badge.textContent = state.enabled ? "Active" : "Paused";
  badge.className = "badge " + (state.enabled ? "on" : "off");
  toggleBtn.textContent = state.enabled ? "ปิดชั่วคราว" : "เปิดใช้งาน Ad Blocker";

  const streamOn = state.enabled && state.streamingBypass !== false;
  streamingBtn.disabled = !state.enabled;
  streamingBtn.textContent = streamOn ? "ข้ามวิดีโอ: เปิด" : "ข้ามวิดีโอ: ปิด";
  streamingBtn.style.borderColor = streamOn ? "rgba(105,209,149,0.45)" : "rgba(255,255,255,0.16)";
  streamingBtn.style.color = streamOn ? "#69D195" : "#9E9B92";

  const sbOn = state.enabled && state.sponsorBlock !== false;
  sponsorBtn.disabled = !state.enabled;
  sponsorBtn.textContent = sbOn ? "YT Sponsor: เปิด" : "YT Sponsor: ปิด";
  sponsorBtn.style.borderColor = sbOn ? "rgba(105,209,149,0.45)" : "rgba(255,255,255,0.16)";
  sponsorBtn.style.color = sbOn ? "#69D195" : "#9E9B92";

  if (!currentDomain) {
    streamSiteBtn.disabled = true;
    siteBtn.disabled = true;
    syncBtn.disabled = true;
    streamSiteBtn.textContent = "ปิดโหมดวิดีโอเฉพาะเว็บนี้";
    siteBtn.textContent = "ไม่รองรับหน้านี้";
  } else {
    const isWL = (state.whitelist || []).includes(currentDomain);
    const isStreamWL = (state.streamingWhitelist || []).includes(currentDomain);
    streamSiteBtn.disabled = !streamOn || isWL;
    streamSiteBtn.textContent = isStreamWL
      ? `เปิดโหมดวิดีโอกลับบน ${currentDomain}`
      : `ปิดเฉพาะโหมดวิดีโอบน ${currentDomain}`;
    siteBtn.disabled = false;
    syncBtn.disabled = false;
    siteBtn.textContent = isWL ? `เลิกยกเว้น ${currentDomain}` : `ยกเว้น ${currentDomain} (ทั้งเว็บ)`;
  }
}

document.getElementById("toggleGlobalBtn").addEventListener("click", async () => {
  await chrome.runtime.sendMessage({ type: "TOGGLE_ENABLED" });
  setMsg("อัปเดตสถานะแล้ว (รีเฟรชหน้าเว็บเพื่อมีผล)");
  refreshUI();
});

document.getElementById("toggleStreamingBtn").addEventListener("click", async () => {
  const r = await chrome.runtime.sendMessage({ type: "TOGGLE_STREAMING" });
  setMsg(r && r.streamingBypass ? "เปิดโหมดข้ามโฆษณาวิดีโอแล้ว (รีเฟรชหน้าเว็บ)" : "ปิดโหมดข้ามโฆษณาวิดีโอแล้ว (รีเฟรชหน้าเว็บ)");
  refreshUI();
});

document.getElementById("toggleSponsorBtn").addEventListener("click", async () => {
  const r = await chrome.runtime.sendMessage({ type: "TOGGLE_SPONSORBLOCK" });
  setMsg(r && r.sponsorBlock ? "เปิด YouTube SponsorBlock แล้ว (รีเฟรชแท็บ YT)" : "ปิด YouTube SponsorBlock แล้ว");
  refreshUI();
});

document.getElementById("toggleStreamSiteBtn").addEventListener("click", async () => {
  if (!currentDomain) return;
  const r = await chrome.runtime.sendMessage({ type: "TOGGLE_STREAMING_SITE", domain: currentDomain });
  setMsg(r && r.excluded ? `ปิดโหมดวิดีโอบน ${currentDomain} แล้ว (รีเฟรชหน้าเว็บ)` : `เปิดโหมดวิดีโอบน ${currentDomain} แล้ว`);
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
