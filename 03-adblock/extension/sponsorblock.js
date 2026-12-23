/**
 * OrbitPi YouTube SponsorBlock Lite (Privacy-Preserving Hash Prefix API)
 * Uses SponsorBlock public API (https://sponsor.ajay.app) — Open Source CC BY-NC-SA 4.0
 * Runs only on youtube.com when SponsorBlock toggle is ON.
 */
(function () {
  "use strict";
  if (window.__orbitPiSponsorBlockLoaded) return;
  window.__orbitPiSponsorBlockLoaded = true;

  const CATEGORIES = ["sponsor", "selfpromo", "interaction"];
  const CATEGORY_LABELS = {
    sponsor: "สปอนเซอร์",
    selfpromo: "โปรโมตตัวเอง",
    interaction: "เตือนกดไลก์/ติดตาม"
  };

  let currentVideoId = null;
  let segments = [];
  let skippedKeys = new Set();
  let lastUndoTime = null;
  let toastTimer = null;

  function getVideoId() {
    try {
      const url = new URL(window.location.href);
      if (url.pathname === "/watch") return url.searchParams.get("v");
      if (url.pathname.startsWith("/shorts/")) return url.pathname.split("/")[2] || null;
    } catch (_) {}
    return null;
  }

  async function sha256Prefix(text) {
    const data = new TextEncoder().encode(text);
    const hashBuf = await crypto.subtle.digest("SHA-256", data);
    const hex = Array.from(new Uint8Array(hashBuf))
      .map((b) => b.toString(16).padStart(2, "0"))
      .join("");
    return hex.slice(0, 4);
  }

  async function fetchSegments(videoId) {
    try {
      const prefix = await sha256Prefix(videoId);
      const cats = encodeURIComponent(JSON.stringify(CATEGORIES));
      const resp = await fetch(
        `https://sponsor.ajay.app/api/skipSegments/${prefix}?categories=${cats}`,
        { cache: "no-store" }
      );
      if (!resp.ok) return [];
      const list = await resp.json();
      if (!Array.isArray(list)) return [];
      const match = list.find((item) => item && item.videoID === videoId);
      if (!match || !Array.isArray(match.segments)) return [];
      return match.segments
        .filter((s) => Array.isArray(s.segment) && s.segment.length === 2 && s.segment[1] > s.segment[0] + 1)
        .map((s) => ({
          id: s.UUID || `${s.segment[0]}-${s.segment[1]}`,
          start: s.segment[0],
          end: s.segment[1],
          category: s.category || "sponsor"
        }));
    } catch (_) {
      return [];
    }
  }

  function showToast(label, durationSec, undoToSec) {
    let el = document.getElementById("orbitpi-sb-toast");
    if (!el) {
      el = document.createElement("div");
      el.id = "orbitpi-sb-toast";
      el.style.cssText = [
        "position:fixed",
        "left:20px",
        "bottom:72px",
        "z-index:2147483647",
        "display:flex",
        "align-items:center",
        "gap:10px",
        "padding:8px 14px",
        "border-radius:12px",
        "background:rgba(26,25,24,0.92)",
        "color:#F5F3EE",
        "border:1px solid rgba(224,130,99,0.55)",
        "font:600 12.5px/1.3 'Segoe UI',system-ui,sans-serif",
        "box-shadow:0 8px 24px rgba(0,0,0,0.4)",
        "backdrop-filter:blur(8px)"
      ].join(";");
      document.documentElement.appendChild(el);
    }

    el.textContent = "";
    const txt = document.createElement("span");
    txt.textContent = `OrbitPi: ข้ามช่วง${label} (${Math.round(durationSec)} วิ)`;
    el.appendChild(txt);

    const btn = document.createElement("button");
    btn.textContent = "ย้อนกลับ";
    btn.style.cssText = [
      "padding:3px 8px",
      "border-radius:7px",
      "border:1px solid rgba(255,255,255,0.22)",
      "background:rgba(224,130,99,0.25)",
      "color:#F5F3EE",
      "font:600 11.5px 'Segoe UI',system-ui,sans-serif",
      "cursor:pointer"
    ].join(";");
    btn.onclick = () => {
      const video = document.querySelector("video.html5-main-video") || document.querySelector("video");
      if (video && typeof undoToSec === "number") {
        lastUndoTime = Date.now();
        video.currentTime = undoToSec;
      }
      el.style.display = "none";
    };
    el.appendChild(btn);
    el.style.display = "flex";

    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => {
      if (el) el.style.display = "none";
    }, 4500);
  }

  async function onVideoChange() {
    const vid = getVideoId();
    if (!vid || vid === currentVideoId) return;
    currentVideoId = vid;
    segments = [];
    skippedKeys.clear();
    segments = await fetchSegments(vid);
  }

  function checkAndSkip() {
    if (!segments.length) return;
    if (lastUndoTime && Date.now() - lastUndoTime < 5000) return;

    const video = document.querySelector("video.html5-main-video") || document.querySelector("video");
    if (!video || video.paused || !Number.isFinite(video.currentTime)) return;

    const now = video.currentTime;
    for (const seg of segments) {
      if (skippedKeys.has(seg.id)) continue;
      if (now >= seg.start && now < seg.end - 0.5) {
        skippedKeys.add(seg.id);
        const from = seg.start;
        video.currentTime = seg.end;
        const label = CATEGORY_LABELS[seg.category] || "สปอนเซอร์";
        showToast(label, seg.end - seg.start, from);
        break;
      }
    }
  }

  window.addEventListener("yt-navigate-finish", onVideoChange);
  setInterval(() => {
    onVideoChange();
    checkAndSkip();
  }, 500);
  onVideoChange();
})();
