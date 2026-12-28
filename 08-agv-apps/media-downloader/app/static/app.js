// Global state
let currentFilter = 'all';
let allFiles = [];
let lastFilesSignature = '';
let renderedFiles = [];
let pendingDeleteAction = null;
let pendingQuickConvertFile = null;
let selectedConvertFiles = [];
let selectedConvertFormat = 'mp4';
let pollingInterval = null;
let selectedMode = 'video';
let selectedVideoQuality = localStorage.getItem('pmd_quality') || 'best';
let autoSaveToDevice = localStorage.getItem('pmd_autosave') === '1';
let currentSkin = localStorage.getItem('pmd_skin') || 'orbit';
let currentWorkspaceLayout = localStorage.getItem('pmd_layout') || 'express';
let currentLibraryView = localStorage.getItem('pmd_lib_view') || 'list';
let selectedLibraryFiles = new Set();
let autoSavedTaskIds = new Set();
let seenCompletedTaskIds = null;
let readyToSaveFiles = [];
let serverDownloadsDir = '/srv/orbit-pi/data/cloud/files/downloads';
let isHeadlessServer = false;
let selectedSourcePlatform = 'instagram';
let currentScanPlatform = 'instagram';

const PLATFORM_SCAN_UI = {
  instagram: {
    typeOptions: [
      { value: 'all', label: 'ประเภท: ทั้งหมดของ Instagram' },
      { value: 'photo', label: 'เฉพาะ รูปภาพ / อัลบั้ม (Carousel)' },
      { value: 'short', label: 'เฉพาะ คลิปรีล (Reels)' },
      { value: 'igtv', label: 'เฉพาะ IGTV / วิดีโอยาว' },
      { value: 'story', label: 'เฉพาะ สตอรี่ (Story)' },
      { value: 'highlight', label: 'เฉพาะ ไฮไลท์ (Highlight)' },
      { value: 'avatar', label: 'เฉพาะ รูปโปรไฟล์ (Avatar HD)' },
    ],
    sortOptions: [
      { value: 'default', label: 'เรียง: ล่าสุดจากโปรไฟล์ IG' },
      { value: 'reverse', label: 'เรียง: เก่า → ใหม่' },
      { value: 'photos_first', label: 'จัดกลุ่ม: รูปภาพ / อัลบั้ม ขึ้นก่อน' },
      { value: 'videos_first', label: 'จัดกลุ่ม: Reels / วิดีโอ ขึ้นก่อน' },
      { value: 'title_asc', label: 'แคปชั่น: ก-ฮ / A-Z' },
      { value: 'title_desc', label: 'แคปชั่น: ฮ-ก / Z-A' },
    ],
    buttons: {
      video: { show: true, label: 'โหลดเป็น Reels/MP4' },
      audio: { show: true, label: 'โหลดเสียง MP3' },
      photo: { show: true, label: 'โหลดเป็น รูปภาพ/อัลบั้ม' },
    },
  },
  tiktok: {
    typeOptions: [
      { value: 'all', label: 'ประเภท: ทั้งหมดของ TikTok' },
      { value: 'video', label: 'เฉพาะ คลิปวิดีโอ (Video)' },
      { value: 'photo', label: 'เฉพาะ สไลด์รูปภาพ (Photo Mode)' },
      { value: 'story', label: 'เฉพาะ สตอรี่ (Story)' },
      { value: 'avatar', label: 'เฉพาะ รูปโปรไฟล์ (Avatar)' },
    ],
    sortOptions: [
      { value: 'default', label: 'เรียง: ล่าสุดจาก TikTok' },
      { value: 'reverse', label: 'เรียง: เก่า → ใหม่' },
      { value: 'stories_first', label: 'จัดกลุ่ม: สตอรี่ (Story) ขึ้นก่อน' },
      { value: 'photos_first', label: 'จัดกลุ่ม: สไลด์รูปภาพ ขึ้นก่อน' },
      { value: 'videos_first', label: 'จัดกลุ่ม: คลิปวิดีโอ ขึ้นก่อน' },
      { value: 'duration_desc', label: 'ความยาวคลิป: ยาว → สั้น' },
      { value: 'duration_asc', label: 'ความยาวคลิป: สั้น → ยาว' },
      { value: 'title_asc', label: 'แคปชั่น: ก-ฮ / A-Z' },
    ],
    buttons: {
      video: { show: true, label: 'โหลดเป็น วิดีโอ MP4' },
      audio: { show: true, label: 'โหลดเพลง/เสียง MP3' },
      photo: { show: true, label: 'โหลดสไลด์รูปภาพ (JPG)' },
    },
  },
  youtube: {
    typeOptions: [
      { value: 'all', label: 'ประเภท: ทั้งหมดของ YouTube' },
      { value: 'video', label: 'เฉพาะ คลิปวิดีโอ (Video)' },
      { value: 'short', label: 'เฉพาะ YouTube Shorts' },
    ],
    sortOptions: [
      { value: 'default', label: 'เรียง: ล่าสุด / ลำดับเพลย์ลิสต์' },
      { value: 'reverse', label: 'เรียง: เก่า → ใหม่' },
      { value: 'duration_desc', label: 'ความยาวคลิป: ยาว → สั้น' },
      { value: 'duration_asc', label: 'ความยาวคลิป: สั้น → ยาว' },
      { value: 'title_asc', label: 'ชื่อคลิป: ก-ฮ / A-Z' },
      { value: 'title_desc', label: 'ชื่อคลิป: ฮ-ก / Z-A' },
    ],
    buttons: {
      video: { show: true, label: 'โหลดเป็น วิดีโอ MP4' },
      audio: { show: true, label: 'โหลดเพลง/เสียง MP3' },
      photo: { show: false, label: 'โหลดเป็น รูปภาพ' },
    },
  },
  facebook: {
    typeOptions: [
      { value: 'all', label: 'ประเภท: ทั้งหมดของ Facebook' },
      { value: 'video', label: 'เฉพาะ วิดีโอ / Watch' },
      { value: 'short', label: 'เฉพาะ Facebook Reels' },
      { value: 'photo', label: 'เฉพาะ รูปภาพ' },
    ],
    sortOptions: [
      { value: 'default', label: 'เรียง: ล่าสุดจาก Facebook' },
      { value: 'reverse', label: 'เรียง: เก่า → ใหม่' },
      { value: 'duration_desc', label: 'ความยาวคลิป: ยาว → สั้น' },
      { value: 'duration_asc', label: 'ความยาวคลิป: สั้น → ยาว' },
      { value: 'title_asc', label: 'ชื่อโพสต์: ก-ฮ / A-Z' },
    ],
    buttons: {
      video: { show: true, label: 'โหลดเป็น วิดีโอ/Reels (MP4)' },
      audio: { show: true, label: 'โหลดเป็น MP3' },
      photo: { show: false, label: 'โหลดเป็น รูปภาพ' },
    },
  },
  other: {
    typeOptions: [
      { value: 'all', label: 'ประเภท: แสดงทั้งหมด' },
      { value: 'video', label: 'เฉพาะ วิดีโอ (Video)' },
      { value: 'short', label: 'เฉพาะ Reels / Shorts' },
      { value: 'photo', label: 'เฉพาะ รูปภาพ (Image)' },
    ],
    sortOptions: [
      { value: 'default', label: 'เรียง: ล่าสุดจากต้นทาง' },
      { value: 'reverse', label: 'เรียง: ย้อนกลับ (เก่า → ใหม่)' },
      { value: 'duration_desc', label: 'ความยาว: ยาว → สั้น' },
      { value: 'duration_asc', label: 'ความยาว: สั้น → ยาว' },
      { value: 'title_asc', label: 'ชื่อเรื่อง: ก-ฮ / A-Z' },
      { value: 'title_desc', label: 'ชื่อเรื่อง: ฮ-ก / Z-A' },
    ],
    buttons: {
      video: { show: true, label: 'โหลดเป็น วิดีโอ MP4' },
      audio: { show: true, label: 'โหลดเป็น MP3' },
      photo: { show: true, label: 'โหลดเป็น รูปภาพ' },
    },
  },
};

function syncScanControlsForPlatform(platform) {
  const key = PLATFORM_SCAN_UI[platform] ? platform : 'other';
  currentScanPlatform = key;
  const cfg = PLATFORM_SCAN_UI[key];

  const typeSelect = document.getElementById('scan-type-filter');
  if (typeSelect) {
    const prevVal = typeSelect.value || 'all';
    typeSelect.innerHTML = cfg.typeOptions
      .map(opt => `<option value="${opt.value}">${escapeHtml(opt.label)}</option>`)
      .join('');
    const valid = cfg.typeOptions.some(o => o.value === prevVal);
    typeSelect.value = valid ? prevVal : 'all';
  }

  const sortSelect = document.getElementById('scan-sort-select');
  if (sortSelect) {
    const prevSort = sortSelect.value || 'default';
    sortSelect.innerHTML = cfg.sortOptions
      .map(opt => `<option value="${opt.value}">${escapeHtml(opt.label)}</option>`)
      .join('');
    const validSort = cfg.sortOptions.some(o => o.value === prevSort);
    sortSelect.value = validSort ? prevSort : 'default';
  }

  updateScanSelectionSummary();
}

const SOURCE_PLATFORM_META = {
  instagram: {
    label: 'Instagram (IG)',
    stepLabel: 'วางลิงก์จาก Instagram (หน้าเว็บจะดึงหัวข้อและแสดงรายการทั้งหมดให้อัตโนมัติ)',
    placeholder: 'วางลิงก์ Instagram ที่นี่ เช่น https://www.instagram.com/p/... หรือ /reel/... หรือลิงก์หน้าโปรไฟล์',
    badgeClass: 'tesla-badge-accent text-xs px-2.5 py-1 rounded-full font-semibold',
    activeBorder: 'tesla-card-selected',
  },
  tiktok: {
    label: 'TikTok',
    stepLabel: 'วางลิงก์จาก TikTok (หน้าเว็บจะดึงหัวข้อและแสดงรายการทั้งหมดให้อัตโนมัติ)',
    placeholder: 'วางลิงก์ TikTok ที่นี่ เช่น https://www.tiktok.com/@user/video/... หรือ @user/stories หรือลิงก์หน้าโปรไฟล์ https://www.tiktok.com/@user',
    badgeClass: 'tesla-badge-accent text-xs px-2.5 py-1 rounded-full font-semibold',
    activeBorder: 'tesla-card-selected',
  },
  facebook: {
    label: 'Facebook',
    stepLabel: 'วางลิงก์จาก Facebook (หน้าเว็บจะดึงหัวข้อและแสดงรายการทั้งหมดให้อัตโนมัติ)',
    placeholder: 'วางลิงก์ Facebook ที่นี่ เช่น https://www.facebook.com/reel/... หรือ Watch / วิดีโอ',
    badgeClass: 'tesla-badge-accent text-xs px-2.5 py-1 rounded-full font-semibold',
    activeBorder: 'tesla-card-selected',
  },
  youtube: {
    label: 'YouTube',
    stepLabel: 'วางลิงก์อะไรก็ได้ — ระบบตรวจจับแพลตฟอร์มและชนิดไฟล์ให้อัตโนมัติ',
    placeholder: 'วางลิงก์ YouTube เช่น https://www.youtube.com/watch?v=... หรือ Shorts / ช่อง @channel / เพลย์ลิสต์',
    badgeClass: 'tesla-badge-accent text-xs px-2.5 py-1 rounded-full font-semibold',
    activeBorder: 'tesla-card-selected',
  },
  x: {
    label: 'X / Twitter',
    stepLabel: 'วางลิงก์อะไรก็ได้ — ระบบตรวจจับแพลตฟอร์มและชนิดไฟล์ให้อัตโนมัติ',
    placeholder: 'วางลิงก์ X / Twitter เช่น https://x.com/user/status/... (รองรับวิดีโอ GIF และรูปภาพ)',
    badgeClass: 'tesla-badge-accent text-xs px-2.5 py-1 rounded-full font-semibold',
    activeBorder: 'tesla-card-selected',
  },
  files: {
    label: 'ไฟล์ตรง / Cloud',
    stepLabel: 'วางลิงก์อะไรก็ได้ — ระบบตรวจจับแพลตฟอร์มและชนิดไฟล์ให้อัตโนมัติ',
    placeholder: 'วางลิงก์ไฟล์ตรง (.mp4 .mp3 .pdf .zip .apk .jpg) หรือลิงก์ Google Drive / Dropbox / GitHub Release...',
    badgeClass: 'tesla-badge-accent text-xs px-2.5 py-1 rounded-full font-semibold',
    activeBorder: 'tesla-card-selected',
  },
  other: {
    label: 'เว็บทั่วไป / .m3u8',
    stepLabel: 'วางลิงก์อะไรก็ได้ — ระบบตรวจจับแพลตฟอร์มและชนิดไฟล์ให้อัตโนมัติ',
    placeholder: 'วางลิงก์จาก Reddit, Threads, SoundCloud, Vimeo, Twitch, เว็บสตรีม หรือ .m3u8 ที่นี่...',
    badgeClass: 'tesla-badge-accent text-xs px-2.5 py-1 rounded-full font-semibold',
    activeBorder: 'tesla-card-selected',
  },
};

function selectSourcePlatform(platform, focusInput = true) {
  const key = SOURCE_PLATFORM_META[platform] ? platform : 'other';
  selectedSourcePlatform = key;
  const meta = SOURCE_PLATFORM_META[key];

  const buttons = document.querySelectorAll('#source-platform-selector .source-platform-btn');
  buttons.forEach(btn => {
    const p = btn.getAttribute('data-source-platform');
    const isSelected = p === key;
    btn.className = isSelected
      ? 'source-platform-btn tesla-pill-active px-2.5 py-1 text-xs inline-flex items-center gap-1.5 cursor-pointer'
      : 'source-platform-btn tesla-pill-idle px-2.5 py-1 text-xs inline-flex items-center gap-1.5 cursor-pointer';
  });

  const badge = document.getElementById('selected-source-platform-badge');
  if (badge) {
    badge.className = meta.badgeClass;
    badge.textContent = `แหล่งสื่อ: ${meta.label}`;
  }

  const urlInput = document.getElementById('url-input');
  if (urlInput) {
    urlInput.placeholder = meta.placeholder;
    if (focusInput) {
      urlInput.focus();
    }
  }

  syncScanControlsForPlatform(key);
  renderPlatformToolkitBar(key);
}

const PLATFORM_TOOLKITS = {
  instagram: {
    barClass: 'tesla-subpanel rounded-md p-3 space-y-2 transition-all',
    activePillClass: 'platform-tool-pill tesla-pill-active px-2.5 py-1 text-[11px] cursor-pointer transition',
    tools: [
      {
        key: 'all',
        label: 'ทั้งหมด',
        placeholder: 'วางลิงก์ Instagram ที่นี่ เช่น https://www.instagram.com/p/... หรือ /reel/... หรือ /tv/... หรือลิงก์หน้าโปรไฟล์',
        hint: 'รองรับลิงก์ <span class="text-[var(--tesla-accent)] font-mono font-semibold">/p/</span>, <span class="text-[var(--tesla-accent)] font-mono font-semibold">/reel/</span>, <span class="text-[var(--tesla-accent)] font-mono font-semibold">/tv/</span>, ลิงก์แชร์มือถือ <span class="text-[var(--tesla-accent)] font-mono font-semibold">/share/</span>, อัลบั้มหลายรูป และหน้าโปรไฟล์ <span class="text-[var(--tesla-accent)] font-mono font-semibold">@username</span>',
        badge: 'ไม่ต้องใช้ Cookies (สาธารณะ)',
        badgeTone: 'emerald',
        section: 'all',
        typeFilter: 'all',
      },
      {
        key: 'reel',
        label: 'Reels',
        placeholder: 'วางลิงก์ Instagram Reels เช่น https://www.instagram.com/reel/... หรือ https://www.instagram.com/share/reel/...',
        hint: 'ดาวน์โหลดคลิป <b>Reels</b> ความละเอียดเต็มพร้อมเสียง MP4/MP3 (รองรับลิงก์แชร์จากมือถือ <span class="text-[var(--tesla-accent)] font-mono font-semibold">/share/reel/</span> ด้วย)',
        badge: 'ไม่ต้องใช้ Cookies (สาธารณะ)',
        badgeTone: 'emerald',
        section: 'reels',
        typeFilter: 'short',
        mode: 'video',
      },
      {
        key: 'carousel',
        label: 'รูปภาพ / อัลบั้ม',
        placeholder: 'วางลิงก์รูปภาพ / อัลบั้มหลายสไลด์ เช่น https://www.instagram.com/p/... หรือ https://www.instagram.com/share/p/...',
        hint: 'สแกนแยกทุกแผ่นในอัลบั้ม (<b>Carousel</b>) ทั้งรูปและวิดีโอ ให้เลือกพรีวิวหรือโหลดทีละรูป/ทั้งหมดได้แบบ FastDl',
        badge: 'ไม่ต้องใช้ Cookies (สาธารณะ)',
        badgeTone: 'emerald',
        section: 'posts',
        typeFilter: 'photo',
        mode: 'photo',
      },
      {
        key: 'igtv',
        label: 'IGTV / วิดีโอ',
        placeholder: 'วางลิงก์วิดีโอ IGTV เช่น https://www.instagram.com/tv/... หรือโพสต์วิดีโอความยาวเต็ม',
        hint: 'ดาวน์โหลดวิดีโอ <b>IGTV</b> และวิดีโอความยาวเต็มรูปแบบเป็น MP4/MP3 ความละเอียดต้นฉบับ',
        badge: 'ไม่ต้องใช้ Cookies (สาธารณะ)',
        badgeTone: 'emerald',
        section: 'posts',
        typeFilter: 'igtv',
        mode: 'video',
      },
      {
        key: 'story',
        label: 'สตอรี่ (Story)',
        placeholder: 'วางลิงก์สตอรี่หรือหน้าโปรไฟล์ เช่น https://www.instagram.com/stories/username/ หรือ https://www.instagram.com/username/',
        hint: 'ดึง <b>Story</b> ทั้งภาพและวิดีโอของบัญชี (Instagram บังคับใช้ <b>Cookies IG</b> ที่ล็อกอินไว้เพื่อเข้าถึงสตอรี่)',
        badge: 'ต้องใช้ Cookies IG',
        badgeTone: 'amber',
        section: 'stories',
        typeFilter: 'story',
      },
      {
        key: 'highlight',
        label: 'ไฮไลท์',
        placeholder: 'วางลิงก์ไฮไลท์หรือหน้าโปรไฟล์ เช่น https://www.instagram.com/username/highlights/ หรือ /stories/highlights/...',
        hint: 'ดึง <b>Highlights</b> ที่ปักหมุดไว้บนโปรไฟล์ (แนะนำให้ตั้งค่า <b>Cookies IG</b> ในปุ่ม Cookies มุมขวาบนก่อนสแกน)',
        badge: 'ต้องใช้ Cookies IG',
        badgeTone: 'amber',
        section: 'highlights',
        typeFilter: 'highlight',
      },
      {
        key: 'avatar',
        label: 'รูปโปรไฟล์ HD',
        placeholder: 'วางลิงก์โปรไฟล์ เช่น https://www.instagram.com/username/ เพื่อดึงรูปโปรไฟล์ HD และข้อมูลบัญชี',
        hint: 'ดูและดาวน์โหลด<b>รูปโปรไฟล์ความละเอียดสูง (HD)</b> พร้อมสถิติผู้ติดตามของบัญชีสาธารณะได้ทันที',
        badge: 'ไม่ต้องใช้ Cookies (สาธารณะ)',
        badgeTone: 'emerald',
        section: 'avatar',
        typeFilter: 'avatar',
        mode: 'photo',
      },
    ],
  },
  tiktok: {
    barClass: 'tesla-subpanel rounded-md p-3 space-y-2 transition-all',
    activePillClass: 'platform-tool-pill tesla-pill-active px-2.5 py-1 text-[11px] cursor-pointer transition',
    tools: [
      {
        key: 'all',
        label: 'ทั้งหมด',
        placeholder: 'วางลิงก์ TikTok เช่น https://www.tiktok.com/@user/video/... หรือ @user/stories หรือลิงก์สั้น vt.tiktok.com',
        hint: 'รองรับคลิปวิดีโอไร้ลายน้ำ, สไลด์รูปภาพ <span class="text-[var(--tesla-accent)] font-mono font-semibold">/photo/</span>, สตอรี่ <span class="text-[var(--tesla-accent)] font-mono font-semibold">@user/stories</span>, ลิงก์สั้น <span class="text-[var(--tesla-accent)] font-mono font-semibold">vt.tiktok.com</span> และโปรไฟล์ทั้งช่อง',
        badge: 'ไม่ต้องใช้ Cookies (สาธารณะ)',
        badgeTone: 'emerald',
        section: 'all',
        typeFilter: 'all',
      },
      {
        key: 'video',
        label: 'คลิปวิดีโอ (ไร้ลายน้ำ)',
        placeholder: 'วางลิงก์คลิป TikTok เช่น https://www.tiktok.com/@user/video/... หรือ https://vt.tiktok.com/...',
        hint: 'ดาวน์โหลดวิดีโอ <b>TikTok MP4</b> ความละเอียดสูงสุดแบบไม่มีลายน้ำ พร้อมแยกเสียง MP3 ได้',
        badge: 'ไม่ต้องใช้ Cookies (สาธารณะ)',
        badgeTone: 'emerald',
        section: 'videos',
        typeFilter: 'video',
        mode: 'video',
      },
      {
        key: 'photo',
        label: 'สไลด์รูปภาพ (Photo)',
        placeholder: 'วางลิงก์สไลด์รูปภาพ TikTok เช่น https://www.tiktok.com/@user/photo/...',
        hint: 'ดึงรูปภาพทั้งหมดในโพสต์ <b>TikTok Photo Mode</b> ความละเอียดต้นฉบับ พร้อมเพลงประกอบ',
        badge: 'ไม่ต้องใช้ Cookies (สาธารณะ)',
        badgeTone: 'emerald',
        section: 'photos',
        typeFilter: 'photo',
        mode: 'photo',
      },
      {
        key: 'story',
        label: 'สตอรี่ (Story)',
        placeholder: 'วางลิงก์สตอรี่ TikTok เช่น https://www.tiktok.com/@user/stories หรือลิงก์หน้าโปรไฟล์ @user',
        hint: 'ดึง <b>TikTok Story</b> ที่ออนไลน์อยู่ในช่วง 24 ชม. (หากเป็นสตอรี่เฉพาะเพื่อนต้องใส่ <b>Cookies TikTok</b>)',
        badge: 'สาธารณะ / ใช้ Cookies หากเฉพาะเพื่อน',
        badgeTone: 'amber',
        section: 'stories',
        typeFilter: 'story',
      },
      {
        key: 'audio',
        label: 'เพลง / เสียง MP3',
        placeholder: 'วางลิงก์คลิปหรือสไลด์ TikTok เพื่อดึงเฉพาะไฟล์เสียงต้นฉบับ MP3 320kbps',
        hint: 'แปลงคลิปหรือเพลงฮิตจาก TikTok เป็นไฟล์เสียง <b>MP3 320kbps</b> คุณภาพสูงสุดอัตโนมัติ',
        badge: 'ไม่ต้องใช้ Cookies (สาธารณะ)',
        badgeTone: 'emerald',
        section: 'all',
        typeFilter: 'all',
        mode: 'audio',
      },
      {
        key: 'avatar',
        label: 'รูปโปรไฟล์ HD',
        placeholder: 'วางลิงก์หน้าโปรไฟล์ TikTok เช่น https://www.tiktok.com/@username',
        hint: 'ดูสถิติผู้ติดตามและดาวน์โหลด<b>รูปโปรไฟล์ TikTok HD</b> ได้ทันทีจากลิงก์ช่อง',
        badge: 'ไม่ต้องใช้ Cookies (สาธารณะ)',
        badgeTone: 'emerald',
        section: 'avatar',
        typeFilter: 'avatar',
        mode: 'photo',
      },
    ],
  },
  facebook: {
    barClass: 'tesla-subpanel rounded-md p-3 space-y-2 transition-all',
    activePillClass: 'platform-tool-pill tesla-pill-active px-2.5 py-1 text-[11px] cursor-pointer transition',
    tools: [
      {
        key: 'all',
        label: 'ทั้งหมด',
        placeholder: 'วางลิงก์ Facebook เช่น https://www.facebook.com/reel/... หรือ fb.watch/... หรือ /share/r/...',
        hint: 'รองรับ <b>Reels</b>, <b>Watch</b>, วิดีโอเพจ, ลิงก์สั้น <span class="text-[var(--tesla-accent)] font-mono font-semibold">fb.watch</span> และลิงก์แชร์มือถือ <span class="text-[var(--tesla-accent)] font-mono font-semibold">/share/r/</span>, <span class="text-[var(--tesla-accent)] font-mono font-semibold">/share/v/</span>',
        badge: 'ไม่ต้องใช้ Cookies (สาธารณะ)',
        badgeTone: 'emerald',
        typeFilter: 'all',
      },
      {
        key: 'reel',
        label: 'Facebook Reels',
        placeholder: 'วางลิงก์ Facebook Reels เช่น https://www.facebook.com/reel/... หรือ /share/r/...',
        hint: 'ดาวน์โหลด <b>Facebook Reels</b> คมชัดเต็มเฟรมพร้อมเสียง MP4/MP3 (แปลงลิงก์แชร์มือถือให้อัตโนมัติ)',
        badge: 'ไม่ต้องใช้ Cookies (สาธารณะ)',
        badgeTone: 'emerald',
        typeFilter: 'short',
        mode: 'video',
      },
      {
        key: 'video',
        label: 'วิดีโอ / Watch',
        placeholder: 'วางลิงก์วิดีโอ Facebook Watch เช่น https://www.facebook.com/watch/?v=... หรือ fb.watch/...',
        hint: 'ดาวน์โหลดวิดีโอความยาวเต็มและไลฟ์ย้อนหลังบน <b>Facebook Watch</b> ความละเอียด HD/Full HD',
        badge: 'ไม่ต้องใช้ Cookies (สาธารณะ)',
        badgeTone: 'emerald',
        typeFilter: 'video',
        mode: 'video',
      },
      {
        key: 'photo',
        label: 'รูปภาพ / โพสต์',
        placeholder: 'วางลิงก์โพสต์รูปภาพ Facebook เช่น https://www.facebook.com/photo/?fbid=...',
        hint: 'ดึงรูปภาพความละเอียดต้นฉบับจากโพสต์ Facebook (หากเป็นกลุ่มปิดหรือโพสต์เฉพาะเพื่อนให้ใส่ <b>Cookies FB</b>)',
        badge: 'สาธารณะ / ใช้ Cookies หากกลุ่มปิด',
        badgeTone: 'amber',
        typeFilter: 'photo',
        mode: 'photo',
      },
      {
        key: 'audio',
        label: 'เสียง MP3',
        placeholder: 'วางลิงก์คลิป/Reels บน Facebook เพื่อแปลงเป็นไฟล์เสียง MP3 320kbps',
        hint: 'แยกเฉพาะเสียงจากคลิปหรือ Facebook Reels เป็นไฟล์ <b>MP3 320kbps</b> อัตโนมัติ',
        badge: 'ไม่ต้องใช้ Cookies (สาธารณะ)',
        badgeTone: 'emerald',
        typeFilter: 'all',
        mode: 'audio',
      },
    ],
  },
  youtube: {
    barClass: 'tesla-subpanel rounded-md p-3 space-y-2 transition-all',
    activePillClass: 'platform-tool-pill tesla-pill-active px-2.5 py-1 text-[11px] cursor-pointer transition',
    tools: [
      {
        key: 'all',
        label: 'ทั้งหมด',
        placeholder: 'วางลิงก์ YouTube เช่น https://www.youtube.com/watch?v=... หรือ Shorts / ช่อง @channel / เพลย์ลิสต์',
        hint: 'รองรับคลิปความละเอียดสูงสุด <b>4K / 2K / 1080p</b>, <b>Shorts</b>, ทั้งเพลย์ลิสต์ และทั้งช่อง <span class="text-[var(--tesla-accent)] font-mono font-semibold">@channel</span> พร้อมแสดงป้ายความละเอียด',
        badge: 'ไม่ต้องใช้ Cookies (สาธารณะ)',
        badgeTone: 'emerald',
        typeFilter: 'all',
      },
      {
        key: 'video',
        label: 'วิดีโอ 4K / HD',
        placeholder: 'วางลิงก์คลิป YouTube เช่น https://www.youtube.com/watch?v=... หรือ https://youtu.be/...',
        hint: 'ดาวน์โหลดวิดีโอความละเอียดสูงสุด (รวมภาพ+เสียงอัตโนมัติด้วย <b>FFmpeg</b> เป็น MP4)',
        badge: 'สูงสุด 4K / 60fps',
        badgeTone: 'emerald',
        typeFilter: 'video',
        mode: 'video',
      },
      {
        key: 'short',
        label: 'YouTube Shorts',
        placeholder: 'วางลิงก์ YouTube Shorts เช่น https://www.youtube.com/shorts/...',
        hint: 'ดาวน์โหลดคลิปแนวตั้ง <b>YouTube Shorts</b> ความละเอียดเต็มพร้อมเสียง MP4/MP3',
        badge: 'ไม่ต้องใช้ Cookies (สาธารณะ)',
        badgeTone: 'emerald',
        typeFilter: 'short',
        mode: 'video',
      },
      {
        key: 'playlist',
        label: 'เพลย์ลิสต์ / ทั้งช่อง',
        placeholder: 'วางลิงก์เพลย์ลิสต์ (?list=...) หรือหน้าช่อง YouTube เช่น https://www.youtube.com/@channel',
        hint: 'สแกนดึงรายการคลิปทั้งหมดในเพลย์ลิสต์หรือช่อง เพื่อให้เลือกติ๊กโหลดทีละหลายคลิปพร้อมกันได้',
        badge: 'เลือกโหลดเป็นชุดได้',
        badgeTone: 'emerald',
        typeFilter: 'all',
      },
      {
        key: 'audio',
        label: 'เพลง / เสียง MP3',
        placeholder: 'วางลิงก์เพลงหรือเพลย์ลิสต์ YouTube เพื่อโหลดเป็น MP3 320kbps',
        hint: 'สกัดเสียงเพลงและพอดแคสต์จาก YouTube เป็นไฟล์ <b>MP3 320kbps</b> พร้อม Metadata อัตโนมัติ',
        badge: 'MP3 320kbps',
        badgeTone: 'emerald',
        typeFilter: 'all',
        mode: 'audio',
      },
    ],
  },
  other: {
    barClass: 'tesla-subpanel rounded-md p-3 space-y-2 transition-all',
    activePillClass: 'platform-tool-pill tesla-pill-active px-2.5 py-1 text-[11px] cursor-pointer transition',
    tools: [
      {
        key: 'all',
        label: 'เว็บทั่วไป / ทั้งหมด',
        placeholder: 'วางลิงก์หน้าเว็บดูคลิป, X (Twitter), Reddit, Vimeo หรือลิงก์สตรีม .m3u8 ที่นี่...',
        hint: 'รองรับเว็บสตรีมทั่วไป (แกะ <span class="text-[var(--tesla-accent)] font-mono font-semibold">iframe</span> + <span class="text-[var(--tesla-accent)] font-mono font-semibold">.m3u8</span> + <span class="text-[var(--tesla-accent)] font-mono font-semibold">Referer</span> อัตโนมัติ), X (Twitter) และไฟล์สื่อตรง',
        badge: 'สแกนทะลุ iframe อัตโนมัติ',
        badgeTone: 'emerald',
        typeFilter: 'all',
      },
      {
        key: 'web_m3u8',
        label: 'เว็บฝัง .m3u8 / iframe',
        placeholder: 'วางลิงก์ "หน้าเว็บที่เปิดดูคลิป" โดยตรง (รองรับ URL ภาษาไทย / %E0%B8...)',
        hint: 'วางลิงก์หน้าเว็บดูคลิปได้เลย — ระบบจะสแกนหา <b>iframe</b>, <b>PLAYER_CONFIG</b> และลิงก์ <b>.m3u8</b> พร้อมแนบ <b>Referer</b> ให้เอง',
        badge: 'แนะนำสำหรับเว็บดูคลิป',
        badgeTone: 'emerald',
        typeFilter: 'video',
        mode: 'video',
      },
      {
        key: 'direct_m3u8',
        label: 'ลิงก์ .m3u8 ตรง (F12)',
        placeholder: 'วางลิงก์ .m3u8 ที่คัดลอกมาจาก F12 เช่น https://.../playlist.m3u8 (แล้วกด "โหลดตรง (.m3u8)")',
        hint: 'ใช้คู่กับช่อง <b>Referer ต้นทาง</b> และปุ่ม <b>โหลดตรง (.m3u8)</b> ด้านล่าง เมื่อคัดลอกลิงก์สตรีมมาจาก DevTools (F12) เอง',
        badge: 'เปิดช่อง Referer + โหลดตรงให้แล้ว',
        badgeTone: 'amber',
        openAdvanced: true,
        typeFilter: 'all',
        mode: 'video',
      },
      {
        key: 'twitter',
        label: 'X (Twitter)',
        placeholder: 'วางลิงก์โพสต์ X / Twitter เช่น https://x.com/user/status/...',
        hint: 'ดาวน์โหลดวิดีโอ, GIF และรูปภาพจาก <b>X (Twitter)</b> ความละเอียดสูงสุด (หากเป็นโพสต์จำกัดอายุสามารถใส่ cookies-x.txt ได้)',
        badge: 'ไม่ต้องใช้ Cookies (สาธารณะ)',
        badgeTone: 'emerald',
        typeFilter: 'all',
      },
    ],
  },
  x: {
    barClass: 'tesla-subpanel rounded-md p-3 space-y-2 transition-all',
    activePillClass: 'platform-tool-pill tesla-pill-active px-2.5 py-1 text-[11px] cursor-pointer transition',
    tools: [
      {
        key: 'all',
        label: 'วิดีโอ / GIF / รูป X',
        placeholder: 'วางลิงก์โพสต์ X / Twitter เช่น https://x.com/user/status/...',
        hint: 'รองรับคลิปวิดีโอ HD, GIF และรูปภาพจาก <b>X (Twitter)</b> — โพสต์สาธารณะโหลดได้ทันที โพสต์จำกัดอายุใส่ <span class="font-mono">cookies-x.txt</span>',
        badge: 'รองรับวิดีโอ & รูปภาพ',
        badgeTone: 'emerald',
        typeFilter: 'all',
      },
    ],
  },
  files: {
    barClass: 'tesla-subpanel rounded-md p-3 space-y-2 transition-all',
    activePillClass: 'platform-tool-pill tesla-pill-active px-2.5 py-1 text-[11px] cursor-pointer transition',
    tools: [
      {
        key: 'all',
        label: 'ไฟล์ตรง & Cloud (Drive / Dropbox / GitHub)',
        placeholder: 'วางลิงก์ไฟล์ตรง (.pdf .zip .apk .mp4 .mp3 .jpg) หรือลิงก์ Google Drive / Dropbox แล้วกด "โหลดทันที"',
        hint: 'ดาวน์โหลดไฟล์ได้ทุกนามสกุลพร้อมแถบความคืบหน้าความเร็วสูง แปลงลิงก์แชร์ <b>Google Drive / Dropbox / GitHub</b> เป็นไฟล์ตรงอัตโนมัติ',
        badge: 'Universal Direct File Engine',
        badgeTone: 'emerald',
        typeFilter: 'all',
      },
    ],
  },
};

function renderPlatformToolkitBar(platform, activeToolKey = 'all') {
  const key = PLATFORM_TOOLKITS[platform] ? platform : 'other';
  const cfg = PLATFORM_TOOLKITS[key];
  const bar = document.getElementById('platform-toolkit-bar');
  const pillsWrap = document.getElementById('platform-tool-pills');
  if (!bar || !pillsWrap) return;

  bar.className = cfg.barClass;
  pillsWrap.innerHTML = cfg.tools
    .map(tool => {
      const isAct = tool.key === activeToolKey;
      const cls = isAct
        ? cfg.activePillClass
        : 'platform-tool-pill tesla-pill-idle px-2.5 py-1 text-[11px] cursor-pointer transition';
      return `<button type="button" data-platform-tool="${tool.key}" onclick="selectPlatformTool('${key}', '${tool.key}')" class="${cls}">${escapeHtml(tool.label)}</button>`;
    })
    .join('');

  applyPlatformToolPreset(key, activeToolKey, false);
}

function applyPlatformToolPreset(platform, toolKey, triggerAction = true) {
  const key = PLATFORM_TOOLKITS[platform] ? platform : 'other';
  const cfg = PLATFORM_TOOLKITS[key];
  const preset = cfg.tools.find(t => t.key === toolKey) || cfg.tools[0];
  if (!preset) return;

  document.querySelectorAll('#platform-tool-pills .platform-tool-pill').forEach(btn => {
    const isAct = btn.getAttribute('data-platform-tool') === preset.key;
    btn.className = isAct
      ? cfg.activePillClass
      : 'platform-tool-pill tesla-pill-idle px-2.5 py-1 text-[11px] cursor-pointer transition';
  });

  const urlInput = document.getElementById('url-input');
  if (urlInput && preset.placeholder) urlInput.placeholder = preset.placeholder;

  const hintEl = document.getElementById('platform-toolkit-hint');
  if (hintEl) hintEl.innerHTML = preset.hint || '';

  const badgeEl = document.getElementById('platform-toolkit-badge');
  if (badgeEl) {
    badgeEl.textContent = preset.badge || '';
    badgeEl.className = preset.badgeTone === 'amber'
      ? 'tesla-badge-warning text-[10px] px-2.5 py-0.5 rounded-full font-medium'
      : 'tesla-badge-success text-[10px] px-2.5 py-0.5 rounded-full font-medium';
  }

  if (!triggerAction) return;

  if (preset.mode) {
    setDownloadMode(preset.mode);
  }

  if (preset.openAdvanced) {
    const advDetails = document.getElementById('advanced-options-details');
    if (advDetails) advDetails.open = true;
  }

  const sameProfilePlatform =
    currentProfileInfo &&
    lastScanUrl &&
    ((key === 'instagram' && /instagram\.com/i.test(lastScanUrl)) ||
      (key === 'tiktok' && /tiktok\.com/i.test(lastScanUrl)));

  if (sameProfilePlatform && preset.section) {
    switchProfileSection(preset.section);
  } else if (preset.typeFilter) {
    const typeSelect = document.getElementById('scan-type-filter');
    if (typeSelect && Array.from(typeSelect.options).some(o => o.value === preset.typeFilter)) {
      typeSelect.value = preset.typeFilter;
      if (scannedItems.length > 0) renderScanItems();
    }
  }
}

function selectPlatformTool(platform, toolKey) {
  if (selectedSourcePlatform !== platform) {
    selectSourcePlatform(platform, false);
  }
  applyPlatformToolPreset(platform, toolKey, true);
}

function selectInstagramTool(toolKey) {
  selectPlatformTool('instagram', toolKey);
}

function detectSourcePlatformFromUrl(rawUrl) {
  return detectClientPlatform(rawUrl) || 'other';
}

function setSkin(skin) {
  const valid = ['orbit', 'cobalt', 'studio', 'neon'].includes(skin) ? skin : 'orbit';
  currentSkin = valid;
  document.documentElement.setAttribute('data-skin', valid);
  try { localStorage.setItem('pmd_skin', valid); } catch (_) {}
  document.querySelectorAll('[data-skin-opt]').forEach(el => {
    el.classList.toggle('active', el.getAttribute('data-skin-opt') === valid);
  });
}

function setWorkspaceLayout(layout) {
  const valid = ['express', 'standard', 'split'].includes(layout) ? layout : 'standard';
  currentWorkspaceLayout = valid;
  document.documentElement.setAttribute('data-layout', valid);
  try { localStorage.setItem('pmd_layout', valid); } catch (_) {}
  document.querySelectorAll('[data-layout-opt]').forEach(el => {
    el.classList.toggle('active', el.getAttribute('data-layout-opt') === valid);
  });
  document.querySelectorAll('.layout-switch-btn').forEach(btn => {
    const isAct = btn.getAttribute('data-layout-btn') === valid;
    btn.className = isAct
      ? 'layout-switch-btn tesla-tab-active px-2.5 py-1.5 text-xs flex items-center gap-1 cursor-pointer'
      : 'layout-switch-btn tesla-tab-idle px-2.5 py-1.5 text-xs flex items-center gap-1 cursor-pointer';
  });
}

function setLibraryView(view) {
  const valid = view === 'grid' ? 'grid' : 'list';
  currentLibraryView = valid;
  try { localStorage.setItem('pmd_lib_view', valid); } catch (_) {}
  const listBtn = document.getElementById('lib-view-list-btn');
  const gridBtn = document.getElementById('lib-view-grid-btn');
  if (listBtn) listBtn.className = valid === 'list' ? 'tesla-tab-active p-1.5 cursor-pointer' : 'tesla-tab-idle p-1.5 cursor-pointer';
  if (gridBtn) gridBtn.className = valid === 'grid' ? 'tesla-tab-active p-1.5 cursor-pointer' : 'tesla-tab-idle p-1.5 cursor-pointer';
  renderFiles();
}

function setVideoQuality(q) {
  const valid = ['best', '1080p', '720p', '480p'].includes(q) ? q : 'best';
  selectedVideoQuality = valid;
  try { localStorage.setItem('pmd_quality', valid); } catch (_) {}
  const sel = document.getElementById('video-quality-select');
  if (sel && sel.value !== valid) sel.value = valid;
}

function toggleAutoSaveToDevice(checked) {
  autoSaveToDevice = Boolean(checked);
  try { localStorage.setItem('pmd_autosave', autoSaveToDevice ? '1' : '0'); } catch (_) {}
  showToast(autoSaveToDevice
    ? 'เปิดเซฟลงเครื่องอัตโนมัติแล้ว — โหลดเสร็จระบบจะบันทึกลงเครื่องทันที'
    : 'ปิดเซฟลงเครื่องอัตโนมัติ (เก็บไว้บน Pi 4 รอกดโหลดเอง)');
}

function isMobileBrowser() {
  return /Android|iPhone|iPad|iPod|Mobile/i.test(navigator.userAgent || '');
}

function triggerBrowserFileDownload(relativePath, filename = '') {
  if (!relativePath) return;
  const a = document.createElement('a');
  a.href = `/api/files/download?path=${encodeURIComponent(relativePath)}`;
  a.setAttribute('download', filename || relativePath.split('/').pop() || '');
  a.rel = 'noopener';
  document.body.appendChild(a);
  a.click();
  setTimeout(() => a.remove(), 350);
}

function dismissReadySaveBar() {
  readyToSaveFiles = [];
  const bar = document.getElementById('ready-save-floating-bar');
  if (bar) bar.remove();
}

function showReadySaveBar(filesToSave) {
  if (!Array.isArray(filesToSave) || filesToSave.length === 0) return;
  // Deduplicate by relative_path
  const seen = new Set(readyToSaveFiles.map(f => f.relative_path));
  for (const f of filesToSave) {
    if (f?.relative_path && !seen.has(f.relative_path)) {
      seen.add(f.relative_path);
      readyToSaveFiles.push(f);
    }
  }
  if (readyToSaveFiles.length === 0) return;

  let bar = document.getElementById('ready-save-floating-bar');
  if (!bar) {
    bar = document.createElement('div');
    bar.id = 'ready-save-floating-bar';
    bar.className = 'fixed bottom-4 left-1/2 -translate-x-1/2 z-50 w-[calc(100%-1.5rem)] max-w-lg tesla-modal-panel rounded-xl px-4 py-3 shadow-2xl border border-[var(--tesla-accent)] flex items-center justify-between gap-3';
    document.body.appendChild(bar);
  }

  const count = readyToSaveFiles.length;
  const label = count === 1
    ? `โหลดเสร็จแล้ว: ${escapeHtml(readyToSaveFiles[0].name)}`
    : `โหลดเสร็จแล้ว ${count} ไฟล์ — พร้อมเซฟลงเครื่อง`;

  const actionHtml = count === 1
    ? `<a href="/api/files/download?path=${encodeURIComponent(readyToSaveFiles[0].relative_path)}" download="${escapeHtml(readyToSaveFiles[0].name)}" onclick="setTimeout(dismissReadySaveBar, 400)" class="tesla-btn-primary px-3.5 py-2 text-xs font-semibold inline-flex items-center gap-1.5 whitespace-nowrap shrink-0 cursor-pointer"><i data-lucide="download" class="w-4 h-4"></i> เซฟลงเครื่อง</a>`
    : `<button type="button" onclick="saveReadyFilesAsZip()" class="tesla-btn-primary px-3.5 py-2 text-xs font-semibold inline-flex items-center gap-1.5 whitespace-nowrap shrink-0 cursor-pointer"><i data-lucide="archive" class="w-4 h-4"></i> เซฟทั้งหมด (.ZIP)</button>`;

  bar.innerHTML = `
    <div class="min-w-0 flex-1">
      <div class="text-xs sm:text-sm font-semibold tesla-text truncate">${label}</div>
      <div class="text-[11px] tesla-text-muted">แตะปุ่มเพื่อบันทึกลงโทรศัพท์/เครื่องของคุณทันที</div>
    </div>
    <div class="flex items-center gap-1.5 shrink-0">
      ${actionHtml}
      <button type="button" onclick="dismissReadySaveBar()" aria-label="ปิด" class="tesla-btn-secondary p-2 cursor-pointer"><i data-lucide="x" class="w-3.5 h-3.5"></i></button>
    </div>
  `;
  if (window.lucide) lucide.createIcons();
}

async function saveReadyFilesAsZip() {
  const paths = readyToSaveFiles.map(f => f.relative_path).filter(Boolean);
  if (paths.length === 0) return;
  if (paths.length === 1) {
    triggerBrowserFileDownload(paths[0], readyToSaveFiles[0].name);
    dismissReadySaveBar();
    return;
  }
  try {
    showToast(`กำลังรวมไฟล์ .ZIP (${paths.length} ไฟล์)...`);
    const res = await fetch('/api/files/zip', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ relative_paths: paths })
    });
    if (!res.ok) throw new Error('ไม่สามารถสร้างไฟล์ ZIP ได้');
    const blob = await res.blob();
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `OrbitPi_Media_${paths.length}_files.zip`;
    document.body.appendChild(a);
    a.click();
    setTimeout(() => { a.remove(); URL.revokeObjectURL(url); }, 2500);
    dismissReadySaveBar();
  } catch (err) {
    showToast(err.message || 'ไม่สามารถสร้างไฟล์ ZIP ได้', 'error');
  }
}

function openAppearanceModal() {
  setSkin(currentSkin);
  setWorkspaceLayout(currentWorkspaceLayout);
  document.getElementById('appearance-modal')?.classList.remove('hidden');
  if (window.lucide) lucide.createIcons();
}

function closeAppearanceModal() {
  document.getElementById('appearance-modal')?.classList.add('hidden');
}

function updateZipSelectedUI() {
  const btn = document.getElementById('zip-selected-btn');
  const lbl = document.getElementById('zip-selected-label');
  const count = selectedLibraryFiles.size;
  if (lbl) lbl.textContent = `โหลด .ZIP (${count})`;
  if (btn) {
    btn.classList.toggle('hidden', count === 0);
    btn.classList.toggle('flex', count > 0);
  }
}

function toggleSelectLibraryFile(relPath, checked) {
  if (checked) selectedLibraryFiles.add(relPath);
  else selectedLibraryFiles.delete(relPath);
  updateZipSelectedUI();
}

async function downloadSelectedFilesAsZip() {
  const paths = Array.from(selectedLibraryFiles);
  if (!paths.length) return;
  const btn = document.getElementById('zip-selected-btn');
  if (btn) btn.disabled = true;
  try {
    showToast(`กำลังรวมไฟล์ ${paths.length} รายการเป็น .ZIP...`);
    const res = await fetch('/api/files/zip', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ relative_paths: paths }),
    });
    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      throw new Error(err.detail || 'ไม่สามารถสร้างไฟล์ .ZIP ได้');
    }
    const blob = await res.blob();
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `OrbitPi_Media_${paths.length}_files.zip`;
    document.body.appendChild(a);
    a.click();
    setTimeout(() => { URL.revokeObjectURL(url); a.remove(); }, 1000);
    selectedLibraryFiles.clear();
    updateZipSelectedUI();
    renderFiles();
    showToast(`ดาวน์โหลดไฟล์ .ZIP (${paths.length} ไฟล์) เรียบร้อยแล้ว`);
  } catch (err) {
    alert(`ข้อผิดพลาด: ${formatFetchErrorMessage(err)}`);
  } finally {
    if (btn) btn.disabled = false;
  }
}

function syncThemeToggleUI() {
  const isDark = document.documentElement.classList.contains('dark');
  const btn = document.getElementById('theme-toggle-btn');
  const iconEl = document.getElementById('theme-toggle-icon');
  const labelEl = document.getElementById('theme-toggle-label');
  if (btn) {
    btn.setAttribute('aria-pressed', String(isDark));
  }
  if (iconEl) {
    iconEl.setAttribute('data-lucide', isDark ? 'sun' : 'moon');
  }
  if (labelEl) {
    labelEl.textContent = isDark ? 'โหมดปกติ' : 'โหมดมืด';
  }
  if (window.lucide) {
    lucide.createIcons();
  }
}

function toggleTheme() {
  const htmlEl = document.documentElement;
  const nextDark = !htmlEl.classList.contains('dark');
  htmlEl.classList.toggle('dark', nextDark);
  try {
    localStorage.setItem('pmd_theme', nextDark ? 'dark' : 'light');
  } catch (_) {}
  syncThemeToggleUI();
}

document.addEventListener('DOMContentLoaded', () => {
  syncThemeToggleUI();
  setSkin(currentSkin);
  setWorkspaceLayout(currentWorkspaceLayout);
  setVideoQuality(selectedVideoQuality);
  const autoSaveEl = document.getElementById('auto-save-device-toggle');
  if (autoSaveEl) autoSaveEl.checked = autoSaveToDevice;
  const listBtn = document.getElementById('lib-view-list-btn');
  const gridBtn = document.getElementById('lib-view-grid-btn');
  if (listBtn) listBtn.className = currentLibraryView === 'list' ? 'tesla-tab-active p-1.5 cursor-pointer' : 'tesla-tab-idle p-1.5 cursor-pointer';
  if (gridBtn) gridBtn.className = currentLibraryView === 'grid' ? 'tesla-tab-active p-1.5 cursor-pointer' : 'tesla-tab-idle p-1.5 cursor-pointer';
  if (window.lucide) {
    lucide.createIcons();
  }

  setupModeSelectors();
  setupConverterDropZone();
  setupCropEditor();
  syncScanControlsForPlatform(selectedSourcePlatform);
  renderPlatformToolkitBar(selectedSourcePlatform);
  fetchSystemStatus();
  fetchTasks();
  fetchFiles();

  // Adaptive polling: fast (1.5s) while tasks are active, gentle when idle, paused when tab hidden
  let _lastFilesPoll = Date.now();
  let _lastStatusPoll = Date.now();
  let _tasksTimer = null;

  function scheduleAdaptivePoll(immediateMs = null) {
    if (_tasksTimer) clearTimeout(_tasksTimer);
    if (document.hidden) return;
    const delay = immediateMs !== null
      ? immediateMs
      : (previousActiveCount > 0 ? 1500 : 12000);
    _tasksTimer = setTimeout(async () => {
      if (document.hidden) return;
      await fetchTasks();
      const now = Date.now();
      if (now - _lastFilesPoll >= (previousActiveCount > 0 ? 4000 : 30000)) {
        _lastFilesPoll = now;
        fetchFiles();
      }
      if (now - _lastStatusPoll >= 60000) {
        _lastStatusPoll = now;
        fetchSystemStatus();
      }
      scheduleAdaptivePoll();
    }, delay);
  }
  window._kickFastPolling = () => scheduleAdaptivePoll(600);
  scheduleAdaptivePoll();

  document.addEventListener('visibilitychange', () => {
    if (!document.hidden) {
      fetchTasks();
      fetchFiles();
      scheduleAdaptivePoll(1500);
    } else if (_tasksTimer) {
      clearTimeout(_tasksTimer);
      _tasksTimer = null;
    }
  });

  window.addEventListener('focus', () => {
    fetchFiles();
    fetchSystemStatus();
    scheduleAdaptivePoll(1500);
  });

  // Global Escape handler closes any open modal cleanly
  document.addEventListener('keydown', (e) => {
    if (e.key !== 'Escape') return;
    const modals = [
      ['media-preview-modal', closePreviewModal],
      ['appearance-modal', closeAppearanceModal],
      ['cookies-modal', closeCookiesModal],
      ['delete-modal', closeDeleteModal],
      ['quick-convert-modal', closeQuickConvertModal],
    ];
    for (const [id, fn] of modals) {
      const el = document.getElementById(id);
      if (el && !el.classList.contains('hidden')) {
        fn();
        break;
      }
    }
  });
});

// Setup Mode Radio Card Clicks & Preview Sync
function setDownloadMode(mode) {
  if (!['video', 'audio', 'photo'].includes(mode)) return;
  selectedMode = mode;
  document.querySelectorAll('.quick-mode-btn').forEach(btn => {
    const isMatch = btn.getAttribute('data-quick-mode') === mode;
    btn.className = isMatch
      ? 'quick-mode-btn tesla-tab-active px-2.5 py-1.5 text-xs flex items-center gap-1 cursor-pointer'
      : 'quick-mode-btn tesla-tab-idle px-2.5 py-1.5 text-xs flex items-center gap-1 cursor-pointer';
  });
  const cards = document.querySelectorAll('.mode-card');
  cards.forEach(card => {
    const radio = card.querySelector('input[type="radio"]');
    const isMatch = radio && radio.value === mode;
    card.classList.toggle('selected', isMatch);
    if (radio) radio.checked = isMatch;
  });
  const previewModeSelect = document.getElementById('preview-mode-select');
  if (previewModeSelect && previewModeSelect.value !== mode) {
    previewModeSelect.value = mode;
  }
  const qualitySel = document.getElementById('video-quality-select');
  if (qualitySel) {
    qualitySel.classList.toggle('hidden', mode !== 'video');
  }
}

function setupModeSelectors() {
  const cards = document.querySelectorAll('.mode-card');
  cards.forEach(card => {
    card.addEventListener('click', () => {
      const radio = card.querySelector('input[type="radio"]');
      if (radio) {
        setDownloadMode(radio.value);
      }
    });
  });

  // Set initial selected
  const defaultRadio = document.querySelector('.mode-card input[checked]');
  setDownloadMode(defaultRadio ? defaultRadio.value : 'video');
}

// Human-friendly error formatting (especially when local server stops)
function formatFetchErrorMessage(err, fallback = 'เกิดข้อผิดพลาดในการเชื่อมต่อ') {
  const raw = (err && typeof err === 'object' && 'message' in err)
    ? String(err.message || '')
    : String(err || '');
  const trimmed = raw.trim();
  if (
    trimmed === 'Failed to fetch' ||
    trimmed.includes('NetworkError') ||
    trimmed.includes('Load failed') ||
    trimmed.includes('ERR_CONNECTION_REFUSED')
  ) {
    return 'ไม่สามารถเชื่อมต่อเซิร์ฟเวอร์ (http://127.0.0.1:8000) ได้ — กรุณาเปิดโปรแกรม run.bat ทิ้งไว้ แล้วลองใหม่อีกครั้งครับ';
  }
  return trimmed || fallback;
}

// Fetch System Status (FFmpeg, Cookies, Stats)
async function fetchSystemStatus() {
  try {
    const res = await fetch('/api/system-status');
    const data = await res.json();

    if (data.downloads_dir) {
      serverDownloadsDir = data.downloads_dir;
    }
    isHeadlessServer = Boolean(data.is_headless_server);
    if (isHeadlessServer) {
      ['header-open-folder-btn', 'lib-open-folder-btn', 'cookies-modal-open-folder-btn'].forEach(id => {
        const el = document.getElementById(id);
        if (el) el.classList.add('hidden');
      });
    }

    const diskEl = document.getElementById('disk-free-text');
    if (diskEl && data.disk?.free_formatted) {
      diskEl.textContent = `ว่าง ${data.disk.free_formatted}`;
    }

    // Update FFmpeg + Engine Badge
    const ffmpegDot = document.getElementById('ffmpeg-dot');
    const ffmpegText = document.getElementById('ffmpeg-text');
    if (ffmpegDot && ffmpegText) {
      const nodeOk = Boolean(data.nodejs?.installed);
      const ytdlpVer = data.engines?.yt_dlp || '';
      if (data.ffmpeg.installed) {
        ffmpegDot.className = 'w-2 h-2 rounded-full bg-emerald-400';
        ffmpegText.textContent = nodeOk ? 'Pro Engine ✓' : 'FFmpeg ✓';
        ffmpegText.title = `FFmpeg: ${data.ffmpeg.path} | Node: ${nodeOk ? 'OK' : 'Off'} | yt-dlp: ${ytdlpVer}`;
      } else {
        ffmpegDot.className = 'w-2 h-2 rounded-full bg-red-400';
        ffmpegText.textContent = 'FFmpeg ✕';
      }
    }

    // Update Cookies Badge & Per-Platform Status
    const cookiesText = document.getElementById('cookies-text');
    const modalCookiesStatus = document.getElementById('modal-cookies-status');
    const setPlatformCookieBadge = (elId, active) => {
      const el = document.getElementById(elId);
      if (!el) return;
      if (active) {
        el.className = 'tesla-badge-success text-[10px] px-1.5 py-0.5 rounded font-semibold whitespace-nowrap shrink-0';
        el.textContent = 'พร้อมใช้ ✓';
      } else {
        el.className = 'tesla-badge-neutral text-[10px] px-1.5 py-0.5 rounded whitespace-nowrap shrink-0';
        el.textContent = 'ไม่มี';
      }
    };
    setPlatformCookieBadge('cookie-badge-global', Boolean(data.cookies.global_cookies));
    setPlatformCookieBadge('cookie-badge-instagram', Boolean(data.cookies.instagram_cookies || data.cookies.global_cookies));
    setPlatformCookieBadge('cookie-badge-tiktok', Boolean(data.cookies.tiktok_cookies || data.cookies.global_cookies));
    setPlatformCookieBadge('cookie-badge-facebook', Boolean(data.cookies.facebook_cookies || data.cookies.global_cookies));
    setPlatformCookieBadge('cookie-badge-x', Boolean(data.cookies.x_cookies || data.cookies.global_cookies));

    if (data.cookies.cookies_detected) {
      cookiesText.innerHTML = '<span class="text-emerald-600 dark:text-emerald-400 font-semibold">Cookies ✓</span>';
      if (modalCookiesStatus) modalCookiesStatus.innerHTML = 'สถานะ: <span class="text-emerald-600 dark:text-emerald-400 font-semibold">พร้อมใช้งาน (ตรวจพบคุกกี้แล้ว)</span>';
    } else {
      cookiesText.textContent = 'Cookies';
      if (modalCookiesStatus) modalCookiesStatus.innerHTML = 'สถานะ: <span class="text-amber-600 dark:text-amber-400">ยังไม่มีไฟล์คุกกี้ (อัปโหลดหรือวางคุกกี้ด้านบนได้ทันที)</span>';
    }

    // Update Platform Counts
    if (data.counts) {
      updatePlatformCounts(data.counts, data.total_files || 0);
    }
  } catch (err) {
    console.error('Error fetching system status:', err);
  }
}

function updatePlatformCounts(counts, totalFiles) {
  document.getElementById('count-all').textContent = totalFiles || 0;
  const map = {
    youtube: counts.youtube || 0,
    tiktok: counts.tiktok || 0,
    facebook: counts.facebook || 0,
    instagram: counts.instagram || 0,
    x: counts.x || 0,
    files: counts.files || 0,
    converted: counts.converted || 0,
    other: counts.other || 0,
  };
  for (const [key, val] of Object.entries(map)) {
    const el = document.getElementById(`count-${key}`);
    if (el) el.textContent = val;
    const btn = document.querySelector(`#platform-tabs [data-lib-platform="${key}"]`);
    if (btn) {
      btn.classList.toggle('hidden', val === 0 && currentFilter !== key);
    }
  }
  document.getElementById('total-files-count').textContent = `${totalFiles || 0} ไฟล์`;
}

function looksLikeCollectionUrl(rawText) {
  const lines = rawText.split(/[\r\n,]+/).map(s => s.trim()).filter(Boolean);
  if (lines.length !== 1) return false;
  const u = lines[0];
  try {
    const parsed = new URL(u);
    const host = parsed.hostname.toLowerCase();
    const path = parsed.pathname.toLowerCase().replace(/\/+$/, '');
    if (host.includes('youtube.com')) {
      if (parsed.searchParams.has('list') && !parsed.searchParams.has('v')) return true;
      if (/^\/(@[^/]+(\/(videos|shorts|streams|playlists))?|channel\/[^/]+|c\/[^/]+|user\/[^/]+|playlist)$/.test(path)) {
        return true;
      }
    }
    if (host.includes('tiktok.com')) {
      if (/^\/@[^/]+(\/(posts|videos|photos|stories|story|avatar|playlist\/.*))?$/.test(path)) return true;
    }
    if (host.includes('instagram.com')) {
      if (/^\/[^/]+(\/(reels|tagged|stories))?$/.test(path) && !['/p', '/reel', '/reels', '/tv', '/stories'].includes(path)) {
        return true;
      }
      if (/^\/stories\/[^/]+$/.test(path)) return true;
    }
    if (host.includes('facebook.com')) {
      if (/(\/videos|\/reels|\/photos)$/.test(path)) return true;
    }
  } catch (_) {}
  return false;
}

function getCustomRefererValue() {
  const el = document.getElementById('custom-referer-input');
  const val = el ? el.value.trim() : '';
  return /^https?:\/\//i.test(val) ? val : null;
}

// Submit Download Request
async function submitDownload() {
  const input = document.getElementById('url-input');
  const customNameInput = document.getElementById('custom-name-input');
  const urls = input.value.trim();
  const customTitle = customNameInput ? customNameInput.value.trim() : '';
  const referer = getCustomRefererValue();
  const btn = document.getElementById('start-btn');

  if (!urls) {
    alert('กรุณากรอกหรือวาง URL ที่ต้องการดาวน์โหลด');
    input.focus();
    return;
  }

  // Guard: if user pastes a profile/channel/playlist link and clicks quick download, search & preview first
  if (looksLikeCollectionUrl(urls)) {
    showToast('ตรวจพบลิงก์โปรไฟล์/เพลย์ลิสต์ กำลังค้นหารายการให้พรีวิวก่อนดาวน์โหลด...');
    await scanProfileUrl();
    return;
  }

  const expressBtn = document.getElementById('express-download-btn');
  const activeBtn = expressBtn || btn;
  if (activeBtn) {
    activeBtn.disabled = true;
    activeBtn.innerHTML = `<span class="inline-block animate-spin mr-1">⟳</span> กำลังเริ่ม...`;
  }

  try {
    const res = await fetch('/api/download', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        urls: urls,
        mode: selectedMode,
        quality: selectedVideoQuality,
        custom_title: customTitle || null,
        referer: referer,
      })
    });

    const result = await res.json();
    if (!res.ok) {
      throw new Error(result.detail || 'ไม่สามารถเริ่มการดาวน์โหลดได้');
    }

    input.value = '';
    if (customNameInput) customNameInput.value = '';
    await fetchTasks();
    if (typeof window._kickFastPolling === 'function') window._kickFastPolling();
    showToast(result.message || 'เพิ่มคิวดาวน์โหลดเรียบร้อยแล้ว');
  } catch (err) {
    alert(`ข้อผิดพลาด: ${formatFetchErrorMessage(err)}`);
  } finally {
    if (expressBtn) {
      expressBtn.disabled = false;
      expressBtn.innerHTML = `<i data-lucide="zap" class="w-4 h-4"></i><span>โหลดทันที</span>`;
    }
    if (btn) {
      btn.disabled = false;
      btn.innerHTML = `<i data-lucide="zap" class="w-3 h-3 text-amber-500"></i><span>โหลดตรง (.m3u8 / ไฟล์)</span>`;
    }
    if (window.lucide) lucide.createIcons();
  }
}

// Fetch Active & Recent Tasks
let previousActiveCount = 0;
async function fetchTasks() {
  try {
    const res = await fetch('/api/tasks');
    const data = await res.json();
    const tasks = data.tasks || [];

    const activeCount = tasks.filter(t => ['queued', 'fetching_info', 'downloading', 'processing'].includes(t.status)).length;
    const activeBadge = document.getElementById('active-tasks-badge');
    const activeCountEl = document.getElementById('active-tasks-count');
    if (activeCountEl) {
      activeCountEl.textContent = `กำลังโหลด ${activeCount} รายการ`;
    }
    if (activeBadge) {
      if (activeCount > 0) {
        activeBadge.classList.remove('hidden');
        activeBadge.classList.add('flex');
      } else {
        activeBadge.classList.add('hidden');
        activeBadge.classList.remove('flex');
      }
    }

    const cancelAllBtn = document.getElementById('cancel-all-btn');
    if (cancelAllBtn) {
      if (activeCount >= 2) {
        cancelAllBtn.classList.remove('hidden');
        cancelAllBtn.classList.add('flex');
      } else {
        cancelAllBtn.classList.add('hidden');
        cancelAllBtn.classList.remove('flex');
      }
    }

    const clearQueueBtn = document.getElementById('clear-queue-btn');
    const hasClearable = tasks.some(t => ['completed', 'error', 'cancelled'].includes(t.status));
    if (clearQueueBtn) {
      if (hasClearable) {
        clearQueueBtn.classList.remove('hidden');
        clearQueueBtn.classList.add('flex');
      } else {
        clearQueueBtn.classList.add('hidden');
        clearQueueBtn.classList.remove('flex');
      }
    }

    // Track newly completed tasks reliably (even fast <1.5s downloads that never showed active)
    const completedNow = tasks.filter(t => t.status === 'completed');
    if (seenCompletedTaskIds === null) {
      seenCompletedTaskIds = new Set(completedNow.map(t => t.id));
    }
    const newlyCompleted = completedNow.filter(t => !seenCompletedTaskIds.has(t.id));
    for (const t of newlyCompleted) {
      seenCompletedTaskIds.add(t.id);
    }

    if (newlyCompleted.length > 0 || (previousActiveCount > 0 && activeCount < previousActiveCount)) {
      await fetchFiles(true);
      fetchSystemStatus();

      if (newlyCompleted.length > 0) {
        const matchedFiles = [];
        const matchedSet = new Set();
        for (const t of newlyCompleted) {
          if (autoSavedTaskIds.has(t.id)) continue;
          autoSavedTaskIds.add(t.id);
          const taskPaths = Array.isArray(t.filepaths) ? t.filepaths : [];
          for (const f of allFiles) {
            const normName = f.name;
            const hit = (t.filename && normName === t.filename) ||
              taskPaths.some(fp => String(fp).replace(/\\/g, '/').endsWith('/' + normName) || String(fp).endsWith(normName));
            if (hit && f.relative_path && !matchedSet.has(f.relative_path)) {
              matchedSet.add(f.relative_path);
              matchedFiles.push(f);
            }
          }
        }

        if (matchedFiles.length > 0) {
          // Always show 1-tap Save bar on mobile (iOS/Android block background a.click()) and for multi-file downloads
          if (isMobileBrowser() || matchedFiles.length > 1 || !autoSaveToDevice) {
            showReadySaveBar(matchedFiles);
          } else if (autoSaveToDevice && matchedFiles.length === 1) {
            triggerBrowserFileDownload(matchedFiles[0].relative_path, matchedFiles[0].name);
            showToast(`กำลังบันทึกลงเครื่องอัตโนมัติ: ${matchedFiles[0].name}`);
          }
        }
      }
    }
    previousActiveCount = activeCount;

    renderTasks(tasks);
  } catch (err) {
    console.error('Error fetching tasks:', err);
  }
}

function renderTasks(tasks) {
  const container = document.getElementById('queue-list');
  const queueContainer = document.getElementById('queue-container');
  if (!container) return;

  if (!tasks || tasks.length === 0) {
    container.innerHTML = '';
    if (queueContainer) queueContainer.classList.add('hidden');
    return;
  }

  if (queueContainer) queueContainer.classList.remove('hidden');

  container.innerHTML = tasks.map(t => {
    const platformInfo = getPlatformBadge(t.platform);
    const statusInfo = getStatusBadge(t.status);
    const isCompleted = t.status === 'completed';
    const isError = t.status === 'error';
    const isCancelled = t.status === 'cancelled';
    const isActive = ['queued', 'fetching_info', 'downloading', 'processing'].includes(t.status);

    const progressValue = Math.min(100, Math.max(0, t.progress || 0));

    return `
      <div class="p-3.5 rounded-md border ${isError ? 'border-red-500/40 bg-red-500/5' : isCancelled ? 'border-amber-500/40 bg-amber-500/5' : isCompleted ? 'border-emerald-500/35 bg-emerald-500/5' : 'tesla-surface'} transition-all">
        <div class="flex flex-col sm:flex-row sm:items-center justify-between gap-2 mb-2">
          <div class="flex items-center gap-2 min-w-0">
            ${platformInfo}
            <span class="tesla-badge-neutral text-xs px-2 py-0.5 rounded font-mono uppercase">${t.mode}</span>
            <div class="font-medium text-xs sm:text-sm tesla-text truncate" title="${t.title || t.url}">
              ${escapeHtml(t.title || t.url)}
            </div>
          </div>
          <div class="flex items-center gap-2 shrink-0">
            ${statusInfo}
            ${isActive ? `
              <button onclick="cancelSingleTask('${t.id}', this)" class="tesla-btn-danger px-2 py-0.5 text-[11px] flex items-center gap-1 cursor-pointer" title="ยกเลิกการดาวน์โหลด">
                <i data-lucide="square" class="w-2.5 h-2.5 fill-current"></i>
                <span>ยกเลิก</span>
              </button>
            ` : ''}
            ${(isCompleted || isError || isCancelled) ? `
              <button onclick="clearSingleTask('${t.id}')" class="tesla-btn-secondary p-1 cursor-pointer" title="ซ่อนรายการนี้">
                <i data-lucide="x" class="w-3.5 h-3.5"></i>
              </button>
            ` : ''}
          </div>
        </div>

        <!-- Progress Bar -->
        <div class="w-full tesla-subpanel rounded-full h-2 overflow-hidden mb-2">
          <div 
            class="h-full rounded-full transition-all duration-300 ${
              isError ? 'bg-red-500' :
              isCancelled ? 'bg-amber-500' :
              isCompleted ? 'bg-emerald-500' :
              'bg-[var(--tesla-accent)] progress-active'
            }" 
            style="width: ${progressValue}%"
          ></div>
        </div>

        <!-- Status Meta Footer -->
        <div class="flex items-center justify-between text-xs tesla-text-muted">
          <div class="flex items-center gap-3">
            <span class="font-mono ${isCompleted ? 'text-emerald-600 dark:text-emerald-400' : isCancelled ? 'text-amber-600 dark:text-amber-400' : isError ? 'text-red-600 dark:text-red-400' : 'text-[var(--tesla-accent)]'} font-bold">${progressValue.toFixed(1)}%</span>
            ${t.speed ? `<span><span>ความเร็ว:</span> ${t.speed}</span>` : ''}
            ${t.eta ? `<span>${t.eta}</span>` : ''}
          </div>
          <div class="text-right">
            ${t.filename ? `<span class="tesla-text-secondary font-mono truncate max-w-xs inline-block">${escapeHtml(t.filename)}</span>` : ''}
            ${t.filesize_formatted ? `<span class="ml-1 tesla-text-muted">(${t.filesize_formatted})</span>` : ''}
            ${isError && t.error_message ? `<span class="text-red-600 dark:text-red-400 text-xs block">${escapeHtml(t.error_message)}</span>` : ''}
          </div>
        </div>
      </div>
    `;
  }).join('');

  if (window.lucide) lucide.createIcons();
}

function getPlatformBadge(platform) {
  switch (platform) {
    case 'youtube':
      return `<span class="px-2 py-0.5 rounded bg-red-500/15 text-red-600 dark:text-red-400 border border-red-500/30 text-xs font-semibold shrink-0">YouTube</span>`;
    case 'tiktok':
      return `<span class="px-2 py-0.5 rounded bg-cyan-500/15 text-cyan-700 dark:text-cyan-400 border border-cyan-500/30 text-xs font-semibold shrink-0">TikTok</span>`;
    case 'facebook':
      return `<span class="px-2 py-0.5 rounded bg-blue-500/15 text-blue-700 dark:text-blue-400 border border-blue-500/30 text-xs font-semibold shrink-0">Facebook</span>`;
    case 'instagram':
      return `<span class="px-2 py-0.5 rounded bg-pink-500/15 text-pink-700 dark:text-pink-400 border border-pink-500/30 text-xs font-semibold shrink-0">Instagram</span>`;
    case 'x':
      return `<span class="px-2 py-0.5 rounded bg-slate-500/20 tesla-text border border-slate-500/30 text-xs font-semibold shrink-0">X</span>`;
    case 'files':
      return `<span class="px-2 py-0.5 rounded bg-emerald-500/15 text-emerald-700 dark:text-emerald-400 border border-emerald-500/30 text-xs font-semibold shrink-0">ไฟล์ตรง</span>`;
    case 'converted':
      return `<span class="tesla-badge-accent px-2 py-0.5 rounded text-xs font-semibold shrink-0">แปลงไฟล์</span>`;
    default:
      return `<span class="tesla-badge-neutral px-2 py-0.5 rounded text-xs shrink-0">${platform || 'Media'}</span>`;
  }
}

function getStatusBadge(status) {
  switch (status) {
    case 'queued':
      return `<span class="tesla-badge-neutral px-2 py-0.5 rounded-full text-xs">รอคิว</span>`;
    case 'fetching_info':
      return `<span class="tesla-badge-warning px-2 py-0.5 rounded-full text-xs animate-pulse">กำลังตรวจสอบ</span>`;
    case 'downloading':
      return `<span class="tesla-badge-accent px-2 py-0.5 rounded-full text-xs font-medium animate-pulse">กำลังดาวน์โหลด</span>`;
    case 'processing':
      return `<span class="tesla-badge-accent px-2 py-0.5 rounded-full text-xs animate-pulse">กำลังประมวลผล</span>`;
    case 'completed':
      return `<span class="tesla-badge-success px-2 py-0.5 rounded-full text-xs font-medium">สำเร็จ ✓</span>`;
    case 'cancelled':
      return `<span class="tesla-badge-warning px-2 py-0.5 rounded-full text-xs font-medium">ยกเลิกแล้ว</span>`;
    case 'error':
      return `<span class="tesla-badge-danger px-2 py-0.5 rounded-full text-xs">ผิดพลาด ✕</span>`;
    default:
      return `<span class="tesla-badge-neutral px-2 py-0.5 rounded-full text-xs">${status}</span>`;
  }
}

// Clear Tasks Queue
async function clearTasksQueue() {
  try {
    await fetch('/api/tasks/clear', { method: 'POST' });
    fetchTasks();
  } catch (err) {
    console.error('Error clearing tasks:', err);
  }
}

async function cancelSingleTask(taskId, btnEl) {
  if (btnEl) {
    btnEl.disabled = true;
    const labelEl = btnEl.querySelector('span');
    if (labelEl) labelEl.textContent = 'กำลังยกเลิก...';
  }
  try {
    const res = await fetch(`/api/tasks/${taskId}/cancel`, { method: 'POST' });
    const data = await res.json();
    if (data.success) {
      showToast('ยกเลิกการดาวน์โหลดแล้ว', 'info');
    }
    await fetchTasks();
  } catch (err) {
    console.error('Error cancelling task:', err);
    showToast('ไม่สามารถยกเลิกรายการได้', 'error');
    if (btnEl) btnEl.disabled = false;
  }
}

async function cancelAllTasks() {
  const btn = document.getElementById('cancel-all-btn');
  if (btn) btn.disabled = true;
  try {
    const res = await fetch('/api/tasks/cancel-all', { method: 'POST' });
    const data = await res.json();
    if (data.cancelled_count > 0) {
      showToast(`ยกเลิกงานที่กำลังโหลด ${data.cancelled_count} รายการแล้ว`, 'info');
    }
    await fetchTasks();
  } catch (err) {
    console.error('Error cancelling all tasks:', err);
    showToast('เกิดข้อผิดพลาดในการยกเลิกคิว', 'error');
  } finally {
    if (btn) btn.disabled = false;
  }
}

async function clearSingleTask(taskId) {
  try {
    await fetch(`/api/tasks/${taskId}`, { method: 'DELETE' });
    fetchTasks();
  } catch (err) {
    console.error('Error deleting task:', err);
  }
}

// Fetch Files Library (real-time synced with folder)
async function fetchFiles(forceRender = false) {
  try {
    const res = await fetch('/api/files');
    const data = await res.json();
    const files = data.files || [];

    if (data.counts) {
      updatePlatformCounts(data.counts, data.count || files.length);
    }

    const signature = JSON.stringify(files.map(f => `${f.relative_path}:${f.size_bytes}:${f.timestamp}`));
    if (!forceRender && signature === lastFilesSignature) {
      return;
    }

    lastFilesSignature = signature;
    allFiles = files;
    renderFiles();
  } catch (err) {
    console.error('Error fetching files:', err);
  }
}

function setFilter(filter) {
  currentFilter = filter;
  const buttons = document.querySelectorAll('#platform-tabs .tab-btn');
  buttons.forEach(btn => {
    const isMatch = btn.getAttribute('data-lib-platform') === filter;
    btn.classList.toggle('active', isMatch);
    btn.classList.toggle('tesla-tab-active', isMatch);
    btn.classList.toggle('tesla-pill-idle', !isMatch);
  });

  renderFiles();
}

function renderFiles() {
  const container = document.getElementById('files-list');
  const clearBtn = document.getElementById('clear-files-btn');
  const clearBtnText = document.getElementById('clear-files-btn-text');

  const searchQuery = (document.getElementById('files-search-input')?.value || '').trim().toLowerCase();
  const typeFilter = document.getElementById('files-type-filter')?.value || 'all';
  const sortBy = document.getElementById('files-sort-select')?.value || 'newest';

  const platformFiles = currentFilter === 'all'
    ? allFiles
    : allFiles.filter(f => f.platform === currentFilter);

  const filtered = platformFiles.filter(f => {
    if (typeFilter !== 'all' && f.type !== typeFilter) return false;
    if (searchQuery && !(f.name || '').toLowerCase().includes(searchQuery)) return false;
    return true;
  });

  filtered.sort((a, b) => {
    switch (sortBy) {
      case 'oldest':
        return (a.timestamp || 0) - (b.timestamp || 0);
      case 'size_desc':
        return (b.size_bytes || 0) - (a.size_bytes || 0);
      case 'size_asc':
        return (a.size_bytes || 0) - (b.size_bytes || 0);
      case 'name_asc':
        return (a.name || '').localeCompare(b.name || '', 'th');
      case 'name_desc':
        return (b.name || '').localeCompare(a.name || '', 'th');
      case 'newest':
      default:
        return (b.timestamp || 0) - (a.timestamp || 0);
    }
  });

  renderedFiles = filtered;

  if (clearBtn) {
    clearBtn.disabled = platformFiles.length === 0;
  }
  if (clearBtnText) {
    clearBtnText.textContent = platformFiles.length > 0
      ? `เคลียร์รายการ (${platformFiles.length})`
      : 'เคลียร์รายการ (ลบไฟล์)';
  }

  if (filtered.length === 0) {
    const emptyMsg = platformFiles.length > 0
      ? 'ไม่พบไฟล์ที่ตรงกับคำค้นหาหรือตัวกรองนี้'
      : 'ไม่พบไฟล์ในโฟลเดอร์หมวดหมู่นี้';
    container.innerHTML = `
      <div class="p-8 text-center tesla-text-muted text-sm">
        ${emptyMsg}
      </div>
    `;
    return;
  }

  container.classList.toggle('files-grid-view', currentLibraryView === 'grid');
  container.classList.toggle('tesla-divide', currentLibraryView !== 'grid');

  container.innerHTML = filtered.map((f, idx) => {
    const encodedPath = f.relative_path.split('/').map(encodeURIComponent).join('/');
    const fileUrl = `/downloads/${encodedPath}`;
    const downloadUrl = `/api/files/download?path=${encodeURIComponent(f.relative_path)}`;
    const isChecked = selectedLibraryFiles.has(f.relative_path);
    const safeRel = escapeHtml(f.relative_path).replace(/'/g, '&#39;');
    let typeIcon = 'file';
    let iconColor = 'tesla-text-muted';
    if (f.type === 'video') {
      typeIcon = 'video';
      iconColor = 'text-[var(--tesla-accent)]';
    } else if (f.type === 'audio') {
      typeIcon = 'music';
      iconColor = 'text-pink-500';
    } else if (f.type === 'image') {
      typeIcon = 'image';
      iconColor = 'text-emerald-600 dark:text-emerald-400';
    }

    if (currentLibraryView === 'grid') {
      const thumbHtml = f.type === 'image'
        ? `<img src="${fileUrl}" loading="lazy" alt="${escapeHtml(f.name)}" class="w-full h-36 object-cover bg-black/40" />`
        : f.type === 'video'
        ? `<video src="${fileUrl}#t=0.5" preload="metadata" muted playsinline class="w-full h-36 object-cover bg-black"></video>`
        : `<div class="w-full h-36 tesla-subpanel flex items-center justify-center ${iconColor}"><i data-lucide="${typeIcon}" class="w-10 h-10 opacity-80"></i></div>`;

      return `
        <div class="tesla-card-item overflow-hidden flex flex-col justify-between">
          <div class="relative">
            ${thumbHtml}
            <label class="absolute top-2 left-2 bg-black/65 backdrop-blur px-1.5 py-1 rounded flex items-center cursor-pointer" title="เลือกไฟล์เพื่อรวมเป็น .ZIP">
              <input type="checkbox" ${isChecked ? 'checked' : ''} onchange="toggleSelectLibraryFile('${safeRel}', this.checked)" class="accent-[var(--tesla-accent)] w-3.5 h-3.5 cursor-pointer" />
            </label>
            <span class="absolute top-2 right-2 px-2 py-0.5 rounded bg-black/70 text-white text-[10px] font-mono uppercase">${escapeHtml(f.ext || f.type)}</span>
          </div>
          <div class="p-3 space-y-2 flex-1 flex flex-col justify-between">
            <div>
              <div class="text-xs font-semibold tesla-text line-clamp-2" title="${escapeHtml(f.name)}">${escapeHtml(f.name)}</div>
              <div class="flex items-center gap-1.5 text-[11px] tesla-text-muted mt-1">
                ${getPlatformBadge(f.platform)}
                <span>${f.size_formatted}</span>
              </div>
            </div>
            <div class="flex flex-wrap items-center gap-1 pt-1 border-t tesla-divider">
              <a href="${downloadUrl}" download="${escapeHtml(f.name)}" class="tesla-btn-primary px-2.5 py-1 text-[11px] inline-flex items-center gap-1 flex-1 justify-center" title="บันทึกลงเครื่องทันที">
                <i data-lucide="download" class="w-3 h-3"></i> เซฟลงเครื่อง
              </a>
              <a href="${fileUrl}" target="_blank" class="tesla-btn-secondary p-1.5 text-[11px] inline-flex items-center" title="เปิดดู/เล่น">
                <i data-lucide="play" class="w-3 h-3 text-[var(--tesla-accent)]"></i>
              </a>
              ${['video', 'image'].includes(f.type) ? `<button onclick="openCropFromLibrary(${idx})" class="tesla-btn-secondary p-1.5 cursor-pointer" title="ครอบ"><i data-lucide="crop" class="w-3 h-3 text-amber-500"></i></button>` : ''}
              ${['video', 'audio', 'image'].includes(f.type) ? `<button onclick="requestQuickConvert(${idx})" class="tesla-btn-secondary p-1.5 cursor-pointer" title="แปลงไฟล์"><i data-lucide="repeat" class="w-3 h-3"></i></button>` : ''}
              <button onclick="requestDeleteFile(${idx})" class="tesla-btn-danger p-1.5 cursor-pointer" title="ลบ"><i data-lucide="trash-2" class="w-3 h-3"></i></button>
            </div>
          </div>
        </div>
      `;
    }

    return `
      <div class="p-3.5 sm:p-4 flex flex-col sm:flex-row sm:items-center justify-between gap-2.5 sm:gap-3 tesla-row-hover transition">
        <div class="flex items-center gap-3 min-w-0">
          <input type="checkbox" ${isChecked ? 'checked' : ''} onchange="toggleSelectLibraryFile('${safeRel}', this.checked)" class="accent-[var(--tesla-accent)] w-4 h-4 shrink-0 cursor-pointer" title="ติ๊กเพื่อรวมเป็นไฟล์ .ZIP" />
          <div class="w-9 h-9 sm:w-10 sm:h-10 rounded-md tesla-subpanel flex items-center justify-center shrink-0 ${iconColor}">
            <i data-lucide="${typeIcon}" class="w-4 h-4 sm:w-5 sm:h-5"></i>
          </div>
          <div class="min-w-0 flex-1">
            <div class="text-sm font-medium tesla-text truncate" title="${escapeHtml(f.name)}">
              ${escapeHtml(f.name)}
            </div>
            <div class="flex flex-wrap items-center gap-x-2 gap-y-1 text-xs tesla-text-muted mt-1">
              ${getPlatformBadge(f.platform)}
              <span class="whitespace-nowrap">${f.size_formatted}</span>
              <span>&bull;</span>
              <span class="whitespace-nowrap">${f.created_at}</span>
            </div>
          </div>
        </div>

        <div class="flex flex-wrap items-center gap-1.5 sm:gap-2 shrink-0">
          <a 
            href="${downloadUrl}" 
            download="${escapeHtml(f.name)}" 
            class="tesla-btn-primary px-2.5 sm:px-3 py-1.5 min-h-[34px] text-xs inline-flex items-center gap-1.5 whitespace-nowrap"
            title="บันทึกลงเครื่องทันที (Download Attachment)"
          >
            <i data-lucide="download" class="w-3.5 h-3.5 shrink-0"></i> เซฟลงเครื่อง
          </a>
          <a 
            href="${fileUrl}" 
            target="_blank" 
            class="tesla-btn-secondary px-2.5 py-1.5 min-h-[34px] text-xs inline-flex items-center gap-1 whitespace-nowrap"
            title="เปิดเล่นในเบราว์เซอร์"
          >
            <i data-lucide="play" class="w-3.5 h-3.5 text-[var(--tesla-accent)] shrink-0"></i> เล่น
          </a>
          ${['video', 'image'].includes(f.type) ? `
          <button 
            onclick="openCropFromLibrary(${idx})" 
            class="tesla-btn-secondary px-2.5 py-1.5 min-h-[34px] text-xs inline-flex items-center gap-1 whitespace-nowrap cursor-pointer"
            title="ครอบตัดขอบดำ หรือเลือกกรอบครอบไฟล์นี้"
          >
            <i data-lucide="crop" class="w-3.5 h-3.5 text-amber-500 shrink-0"></i> ครอบ
          </button>` : ''}
          ${['video', 'audio', 'image'].includes(f.type) ? `
          <button 
            onclick="requestQuickConvert(${idx})" 
            class="tesla-btn-secondary px-2.5 py-1.5 min-h-[34px] text-xs inline-flex items-center gap-1 whitespace-nowrap cursor-pointer"
            title="แปลงไฟล์นี้เป็นนามสกุลอื่น"
          >
            <i data-lucide="repeat" class="w-3.5 h-3.5 tesla-text-secondary shrink-0"></i> แปลง
          </button>` : ''}
          ${!isHeadlessServer ? `
          <button 
            onclick="openFolder('${f.platform}')" 
            class="hidden sm:inline-flex tesla-btn-secondary px-2.5 py-1.5 min-h-[34px] text-xs items-center gap-1.5 cursor-pointer"
            title="เปิดโฟลเดอร์นี้ใน Explorer"
          >
            <i data-lucide="folder" class="w-3.5 h-3.5"></i>
          </button>` : ''}
          <button 
            onclick="requestDeleteFile(${idx})" 
            class="tesla-btn-danger px-2.5 py-1.5 min-h-[34px] text-xs inline-flex items-center gap-1 cursor-pointer"
            title="ลบไฟล์ออกจากโฟลเดอร์"
          >
            <i data-lucide="trash-2" class="w-3.5 h-3.5"></i>
          </button>
        </div>
      </div>
    `;
  }).join('');

  if (window.lucide) lucide.createIcons();
}

function requestDeleteFile(idx) {
  const file = renderedFiles[idx];
  if (!file) return;
  pendingDeleteAction = { type: 'single', file };

  document.getElementById('delete-modal-title').textContent = 'ยืนยันการลบไฟล์';
  document.getElementById('delete-modal-message').innerHTML =
    `ต้องการลบไฟล์ <span class="tesla-text font-semibold break-all">"${escapeHtml(file.name)}"</span> ออกจากโฟลเดอร์ <span class="text-[var(--tesla-accent)] font-mono">${escapeHtml(file.platform)}</span> ใช่หรือไม่?`;
  document.getElementById('delete-modal').classList.remove('hidden');
  if (window.lucide) lucide.createIcons();
}

function requestClearFiles() {
  if (renderedFiles.length === 0) return;
  pendingDeleteAction = { type: 'clear', platform: currentFilter };

  const scopeText = currentFilter === 'all'
    ? 'ทั้งหมดทุกแพลตฟอร์ม'
    : `หมวดหมู่ ${currentFilter === 'other' ? 'อื่นๆ' : currentFilter === 'converted' ? 'แปลงไฟล์' : currentFilter}`;

  document.getElementById('delete-modal-title').textContent = 'ยืนยันการเคลียร์รายการ (ลบไฟล์)';
  document.getElementById('delete-modal-message').innerHTML =
    `ต้องการลบไฟล์ <span class="tesla-text font-semibold">${renderedFiles.length} ไฟล์</span> (${escapeHtml(scopeText)}) ออกจากโฟลเดอร์ใช่หรือไม่?`;
  document.getElementById('delete-modal').classList.remove('hidden');
  if (window.lucide) lucide.createIcons();
}

function closeDeleteModal() {
  pendingDeleteAction = null;
  document.getElementById('delete-modal').classList.add('hidden');
}

async function executePendingDelete() {
  if (!pendingDeleteAction) return;
  const action = pendingDeleteAction;
  const confirmBtn = document.getElementById('confirm-delete-btn');
  confirmBtn.disabled = true;
  confirmBtn.innerHTML = `<span class="inline-block animate-spin mr-1">⟳</span> กำลังลบ...`;

  try {
    let res;
    if (action.type === 'single') {
      res = await fetch('/api/files/delete', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ relative_path: action.file.relative_path })
      });
    } else {
      res = await fetch('/api/files/clear', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ platform: action.platform })
      });
    }

    const data = await res.json();
    if (!res.ok) {
      throw new Error(data.detail || 'ไม่สามารถลบไฟล์ได้');
    }

    closeDeleteModal();
    await fetchFiles(true);
    fetchSystemStatus();
    showToast(data.message || 'ลบไฟล์เรียบร้อยแล้ว');
  } catch (err) {
    alert(`ข้อผิดพลาด: ${formatFetchErrorMessage(err)}`);
  } finally {
    confirmBtn.disabled = false;
    confirmBtn.innerHTML = `<i data-lucide="trash-2" class="w-3.5 h-3.5"></i> ยืนยันการลบ`;
    if (window.lucide) lucide.createIcons();
  }
}

function refreshFiles() {
  fetchFiles(true);
  fetchSystemStatus();
}

// Open Folder in Windows Explorer via API
async function openFolder(platform = null) {
  try {
    const res = await fetch('/api/open-folder', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ platform: platform })
    });
    const data = await res.json();
    if (data.success) {
      // Auto-copy folder path to clipboard so user can also press Win+R / Ctrl+V immediately
      if (data.path && navigator.clipboard) {
        try {
          await navigator.clipboard.writeText(data.path);
          showToast(`คัดลอกที่อยู่โฟลเดอร์ให้แล้ว! (หาก Win11 ไม่เด้งหน้าต่าง ให้กด Win+R แล้ว Ctrl+V หรือเปิดเว็บผ่าน run.bat)`);
          return;
        } catch (_) {}
      }
      showToast(data.message);
    } else {
      alert('ไม่สามารถเปิดโฟลเดอร์ได้');
    }
  } catch (err) {
    console.error('Error opening folder:', err);
  }
}

// Quick Copy Folder Path Helper (one-click clipboard + toast, no blocking prompt)
async function copyDownloadsPath() {
  const path = serverDownloadsDir || '/srv/orbit-pi/data/cloud/files/downloads';
  try {
    if (navigator.clipboard && window.isSecureContext) {
      await navigator.clipboard.writeText(path);
      showToast(`คัดลอกที่อยู่โฟลเดอร์แล้ว: ${path}`);
      return;
    }
  } catch (_) {}
  try {
    const ta = document.createElement('textarea');
    ta.value = path;
    ta.setAttribute('readonly', '');
    ta.style.position = 'fixed';
    ta.style.opacity = '0';
    document.body.appendChild(ta);
    ta.select();
    document.execCommand('copy');
    ta.remove();
    showToast(`คัดลอกที่อยู่โฟลเดอร์แล้ว: ${path}`);
  } catch (_) {
    showToast(`ที่อยู่โฟลเดอร์: ${path}`);
  }
}

function detectClientPlatform(rawUrl) {
  const s = (rawUrl || '').trim().toLowerCase();
  if (!/^https?:\/\//i.test(s)) return null;
  if (/\.(?:m3u8|mpd)(?:[?#]|$)/i.test(s)) return 'other';
  let host = s;
  let pathOnly = s.split('?')[0].split('#')[0];
  try {
    const u = new URL(rawUrl);
    host = u.hostname.toLowerCase();
    pathOnly = u.pathname.toLowerCase();
  } catch (_) {
    // Fallback to raw string match
  }
  if (host.includes('youtube.com') || host.includes('youtu.be')) return 'youtube';
  if (host.includes('tiktok.com') || host.includes('tiktokcdn') || host.includes('tiktokv.com') || host.includes('tikwm.com')) return 'tiktok';
  if (host.includes('instagram.com') || host.includes('instagr.am') || host.includes('cdninstagram.com') || host.includes('instagram.')) return 'instagram';
  if (host.includes('facebook.com') || host.includes('fb.watch') || host.includes('fb.com')) return 'facebook';
  if (host.includes('x.com') || host.includes('twitter.com') || host.includes('fxtwitter.com') || host.includes('vxtwitter.com')) return 'x';
  if (
    /\.(?:zip|rar|7z|tar|gz|pdf|docx?|xlsx?|pptx?|csv|epub|apk|dmg|exe|iso|mp4|mkv|webm|mov|mp3|m4a|wav|flac|jpg|jpeg|png|webp|gif|svg|avif)$/i.test(pathOnly)
    || (host.includes('drive.google.com') && (pathOnly.includes('/file/d/') || s.includes('export=download')))
    || (host.includes('dropbox.com') && (pathOnly.includes('/s/') || pathOnly.includes('/scl/fi/')))
    || (host === 'github.com' && pathOnly.includes('/releases/download/'))
  ) {
    return 'files';
  }
  return 'other';
}

function autoSelectPlatformFromUrl(rawUrl) {
  const detected = detectClientPlatform(rawUrl);
  if (detected && detected !== selectedSourcePlatform) {
    selectSourcePlatform(detected, false);
    const labelMap = {
      youtube: 'YouTube',
      tiktok: 'TikTok',
      instagram: 'Instagram',
      facebook: 'Facebook',
      x: 'X / Twitter',
      files: 'ไฟล์ตรง / Cloud',
      other: 'เว็บทั่วไป / .m3u8',
    };
    showToast(`ตรวจพบลิงก์ ${labelMap[detected] || detected} — ปรับโหมดให้อัตโนมัติแล้ว`);
  }
  return detected;
}

function handleSinglePastedUrl(rawUrl) {
  if (!/^https?:\/\//i.test(rawUrl)) return;
  const detected = autoSelectPlatformFromUrl(rawUrl);
  const lowPath = rawUrl.split('?')[0].toLowerCase();
  const isAudioExt = /\.(?:mp3|m4a|wav|flac|ogg|opus|aac)$/i.test(lowPath);
  const isPhotoOrFile = detected === 'files' && !/\.(?:mp4|mkv|webm|mov|avi|flv)$/i.test(lowPath) && !isAudioExt;
  if (isAudioExt) {
    setDownloadMode('audio');
  } else if (isPhotoOrFile || /tiktok\.com\/(?:@[\w.-]+|share)\/photo\/\d+/i.test(rawUrl)) {
    setDownloadMode('photo');
  } else if (selectedMode === 'photo' && (detected === 'youtube' || /\/reel\/|\/shorts\//i.test(rawUrl))) {
    setDownloadMode('video');
  }

  if (/\.(?:m3u8|mpd)(?:[?#]|$)/i.test(rawUrl) || detected === 'files') {
    showToast(detected === 'files'
      ? 'ตรวจพบลิงก์ไฟล์ตรง — กด "โหลดทันที" ได้เลยครับ'
      : 'วางลิงก์สตรีม .m3u8 แล้ว — กด "โหลดทันที" ได้เลยครับ');
    return;
  }
  const autoToggle = document.getElementById('auto-scan-on-paste-toggle');
  if (autoToggle?.checked) {
    setTimeout(() => scanProfileUrl(), 50);
  }
}

// Clipboard Paste
async function pasteClipboard() {
  try {
    const text = await navigator.clipboard.readText();
    const input = document.getElementById('url-input');
    const wasEmpty = !input.value.trim();
    if (text) {
      if (!wasEmpty) {
        input.value = input.value.trim() + '\n' + text;
      } else {
        input.value = text.trim();
      }
      const pastedLines = input.value.trim().split(/[\r\n,]+/).map(s => s.trim()).filter(Boolean);
      if (wasEmpty && pastedLines.length === 1) {
        handleSinglePastedUrl(pastedLines[0]);
      }
    }
  } catch (err) {
    alert('กรุณากด Ctrl+V เพื่อวางข้อความในช่อง URL');
  }
}

function clearInput() {
  document.getElementById('url-input').value = '';
  const customInput = document.getElementById('custom-name-input');
  if (customInput) customInput.value = '';
}

// Cookies Modal & Upload Manager
function openCookiesModal(defaultPlatform = null) {
  if (defaultPlatform) {
    const sel = document.getElementById('cookie-platform-select');
    if (sel && ['global', 'instagram', 'tiktok', 'facebook'].includes(defaultPlatform)) {
      sel.value = defaultPlatform;
    }
  }
  fetchSystemStatus();
  document.getElementById('cookies-modal').classList.remove('hidden');
  if (window.lucide) lucide.createIcons();
}

function closeCookiesModal() {
  document.getElementById('cookies-modal').classList.add('hidden');
}

async function saveCookiesFromModal() {
  const platform = document.getElementById('cookie-platform-select')?.value || 'global';
  const fileInput = document.getElementById('cookie-file-input');
  const contentInput = document.getElementById('cookie-content-input');
  const saveBtn = document.getElementById('save-cookies-btn');

  const selectedFile = fileInput?.files?.[0] || null;
  const rawText = (contentInput?.value || '').trim();

  if (!selectedFile && !rawText) {
    alert('กรุณาเลือกไฟล์ cookies.txt จากเครื่อง หรือวางข้อความคุกกี้ลงในช่องก่อนกดบันทึก');
    return;
  }

  const formData = new FormData();
  formData.append('platform', platform);
  if (selectedFile) {
    formData.append('file', selectedFile);
  }
  if (rawText) {
    formData.append('content', rawText);
  }

  if (saveBtn) {
    saveBtn.disabled = true;
    saveBtn.innerHTML = `<span class="inline-block animate-spin mr-1">⟳</span> กำลังบันทึก...`;
  }

  try {
    const res = await fetch('/api/cookies/save', {
      method: 'POST',
      body: formData,
    });
    const data = await res.json();
    if (!res.ok) {
      throw new Error(data.detail || 'ไม่สามารถบันทึกไฟล์คุกกี้ได้');
    }
    if (fileInput) fileInput.value = '';
    if (contentInput) contentInput.value = '';
    await fetchSystemStatus();
    showToast(data.message || 'บันทึก Cookies เรียบร้อยแล้ว');
    if (lastScanUrl) {
      closeCookiesModal();
      setTimeout(() => scanProfileUrl(currentProfileSection || 'all'), 150);
    }
  } catch (err) {
    alert(`ข้อผิดพลาด: ${formatFetchErrorMessage(err)}`);
  } finally {
    if (saveBtn) {
      saveBtn.disabled = false;
      saveBtn.innerHTML = `<i data-lucide="save" class="w-3.5 h-3.5"></i> บันทึก Cookies ทันที`;
      if (window.lucide) lucide.createIcons();
    }
  }
}

async function deleteSelectedPlatformCookies() {
  const platform = document.getElementById('cookie-platform-select')?.value || 'global';
  try {
    const res = await fetch('/api/cookies/delete', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ platform }),
    });
    const data = await res.json();
    if (!res.ok) {
      throw new Error(data.detail || 'ไม่สามารถลบไฟล์คุกกี้ได้');
    }
    await fetchSystemStatus();
    showToast(data.message || 'ลบไฟล์คุกกี้เรียบร้อยแล้ว');
  } catch (err) {
    alert(`ข้อผิดพลาด: ${formatFetchErrorMessage(err)}`);
  }
}

// Simple Toast Notification
function showToast(msg) {
  const toast = document.createElement('div');
  toast.className = 'tesla-surface fixed bottom-6 right-6 z-50 px-4 py-3 rounded-md text-xs font-medium flex items-center gap-2 transform transition-all duration-300 translate-y-2 opacity-0';
  toast.innerHTML = `<span class="text-emerald-600 dark:text-emerald-400 font-bold">✓</span> <span class="tesla-text">${escapeHtml(msg)}</span>`;
  document.body.appendChild(toast);

  setTimeout(() => {
    toast.classList.remove('translate-y-2', 'opacity-0');
  }, 10);

  setTimeout(() => {
    toast.classList.add('translate-y-2', 'opacity-0');
    setTimeout(() => toast.remove(), 300);
  }, 3500);
}

function escapeHtml(str) {
  if (!str) return '';
  return String(str)
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#039;');
}

// ============================================================
// File Converter UI & Logic
// ============================================================

const IMAGE_EXTS_JS = ['jpg', 'jpeg', 'png', 'webp', 'heic', 'heif', 'avif', 'bmp', 'tiff', 'tif', 'gif', 'ico'];
const AUDIO_EXTS_JS = ['mp3', 'wav', 'm4a', 'flac', 'ogg', 'aac', 'wma', 'opus'];
const VIDEO_EXTS_JS = ['mp4', 'mkv', 'mov', 'webm', 'avi', 'flv', 'ts', 'wmv', 'm4v', '3gp', 'mpeg', 'mpg'];

function switchWorkspaceTab(tab) {
  const tabs = {
    downloader: {
      btn: document.getElementById('tab-downloader'),
      panel: document.getElementById('panel-downloader'),
      activeCls: 'tesla-tab-active px-4 sm:px-5 min-h-[40px] py-2 text-xs sm:text-sm flex items-center gap-2 transition cursor-pointer',
    },
    converter: {
      btn: document.getElementById('tab-converter'),
      panel: document.getElementById('panel-converter'),
      activeCls: 'tesla-tab-active px-4 sm:px-5 min-h-[40px] py-2 text-xs sm:text-sm flex items-center gap-2 transition cursor-pointer',
    },
    crop: {
      btn: document.getElementById('tab-crop'),
      panel: document.getElementById('panel-crop'),
      activeCls: 'tesla-tab-active px-4 sm:px-5 min-h-[40px] py-2 text-xs sm:text-sm flex items-center gap-2 transition cursor-pointer',
    },
  };
  const idleCls = 'tesla-tab-idle px-4 sm:px-5 min-h-[40px] py-2 text-xs sm:text-sm flex items-center gap-2 transition cursor-pointer';

  Object.entries(tabs).forEach(([key, cfg]) => {
    if (!cfg.btn || !cfg.panel) return;
    if (key === tab) {
      cfg.panel.classList.remove('hidden');
      cfg.btn.className = cfg.activeCls;
    } else {
      cfg.panel.classList.add('hidden');
      cfg.btn.className = idleCls;
    }
  });

  if (window.lucide) lucide.createIcons();
}

function setupConverterDropZone() {
  const dropZone = document.getElementById('convert-drop-zone');
  const fileInput = document.getElementById('convert-file-input');
  if (!dropZone || !fileInput) return;

  fileInput.addEventListener('change', (e) => {
    if (e.target.files && e.target.files.length > 0) {
      addConvertFiles(e.target.files);
      fileInput.value = '';
    }
  });

  ['dragenter', 'dragover'].forEach(evt => {
    dropZone.addEventListener(evt, (e) => {
      e.preventDefault();
      e.stopPropagation();
      dropZone.classList.add('border-[var(--tesla-accent)]');
    });
  });

  ['dragleave', 'drop'].forEach(evt => {
    dropZone.addEventListener(evt, (e) => {
      e.preventDefault();
      e.stopPropagation();
      dropZone.classList.remove('border-[var(--tesla-accent)]');
    });
  });

  dropZone.addEventListener('drop', (e) => {
    if (e.dataTransfer?.files?.length) {
      addConvertFiles(e.dataTransfer.files);
    }
  });
}

function addConvertFiles(fileList) {
  const newFiles = Array.from(fileList);
  selectedConvertFiles = [...selectedConvertFiles, ...newFiles];

  // Auto-suggest an intelligent target format based on the first added file
  if (newFiles.length > 0) {
    const ext = (newFiles[0].name.split('.').pop() || '').toLowerCase();
    if (IMAGE_EXTS_JS.includes(ext) && ext !== 'gif') {
      selectConvertFormat(ext === 'jpg' || ext === 'jpeg' ? 'png' : 'jpg');
    } else if (AUDIO_EXTS_JS.includes(ext)) {
      selectConvertFormat(ext === 'mp3' ? 'm4a' : 'mp3');
    } else if (VIDEO_EXTS_JS.includes(ext)) {
      selectConvertFormat(ext === 'mp4' ? 'mp3' : 'mp4');
    }
  }

  renderSelectedConvertFiles();
}

function removeSelectedConvertFile(idx) {
  selectedConvertFiles.splice(idx, 1);
  renderSelectedConvertFiles();
}

function clearSelectedConvertFiles() {
  selectedConvertFiles = [];
  renderSelectedConvertFiles();
}

function formatReadableBytes(bytes) {
  if (!bytes) return '0 B';
  const units = ['B', 'KB', 'MB', 'GB'];
  let i = 0;
  let val = bytes;
  while (val >= 1024 && i < units.length - 1) {
    val /= 1024;
    i++;
  }
  return `${val.toFixed(1)} ${units[i]}`;
}

function renderSelectedConvertFiles() {
  const container = document.getElementById('selected-convert-files');
  const clearBtn = document.getElementById('clear-selected-convert-btn');

  if (selectedConvertFiles.length === 0) {
    container.classList.add('hidden');
    container.innerHTML = '';
    if (clearBtn) clearBtn.classList.add('hidden');
    return;
  }

  container.classList.remove('hidden');
  if (clearBtn) clearBtn.classList.remove('hidden');

  container.innerHTML = selectedConvertFiles.map((file, idx) => {
    const ext = (file.name.split('.').pop() || '').toLowerCase();
    let badgeColor = 'tesla-badge-neutral';
    if (VIDEO_EXTS_JS.includes(ext)) badgeColor = 'tesla-badge-accent';
    else if (AUDIO_EXTS_JS.includes(ext)) badgeColor = 'bg-pink-500/15 text-pink-700 dark:text-pink-400 border border-pink-500/30';
    else if (IMAGE_EXTS_JS.includes(ext)) badgeColor = 'tesla-badge-success';

    return `
      <div class="tesla-subpanel flex items-center justify-between gap-3 px-3.5 py-2.5 rounded-md">
        <div class="flex items-center gap-2.5 min-w-0">
          <span class="px-2 py-0.5 rounded text-[10px] font-mono uppercase ${badgeColor} shrink-0">.${escapeHtml(ext)}</span>
          <span class="text-xs tesla-text truncate font-medium" title="${escapeHtml(file.name)}">${escapeHtml(file.name)}</span>
          <span class="text-[11px] tesla-text-muted shrink-0">${formatReadableBytes(file.size)}</span>
        </div>
        <button type="button" onclick="removeSelectedConvertFile(${idx})" class="tesla-btn-danger p-1 transition cursor-pointer" title="นำออก">
          <i data-lucide="x" class="w-3.5 h-3.5"></i>
        </button>
      </div>
    `;
  }).join('');

  if (window.lucide) lucide.createIcons();
}

function selectConvertFormat(fmt) {
  selectedConvertFormat = fmt;
  const buttons = document.querySelectorAll('#convert-format-groups .fmt-btn');
  buttons.forEach(btn => {
    if (btn.dataset.fmt === fmt) {
      btn.className = 'fmt-btn tesla-tab-active px-2.5 py-1 text-xs font-mono transition cursor-pointer';
    } else {
      btn.className = 'fmt-btn tesla-pill-idle px-2.5 py-1 text-xs font-mono transition cursor-pointer';
    }
  });
}

async function submitConvert() {
  if (selectedConvertFiles.length === 0) {
    alert('กรุณาเลือกไฟล์ที่ต้องการแปลงก่อน');
    return;
  }

  const btn = document.getElementById('start-convert-btn');
  const quality = document.getElementById('convert-quality').value || 'high';

  const formData = new FormData();
  selectedConvertFiles.forEach(file => formData.append('files', file));
  formData.append('target_format', selectedConvertFormat);
  formData.append('quality', quality);

  btn.disabled = true;
  btn.innerHTML = `<span class="inline-block animate-spin mr-1">⟳</span> กำลังอัปโหลดและแปลงไฟล์...`;

  try {
    const res = await fetch('/api/convert', {
      method: 'POST',
      body: formData
    });
    const data = await res.json();
    if (!res.ok) {
      throw new Error(data.detail || 'ไม่สามารถเริ่มแปลงไฟล์ได้');
    }

    clearSelectedConvertFiles();
    await fetchTasks();
    showToast(data.message || 'ส่งเข้าคิวแปลงไฟล์เรียบร้อยแล้ว');
  } catch (err) {
    alert(`ข้อผิดพลาด: ${formatFetchErrorMessage(err)}`);
  } finally {
    btn.disabled = false;
    btn.innerHTML = `<i data-lucide="repeat" class="w-4 h-4"></i><span>เริ่มแปลงไฟล์ทันที</span>`;
    if (window.lucide) lucide.createIcons();
  }
}

function requestQuickConvert(idx) {
  const file = renderedFiles[idx];
  if (!file) return;
  pendingQuickConvertFile = file;

  document.getElementById('quick-convert-filename').textContent = file.name;
  const select = document.getElementById('quick-convert-format');

  let options = [];
  if (file.type === 'video') {
    options = [
      { v: 'mp4', l: 'วิดีโอ MP4 (มาตรฐานเล่นได้ทุกเครื่อง)' },
      { v: 'mp3', l: 'สกัดเฉพาะเสียง MP3' },
      { v: 'gif', l: 'ภาพเคลื่อนไหว GIF' },
      { v: 'mkv', l: 'วิดีโอ MKV' },
      { v: 'mov', l: 'วิดีโอ MOV' },
      { v: 'webm', l: 'วิดีโอ WEBM' },
      { v: 'wav', l: 'สกัดเสียง WAV' },
      { v: 'm4a', l: 'สกัดเสียง M4A' },
    ];
  } else if (file.type === 'audio') {
    options = [
      { v: 'mp3', l: 'เสียง MP3' },
      { v: 'm4a', l: 'เสียง M4A (AAC)' },
      { v: 'wav', l: 'เสียง WAV (ไม่บีบอัด)' },
      { v: 'flac', l: 'เสียง FLAC (Lossless)' },
      { v: 'ogg', l: 'เสียง OGG' },
    ];
  } else {
    options = [
      { v: 'jpg', l: 'รูปภาพ JPG' },
      { v: 'png', l: 'รูปภาพ PNG' },
      { v: 'webp', l: 'รูปภาพ WEBP' },
      { v: 'pdf', l: 'เอกสาร PDF' },
      { v: 'ico', l: 'ไอคอน ICO' },
    ];
  }

  // Filter out identical format unless video->mp4 compression desired
  const currentExt = (file.ext || '').toLowerCase();
  select.innerHTML = options.map(o =>
    `<option value="${o.v}" ${o.v === currentExt ? '' : ''}>${o.l}</option>`
  ).join('');

  // Pick a sensible non-identical default
  const diffOpt = options.find(o => o.v !== currentExt);
  if (diffOpt) select.value = diffOpt.v;

  document.getElementById('quick-convert-modal').classList.remove('hidden');
  if (window.lucide) lucide.createIcons();
}

function closeQuickConvertModal() {
  pendingQuickConvertFile = null;
  document.getElementById('quick-convert-modal').classList.add('hidden');
}

async function executeQuickConvert() {
  if (!pendingQuickConvertFile) return;
  const file = pendingQuickConvertFile;
  const targetFormat = document.getElementById('quick-convert-format').value;
  const quality = document.getElementById('quick-convert-quality').value;
  const btn = document.getElementById('confirm-quick-convert-btn');

  btn.disabled = true;
  btn.innerHTML = `<span class="inline-block animate-spin mr-1">⟳</span> กำลังส่ง...`;

  try {
    const res = await fetch('/api/convert-local', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        relative_path: file.relative_path,
        target_format: targetFormat,
        quality: quality,
      })
    });
    const data = await res.json();
    if (!res.ok) {
      throw new Error(data.detail || 'ไม่สามารถแปลงไฟล์ได้');
    }

    closeQuickConvertModal();
    await fetchTasks();
    showToast(data.message || 'เริ่มแปลงไฟล์แล้ว');
  } catch (err) {
    alert(`ข้อผิดพลาด: ${formatFetchErrorMessage(err)}`);
  } finally {
    btn.disabled = false;
    btn.innerHTML = `<i data-lucide="repeat" class="w-3.5 h-3.5"></i> เริ่มแปลงไฟล์`;
    if (window.lucide) lucide.createIcons();
  }
}

// ============================================================
// Interactive Video & Image Cropper (Auto-Crop + Visual Box)
// ============================================================

const cropState = {
  sourceType: null, // 'local' | 'upload'
  relativePath: null,
  file: null,
  tempToken: null,
  objectUrl: null,
  mediaType: 'video', // 'video' | 'image'
  filename: '',
  naturalWidth: 0,
  naturalHeight: 0,
  aspectRatio: 'free',
  // Normalized box coordinates [0..1]
  box: { x: 0, y: 0, w: 1, h: 1 },
  drag: null,
};

function setupCropEditor() {
  const dropZone = document.getElementById('crop-drop-zone');
  const fileInput = document.getElementById('crop-file-input');
  const cropBox = document.getElementById('crop-box');
  const video = document.getElementById('crop-preview-video');
  const seeker = document.getElementById('crop-video-seeker');

  if (!dropZone || !fileInput || !cropBox) return;

  fileInput.addEventListener('change', (e) => {
    if (e.target.files && e.target.files[0]) {
      loadCropFromUpload(e.target.files[0]);
      fileInput.value = '';
    }
  });

  ['dragenter', 'dragover'].forEach(evt => {
    dropZone.addEventListener(evt, (e) => {
      e.preventDefault();
      e.stopPropagation();
      dropZone.classList.add('border-[var(--tesla-accent)]');
    });
  });

  ['dragleave', 'drop'].forEach(evt => {
    dropZone.addEventListener(evt, (e) => {
      e.preventDefault();
      e.stopPropagation();
      dropZone.classList.remove('border-[var(--tesla-accent)]');
    });
  });

  dropZone.addEventListener('drop', (e) => {
    if (e.dataTransfer?.files?.length) {
      loadCropFromUpload(e.dataTransfer.files[0]);
    }
  });

  // Video playback & scrubber sync
  if (video && seeker) {
    video.addEventListener('timeupdate', () => {
      if (video.duration) {
        seeker.value = ((video.currentTime / video.duration) * 100).toFixed(2);
        updateCropVideoTimeLabel();
      }
    });
    video.addEventListener('ended', () => updateCropPlayButton(false));
    seeker.addEventListener('input', () => {
      if (video.duration) {
        video.currentTime = (parseFloat(seeker.value) / 100) * video.duration;
        updateCropVideoTimeLabel();
      }
    });
  }

  // Pointer dragging & resizing on crop box
  cropBox.addEventListener('pointerdown', (e) => {
    if (cropState.naturalWidth <= 0) return;
    e.preventDefault();
    const handle = e.target.dataset?.handle || 'move';
    const wrapper = document.getElementById('crop-media-wrapper');
    const rect = wrapper.getBoundingClientRect();
    if (!rect.width || !rect.height) return;

    cropState.drag = {
      handle,
      startX: e.clientX,
      startY: e.clientY,
      stageW: rect.width,
      stageH: rect.height,
      startBox: { ...cropState.box },
    };
    cropBox.setPointerCapture?.(e.pointerId);
  });

  window.addEventListener('pointermove', (e) => {
    if (!cropState.drag) return;
    const d = cropState.drag;
    const dx = (e.clientX - d.startX) / d.stageW;
    const dy = (e.clientY - d.startY) / d.stageH;
    const sb = d.startBox;
    const minNorm = 0.05;
    let { x, y, w, h } = sb;

    if (d.handle === 'move') {
      x = Math.max(0, Math.min(1 - w, sb.x + dx));
      y = Math.max(0, Math.min(1 - h, sb.y + dy));
    } else {
      let left = sb.x;
      let top = sb.y;
      let right = sb.x + sb.w;
      let bottom = sb.y + sb.h;

      if (d.handle.includes('w')) left = Math.min(right - minNorm, Math.max(0, sb.x + dx));
      if (d.handle.includes('e')) right = Math.max(left + minNorm, Math.min(1, sb.x + sb.w + dx));
      if (d.handle.includes('n')) top = Math.min(bottom - minNorm, Math.max(0, sb.y + dy));
      if (d.handle.includes('s')) bottom = Math.max(top + minNorm, Math.min(1, sb.y + sb.h + dy));

      x = left;
      y = top;
      w = right - left;
      h = bottom - top;

      // Enforce aspect ratio lock if active
      const normRatio = getNormalizedTargetRatio();
      if (normRatio) {
        if (d.handle === 'n' || d.handle === 's') {
          w = h * normRatio;
          if (x + w > 1) {
            w = 1 - x;
            h = w / normRatio;
            if (d.handle === 'n') y = bottom - h;
          }
        } else {
          h = w / normRatio;
          if (y + h > 1) {
            h = 1 - y;
            w = h * normRatio;
            if (d.handle.includes('w')) x = right - w;
          }
          if (d.handle.includes('n')) {
            y = Math.max(0, bottom - h);
          }
        }
      }
    }

    cropState.box = { x, y, w, h };
    renderCropBox();
  });

  window.addEventListener('pointerup', () => {
    cropState.drag = null;
  });

  window.addEventListener('resize', () => {
    if (!document.getElementById('panel-crop').classList.contains('hidden')) {
      renderCropBox();
    }
  });
}

function getTargetPixelRatio() {
  switch (cropState.aspectRatio) {
    case '16:9': return 16 / 9;
    case '9:16': return 9 / 16;
    case '1:1': return 1;
    case '4:5': return 4 / 5;
    case '4:3': return 4 / 3;
    default: return null;
  }
}

function getNormalizedTargetRatio() {
  const pxRatio = getTargetPixelRatio();
  if (!pxRatio || !cropState.naturalWidth || !cropState.naturalHeight) return null;
  const mediaRatio = cropState.naturalWidth / cropState.naturalHeight;
  return pxRatio / mediaRatio;
}

function resetCropSource() {
  if (cropState.objectUrl) {
    URL.revokeObjectURL(cropState.objectUrl);
  }
  const video = document.getElementById('crop-preview-video');
  const img = document.getElementById('crop-preview-image');
  if (video) {
    video.pause();
    video.removeAttribute('src');
    video.load();
    video.classList.add('hidden');
  }
  if (img) {
    img.removeAttribute('src');
    img.classList.add('hidden');
  }

  cropState.sourceType = null;
  cropState.relativePath = null;
  cropState.file = null;
  cropState.tempToken = null;
  cropState.objectUrl = null;
  cropState.naturalWidth = 0;
  cropState.naturalHeight = 0;

  document.getElementById('crop-drop-zone').classList.remove('hidden');
  document.getElementById('crop-editor-area').classList.add('hidden');
  document.getElementById('crop-change-file-btn').classList.add('hidden');
  document.getElementById('crop-box').classList.add('hidden');
  document.getElementById('crop-video-controls').classList.add('hidden');
}

function loadCropFromUpload(file) {
  resetCropSource();
  const ext = (file.name.split('.').pop() || '').toLowerCase();
  const isImage = IMAGE_EXTS_JS.includes(ext) && ext !== 'gif';
  const isVideo = VIDEO_EXTS_JS.includes(ext) || ext === 'gif';
  if (!isImage && !isVideo) {
    alert('รองรับเฉพาะไฟล์วิดีโอหรือรูปภาพเท่านั้น');
    return;
  }

  cropState.sourceType = 'upload';
  cropState.file = file;
  cropState.filename = file.name;
  cropState.mediaType = isImage ? 'image' : 'video';
  cropState.objectUrl = URL.createObjectURL(file);

  document.getElementById('crop-source-badge').textContent = 'ไฟล์จากเครื่อง';
  showCropMediaPreview(cropState.objectUrl, file.name, cropState.mediaType);
}

function openCropFromLibrary(idx) {
  const file = renderedFiles[idx];
  if (!file) return;
  resetCropSource();

  const encodedPath = file.relative_path.split('/').map(encodeURIComponent).join('/');
  const fileUrl = `/downloads/${encodedPath}`;

  cropState.sourceType = 'local';
  cropState.relativePath = file.relative_path;
  cropState.filename = file.name;
  cropState.mediaType = file.type === 'image' ? 'image' : 'video';

  switchWorkspaceTab('crop');
  document.getElementById('crop-source-badge').textContent = `จากคลัง (${file.platform})`;
  showCropMediaPreview(fileUrl, file.name, cropState.mediaType);
  document.getElementById('panel-crop').scrollIntoView({ behavior: 'smooth', block: 'start' });
}

function showCropMediaPreview(srcUrl, displayName, mediaType) {
  document.getElementById('crop-drop-zone').classList.add('hidden');
  document.getElementById('crop-editor-area').classList.remove('hidden');
  document.getElementById('crop-change-file-btn').classList.remove('hidden');
  document.getElementById('crop-filename-label').textContent = displayName;
  document.getElementById('crop-dimensions-text').textContent = 'กำลังโหลดตัวอย่างสื่อ...';

  const video = document.getElementById('crop-preview-video');
  const img = document.getElementById('crop-preview-image');
  const videoControls = document.getElementById('crop-video-controls');
  const cropBox = document.getElementById('crop-box');

  setCropAspectRatio('free', false);

  if (mediaType === 'image') {
    video.classList.add('hidden');
    videoControls.classList.add('hidden');
    img.classList.remove('hidden');

    img.onload = () => {
      cropState.naturalWidth = img.naturalWidth;
      cropState.naturalHeight = img.naturalHeight;
      cropState.box = { x: 0, y: 0, w: 1, h: 1 };
      cropBox.classList.remove('hidden');
      renderCropBox();
    };
    img.onerror = () => {
      document.getElementById('crop-dimensions-text').textContent = 'ไม่สามารถแสดงตัวอย่างรูปนี้บนเบราว์เซอร์ได้ (สามารถกด "ตัดขอบดำอัตโนมัติ" ได้เลย)';
    };
    img.src = srcUrl;
  } else {
    img.classList.add('hidden');
    video.classList.remove('hidden');
    videoControls.classList.remove('hidden');
    updateCropPlayButton(false);

    video.onloadedmetadata = () => {
      cropState.naturalWidth = video.videoWidth;
      cropState.naturalHeight = video.videoHeight;
      cropState.box = { x: 0, y: 0, w: 1, h: 1 };
      cropBox.classList.remove('hidden');
      renderCropBox();
      updateCropVideoTimeLabel();
    };
    video.onerror = () => {
      document.getElementById('crop-dimensions-text').textContent = 'เบราว์เซอร์ไม่รองรับการเล่นไฟล์นี้โดยตรง (ยังสามารถกด "ตรวจจับขอบดำอัตโนมัติ" เพื่อครอบได้ครับ)';
    };
    video.src = srcUrl;
  }

  if (window.lucide) lucide.createIcons();
}

function toggleCropVideoPlay() {
  const video = document.getElementById('crop-preview-video');
  if (!video || !video.src) return;
  if (video.paused) {
    video.play().catch(() => {});
    updateCropPlayButton(true);
  } else {
    video.pause();
    updateCropPlayButton(false);
  }
}

function updateCropPlayButton(playing) {
  const btn = document.getElementById('crop-play-btn');
  if (!btn) return;
  btn.innerHTML = `<i data-lucide="${playing ? 'pause' : 'play'}" class="w-4 h-4"></i>`;
  if (window.lucide) lucide.createIcons();
}

function formatSec(sec) {
  if (!sec || isNaN(sec)) return '0:00';
  const m = Math.floor(sec / 60);
  const s = Math.floor(sec % 60);
  return `${m}:${s < 10 ? '0' : ''}${s}`;
}

function updateCropVideoTimeLabel() {
  const video = document.getElementById('crop-preview-video');
  const label = document.getElementById('crop-video-time');
  if (video && label) {
    label.textContent = `${formatSec(video.currentTime)} / ${formatSec(video.duration)}`;
  }
}

function setCropAspectRatio(ratio, applyToBox = true) {
  cropState.aspectRatio = ratio;
  document.querySelectorAll('.crop-ratio-btn').forEach(btn => {
    if (btn.dataset.ratio === ratio) {
      btn.className = 'crop-ratio-btn tesla-tab-active px-2.5 py-1 transition cursor-pointer';
    } else {
      btn.className = 'crop-ratio-btn tesla-pill-idle px-2.5 py-1 transition cursor-pointer';
    }
  });

  if (!applyToBox || !cropState.naturalWidth) return;

  const normRatio = getNormalizedTargetRatio();
  if (normRatio) {
    let { x, y, w, h } = cropState.box;
    const cx = x + w / 2;
    const cy = y + h / 2;
    if (w / h > normRatio) {
      w = h * normRatio;
    } else {
      h = w / normRatio;
    }
    if (w > 1) { w = 1; h = w / normRatio; }
    if (h > 1) { h = 1; w = h * normRatio; }
    x = Math.max(0, Math.min(1 - w, cx - w / 2));
    y = Math.max(0, Math.min(1 - h, cy - h / 2));
    cropState.box = { x, y, w, h };
  }
  renderCropBox();
}

function resetCropBox() {
  setCropAspectRatio('free', false);
  cropState.box = { x: 0, y: 0, w: 1, h: 1 };
  renderCropBox();
}

function getPixelCropBox() {
  const nw = cropState.naturalWidth || 0;
  const nh = cropState.naturalHeight || 0;
  if (!nw || !nh) return null;
  const x = Math.round(cropState.box.x * nw);
  const y = Math.round(cropState.box.y * nh);
  const w = Math.max(16, Math.round(cropState.box.w * nw));
  const h = Math.max(16, Math.round(cropState.box.h * nh));
  return {
    x: Math.min(x, Math.max(0, nw - w)),
    y: Math.min(y, Math.max(0, nh - h)),
    w: Math.min(w, nw),
    h: Math.min(h, nh),
  };
}

function renderCropBox() {
  const cropBox = document.getElementById('crop-box');
  const dimText = document.getElementById('crop-dimensions-text');
  if (!cropBox || !cropState.naturalWidth) return;

  cropBox.style.left = `${(cropState.box.x * 100).toFixed(3)}%`;
  cropBox.style.top = `${(cropState.box.y * 100).toFixed(3)}%`;
  cropBox.style.width = `${(cropState.box.w * 100).toFixed(3)}%`;
  cropBox.style.height = `${(cropState.box.h * 100).toFixed(3)}%`;

  const px = getPixelCropBox();
  if (px && dimText) {
    dimText.textContent = `ต้นฉบับ: ${cropState.naturalWidth}×${cropState.naturalHeight} px  ➔  หลังครอบ: ${px.w}×${px.h} px`;
  }
}

async function runAutoDetectCrop() {
  if (!cropState.sourceType) return;
  const btn = document.getElementById('auto-detect-crop-btn');
  btn.disabled = true;
  btn.innerHTML = `<span class="inline-block animate-spin mr-1">⟳</span> กำลังสแกนขอบดำ...`;

  try {
    let res;
    if (cropState.sourceType === 'local') {
      res = await fetch('/api/crop/detect-local', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ relative_path: cropState.relativePath }),
      });
    } else if (cropState.tempToken) {
      // Already uploaded once — re-detect or apply
      const formData = new FormData();
      formData.append('file', cropState.file);
      res = await fetch('/api/crop/detect-upload', { method: 'POST', body: formData });
    } else {
      const formData = new FormData();
      formData.append('file', cropState.file);
      res = await fetch('/api/crop/detect-upload', { method: 'POST', body: formData });
    }

    const data = await res.json();
    if (!res.ok) {
      throw new Error(data.detail || 'ไม่สามารถสแกนขอบดำได้');
    }

    if (data.temp_token) {
      cropState.tempToken = data.temp_token;
    }

    cropState.naturalWidth = data.media_width;
    cropState.naturalHeight = data.media_height;
    setCropAspectRatio('free', false);

    cropState.box = {
      x: data.x / data.media_width,
      y: data.y / data.media_height,
      w: data.w / data.media_width,
      h: data.h / data.media_height,
    };
    document.getElementById('crop-box').classList.remove('hidden');
    renderCropBox();

    if (data.found_black_bars) {
      showToast(`ตรวจพบขอบดำเกิน! ปรับกรอบเป็น ${data.w}×${data.h} px ให้แล้ว`);
    } else {
      showToast('ไม่พบขอบดำเกินในสื่อนี้ (ภาพเต็มเฟรมอยู่แล้ว)');
    }
  } catch (err) {
    alert(`ข้อผิดพลาด: ${formatFetchErrorMessage(err)}`);
  } finally {
    btn.disabled = false;
    btn.innerHTML = `<i data-lucide="sparkles" class="w-3.5 h-3.5"></i><span>ตรวจจับขอบดำอัตโนมัติ</span>`;
    if (window.lucide) lucide.createIcons();
  }
}

async function submitCrop(autoCrop = false) {
  if (!cropState.sourceType) {
    alert('กรุณาเลือกวิดีโอหรือรูปภาพก่อน');
    return;
  }

  const px = getPixelCropBox();
  if (!autoCrop && !px) {
    alert('กรุณารอสักครู่ให้โหลดขนาดสื่อ หรือใช้ปุ่ม "ตัดขอบดำอัตโนมัติ"');
    return;
  }

  const autoBtn = document.getElementById('submit-auto-crop-btn');
  const manualBtn = document.getElementById('submit-manual-crop-btn');
  autoBtn.disabled = true;
  manualBtn.disabled = true;
  const targetBtn = autoCrop ? autoBtn : manualBtn;
  const origHtml = targetBtn.innerHTML;
  targetBtn.innerHTML = `<span class="inline-block animate-spin mr-1">⟳</span> กำลังส่งเข้าคิว...`;

  try {
    let res;
    if (cropState.sourceType === 'local') {
      res = await fetch('/api/crop/local', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          relative_path: cropState.relativePath,
          auto_crop: autoCrop,
          x: px ? px.x : null,
          y: px ? px.y : null,
          w: px ? px.w : null,
          h: px ? px.h : null,
        }),
      });
    } else {
      const formData = new FormData();
      if (cropState.tempToken) {
        formData.append('temp_token', cropState.tempToken);
        formData.append('original_name', cropState.filename);
      } else {
        formData.append('file', cropState.file);
      }
      formData.append('auto_crop', autoCrop ? 'true' : 'false');
      if (px && !autoCrop) {
        formData.append('x', String(px.x));
        formData.append('y', String(px.y));
        formData.append('w', String(px.w));
        formData.append('h', String(px.h));
      }
      res = await fetch('/api/crop/upload', { method: 'POST', body: formData });
    }

    const data = await res.json();
    if (!res.ok) {
      throw new Error(data.detail || 'ไม่สามารถเริ่มครอบไฟล์ได้');
    }

    // Clear temp_token once handed off to worker so it isn't reused after cleanup
    cropState.tempToken = null;
    await fetchTasks();
    showToast(data.message || 'ส่งเข้าคิวครอบไฟล์แล้ว ดูความคืบหน้าได้ที่คลังไฟล์ด้านล่าง');
    document.getElementById('queue-section').scrollIntoView({ behavior: 'smooth', block: 'nearest' });
  } catch (err) {
    alert(`ข้อผิดพลาด: ${formatFetchErrorMessage(err)}`);
  } finally {
    autoBtn.disabled = false;
    manualBtn.disabled = false;
    targetBtn.innerHTML = origHtml;
    if (window.lucide) lucide.createIcons();
  }
}

// ============================================================
// Profile / Playlist Scanner, Load More & Media Preview Logic
// ============================================================

let scannedItems = [];
let scannedSelectedUrls = new Set();
let lastScanUrl = '';
let scanHasMore = false;
const previewCache = new Map();
let previewState = {
  idx: -1,
  item: null,
  images: [],
  imageIdx: 0,
};

function updateScanMetaBar() {
  const badge = document.getElementById('scan-count-badge');
  if (badge) {
    badge.textContent = scanHasMore
      ? `แสดง ${scannedItems.length} รายการ (ยังมีเพิ่มอีก)`
      : `พบ ${scannedItems.length} รายการ`;
  }

  const loadMoreBar = document.getElementById('scan-load-more-bar');
  const loadMoreBtn = document.getElementById('scan-load-more-btn');
  const limit = parseInt(document.getElementById('scan-limit-select')?.value || '30', 10);

  if (loadMoreBar) {
    loadMoreBar.classList.toggle('hidden', !scanHasMore);
  }
  if (loadMoreBtn && !loadMoreBtn.disabled) {
    loadMoreBtn.innerHTML = `<i data-lucide="plus-circle" class="w-4 h-4"></i><span>โหลดรายการเพิ่มอีก (+${limit} รายการ)</span>`;
    if (window.lucide) lucide.createIcons();
  }
}

document.addEventListener('DOMContentLoaded', () => {
  const limitSelect = document.getElementById('scan-limit-select');
  if (limitSelect) {
    limitSelect.addEventListener('change', () => updateScanMetaBar());
  }

  const urlInput = document.getElementById('url-input');
  if (urlInput) {
    // Auto-preview when pasting a single URL into an empty input box (skip auto-scan alert for direct .m3u8)
    urlInput.addEventListener('paste', () => {
      const wasEmpty = !urlInput.value.trim();
      if (!wasEmpty) return;
      setTimeout(() => {
        const lines = urlInput.value.trim().split(/[\r\n,]+/).map(s => s.trim()).filter(Boolean);
        if (lines.length === 1) {
          handleSinglePastedUrl(lines[0]);
        }
      }, 60);
    });

    // Auto-detect platform when typing or editing a single URL
    let autoDetectTimer = null;
    urlInput.addEventListener('input', () => {
      clearTimeout(autoDetectTimer);
      autoDetectTimer = setTimeout(() => {
        const lines = urlInput.value.trim().split(/[\r\n,]+/).map(s => s.trim()).filter(Boolean);
        if (lines.length === 1 && /^https?:\/\//i.test(lines[0])) {
          autoSelectPlatformFromUrl(lines[0]);
        }
      }, 220);
    });

    // Pressing Enter (without Shift) triggers Search & Preview
    urlInput.addEventListener('keydown', (e) => {
      if (e.key === 'Enter' && !e.shiftKey) {
        const lines = urlInput.value.trim().split(/[\r\n]+/).filter(Boolean);
        if (lines.length <= 1 && urlInput.value.trim()) {
          e.preventDefault();
          scanProfileUrl();
        }
      }
    });
  }

  document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape') {
      const modal = document.getElementById('media-preview-modal');
      if (modal && !modal.classList.contains('hidden')) {
        closePreviewModal();
      }
    }
  });
});

let currentProfileInfo = null;
let currentProfileSection = 'all';

function renderScanProfileHeader(data) {
  const card = document.getElementById('scan-profile-card');
  const noticeEl = document.getElementById('scan-cookies-notice');
  const noticeTextEl = document.getElementById('scan-cookies-notice-text');
  const noticeBtnEl = document.getElementById('scan-cookies-action-btn');
  const prof = data?.profile_info || null;
  const plat = (prof?.platform || data?.platform || 'instagram').toLowerCase();
  const isTikTok = plat === 'tiktok';
  currentProfileInfo = prof;
  currentProfileSection = data?.section || 'all';

  if (card) {
    if (prof) {
      const avEl = document.getElementById('scan-profile-avatar');
      const nameEl = document.getElementById('scan-profile-name');
      const userEl = document.getElementById('scan-profile-username');
      const statsEl = document.getElementById('scan-profile-stats');
      const avBtn = document.getElementById('download-profile-avatar-btn');

      card.className = 'tesla-surface p-3.5 rounded-md space-y-3';

      if (avEl) {
        avEl.src = prof.avatar_preview_url || prof.avatar_url || '';
        avEl.className = 'w-14 h-14 rounded-full object-cover border-2 border-[var(--tesla-accent)] bg-black shrink-0';
      }
      if (nameEl) nameEl.textContent = prof.full_name || prof.username || '';
      if (userEl) {
        userEl.textContent = prof.username ? `@${prof.username}` : '';
        userEl.className = 'text-xs tesla-text-secondary font-mono';
      }
      if (statsEl) statsEl.textContent = prof.stats || (isTikTok ? 'โปรไฟล์ TikTok' : 'โปรไฟล์ Instagram');
      if (avBtn) avBtn.classList.toggle('hidden', !prof.avatar_url);

      const allowedSections = isTikTok
        ? new Set(['all', 'posts', 'videos', 'photos', 'stories', 'avatar'])
        : new Set(['all', 'posts', 'reels', 'stories', 'highlights', 'avatar']);

      const activeTabCls =
        'prof-sec-tab tesla-pill-active px-3 py-1.5 text-xs transition cursor-pointer';
      const inactiveTabCls =
        'prof-sec-tab tesla-pill-idle px-3 py-1.5 text-xs transition cursor-pointer';

      document.querySelectorAll('#profile-section-tabs .prof-sec-tab').forEach(tab => {
        const sec = tab.getAttribute('data-section');
        if (sec === 'posts') {
          tab.textContent = isTikTok ? 'โพสต์ทั้งหมด' : 'โพสต์ (รูป & วิดีโอ)';
        }
        const visible = allowedSections.has(sec);
        const active = visible && sec === currentProfileSection;
        tab.className = `${visible ? '' : 'hidden '}${active ? activeTabCls : inactiveTabCls}`;
      });
    } else {
      card.classList.add('hidden');
    }
  }

  const headingWrap = document.getElementById('scan-source-heading-wrap');
  if (headingWrap) {
    headingWrap.classList.toggle('hidden', Boolean(prof));
  }

  if (noticeEl && noticeTextEl) {
    if (data?.notice) {
      noticeTextEl.textContent = data.notice;
      if (noticeBtnEl) {
        const showAction = Boolean(data?.requires_cookies);
        noticeBtnEl.classList.toggle('hidden', !showAction);
        const targetCookiePlat = isTikTok ? 'tiktok' : (plat === 'facebook' ? 'facebook' : 'instagram');
        noticeBtnEl.setAttribute('onclick', `openCookiesModal('${targetCookiePlat}')`);
      }
      noticeEl.classList.remove('hidden');
    } else {
      noticeEl.classList.add('hidden');
    }
  }
}

function switchProfileSection(section) {
  const input = document.getElementById('url-input');
  if (input && input.value) {
    let u = input.value.trim();
    if (/tiktok\.com\/@[\w.-]+\/(posts|videos|photos|stories|story|avatar)\/?(?:\?|#|$)/i.test(u)) {
      input.value = u.replace(/(tiktok\.com\/@[\w.-]+)\/(?:posts|videos|photos|stories|story|avatar)\/?(\?.*|#.*)?$/i, '$1$2');
    } else if (/instagram\.com\/[\w.]+\/(posts|reels|stories|highlights|avatar)\/?(?:\?|#|$)/i.test(u)) {
      input.value = u.replace(/(instagram\.com\/[\w.]+)\/(?:posts|reels|stories|highlights|avatar)\/?(\?.*|#.*)?$/i, '$1/$2');
    }
  }
  currentProfileSection = section || 'all';
  scanProfileUrl(currentProfileSection);
}

async function downloadProfileAvatar() {
  if (!currentProfileInfo || !currentProfileInfo.avatar_url) {
    alert('ไม่พบลิงก์รูปโปรไฟล์');
    return;
  }
  const titleName = `${currentProfileInfo.username || 'instagram'}_profile`;
  try {
    const res = await fetch('/api/download', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        urls: currentProfileInfo.avatar_url,
        mode: 'photo',
        custom_title: titleName,
      })
    });
    const result = await res.json();
    if (!res.ok) {
      throw new Error(result.detail || 'ไม่สามารถดาวน์โหลดรูปโปรไฟล์ได้');
    }
    await fetchTasks();
    showToast(`กำลังดาวน์โหลดรูปโปรไฟล์ของ @${currentProfileInfo.username}`);
    document.getElementById('queue-section').scrollIntoView({ behavior: 'smooth', block: 'nearest' });
  } catch (err) {
    alert(`ข้อผิดพลาด: ${formatFetchErrorMessage(err)}`);
  }
}

let isScanningUrl = false;
async function scanProfileUrl(sectionOverride = null) {
  if (isScanningUrl) return;
  const input = document.getElementById('url-input');
  const urlText = input.value.trim();
  const limit = parseInt(document.getElementById('scan-limit-select')?.value || '30', 10);
  const scanBtn = document.getElementById('scan-btn');

  if (!urlText) {
    alert('กรุณาวางลิงก์โปรไฟล์ ช่อง เพลย์ลิสต์ หรือลิงก์ที่ต้องการค้นหาก่อน');
    input.focus();
    return;
  }

  const reqSection = sectionOverride || (urlText === lastScanUrl ? currentProfileSection : 'all');

  // Sync Step 1 platform selector with the pasted URL
  const detectedPlat = detectSourcePlatformFromUrl(urlText);
  if (detectedPlat !== selectedSourcePlatform) {
    selectSourcePlatform(detectedPlat, false);
  }

  isScanningUrl = true;
  scanBtn.disabled = true;
  scanBtn.innerHTML = `<span class="inline-block animate-spin mr-1">⟳</span> กำลังดึงหัวข้อ &amp; รายการทั้งหมด...`;

  try {
    const res = await fetch('/api/scan', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        url: urlText,
        limit,
        offset: 0,
        section: reqSection,
        referer: getCustomRefererValue(),
      })
    });
    const data = await res.json();
    if (!res.ok) {
      throw new Error(data.detail || 'ไม่สามารถค้นหาลิงก์นี้ได้');
    }

    lastScanUrl = urlText;
    scannedItems = data.items || [];
    scannedSelectedUrls = new Set();
    scanHasMore = Boolean(data.has_more);

    // Pre-select items when scanning a single video/post or a single post's multi-slide album
    const isSinglePostOrAlbum = scannedItems.length === 1 || (!looksLikeCollectionUrl(urlText) && !data.profile_info && scannedItems.length <= 15);
    if (isSinglePostOrAlbum) {
      scannedItems.forEach(it => scannedSelectedUrls.add(it.url));
    }

    renderScanProfileHeader(data);

    const activePlat = data.platform || detectedPlat || selectedSourcePlatform;
    const platMeta = SOURCE_PLATFORM_META[activePlat] || SOURCE_PLATFORM_META.other;
    const platPill = document.getElementById('scan-platform-pill');
    if (platPill) {
      platPill.textContent = `${platMeta.label}`;
    }

    syncScanControlsForPlatform(activePlat);

    document.getElementById('scan-source-title').textContent = data.source_title || urlText;
    document.getElementById('scan-filter-input').value = '';
    const scanTypeEl = document.getElementById('scan-type-filter');
    const scanSortEl = document.getElementById('scan-sort-select');
    if (scanTypeEl) scanTypeEl.value = 'all';
    if (scanSortEl) scanSortEl.value = 'default';

    const resultsPanel = document.getElementById('scan-results-panel');
    resultsPanel.classList.remove('hidden');

    updateScanMetaBar();
    renderScanItems();

    setTimeout(() => {
      resultsPanel.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
    }, 60);

    showToast(`ดึงหัวข้อสำเร็จ: พบ ${scannedItems.length} รายการ`);
  } catch (err) {
    const msg = formatFetchErrorMessage(err, 'ไม่สามารถค้นหาลิงก์นี้ได้');
    if (msg.toLowerCase().includes('cookies.txt')) {
      const lowerUrl = urlText.toLowerCase();
      let plat = 'global';
      if (lowerUrl.includes('instagram.com')) plat = 'instagram';
      else if (lowerUrl.includes('tiktok.com')) plat = 'tiktok';
      else if (lowerUrl.includes('facebook.com') || lowerUrl.includes('fb.watch')) plat = 'facebook';
      openCookiesModal(plat);
    }
    alert(`ข้อผิดพลาด: ${msg}`);
  } finally {
    isScanningUrl = false;
    scanBtn.disabled = false;
    scanBtn.innerHTML = `<i data-lucide="search" class="w-4 h-4"></i><span>ดึงหัวข้อ &amp; แสดงรายการให้เลือกโหลด</span>`;
    if (window.lucide) lucide.createIcons();
  }
}

async function loadMoreScanned() {
  if (!lastScanUrl) return;
  const limit = parseInt(document.getElementById('scan-limit-select')?.value || '30', 10);
  const loadMoreBtn = document.getElementById('scan-load-more-btn');

  if (loadMoreBtn) {
    loadMoreBtn.disabled = true;
    loadMoreBtn.innerHTML = `<span class="inline-block animate-spin mr-1">⟳</span> กำลังโหลดเพิ่มอีก ${limit} รายการ...`;
  }

  try {
    const res = await fetch('/api/scan', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        url: lastScanUrl,
        limit,
        offset: scannedItems.length,
        section: currentProfileSection || 'all',
        referer: getCustomRefererValue(),
      })
    });
    const data = await res.json();
    if (!res.ok) {
      throw new Error(data.detail || 'ไม่สามารถโหลดรายการเพิ่มเติมได้');
    }

    const existingUrls = new Set(scannedItems.map(it => it.url));
    const newItems = (data.items || []).filter(it => !existingUrls.has(it.url));
    scannedItems = scannedItems.concat(newItems);
    scanHasMore = Boolean(data.has_more) && newItems.length > 0;

    renderScanItems();
    showToast(
      newItems.length > 0
        ? `โหลดเพิ่มอีก ${newItems.length} รายการ (รวม ${scannedItems.length} รายการ)`
        : 'ไม่มีรายการเพิ่มเติมแล้ว'
    );
  } catch (err) {
    alert(`ข้อผิดพลาด: ${formatFetchErrorMessage(err)}`);
  } finally {
    if (loadMoreBtn) {
      loadMoreBtn.disabled = false;
    }
    updateScanMetaBar();
  }
}

function getMediaTypePill(mtype) {
  const t = (mtype || 'video').toLowerCase();
  if (t === 'short') {
    return `<span class="px-1.5 py-0.5 rounded bg-red-500/15 text-red-600 dark:text-red-300 text-[10px] font-semibold">Shorts</span>`;
  }
  if (t === 'reel') {
    return `<span class="px-1.5 py-0.5 rounded bg-pink-500/15 text-pink-700 dark:text-pink-300 text-[10px] font-semibold">Reels</span>`;
  }
  if (t === 'igtv') {
    return `<span class="px-1.5 py-0.5 rounded bg-orange-500/15 text-orange-700 dark:text-orange-300 text-[10px] font-semibold">IGTV</span>`;
  }
  if (t === 'story') {
    return `<span class="px-1.5 py-0.5 rounded bg-cyan-500/15 text-cyan-700 dark:text-cyan-300 text-[10px] font-semibold">Story</span>`;
  }
  if (t === 'highlight') {
    return `<span class="tesla-badge-warning px-1.5 py-0.5 rounded text-[10px] font-semibold">Highlight</span>`;
  }
  if (t === 'avatar') {
    return `<span class="tesla-badge-neutral px-1.5 py-0.5 rounded text-[10px] font-semibold">Profile Pic</span>`;
  }
  if (t.startsWith('album') || t === 'photo') {
    return `<span class="tesla-badge-success px-1.5 py-0.5 rounded text-[10px] font-semibold">${escapeHtml(mtype)}</span>`;
  }
  return `<span class="tesla-badge-accent px-1.5 py-0.5 rounded text-[10px] font-semibold">Video</span>`;
}

function parseDurationSeconds(item) {
  if (typeof item?.duration_sec === 'number' && item.duration_sec > 0) {
    return item.duration_sec;
  }
  const s = (item?.duration_str || '').trim();
  if (!s) return 0;
  const parts = s.split(':').map(n => parseInt(n, 10));
  if (parts.some(Number.isNaN)) return 0;
  return parts.reduce((acc, val) => acc * 60 + val, 0);
}

function getFilteredSortedScannedItems() {
  const query = (document.getElementById('scan-filter-input')?.value || '').trim().toLowerCase();
  const typeFilter = document.getElementById('scan-type-filter')?.value || 'all';
  const sortBy = document.getElementById('scan-sort-select')?.value || 'default';

  let list = scannedItems.filter(it => {
    const mt = (it.media_type || 'video').toLowerCase();
    if (typeFilter === 'video' && !(mt === 'video' || mt === 'igtv')) return false;
    if (typeFilter === 'short' && !(mt === 'short' || mt === 'reel')) return false;
    if (typeFilter === 'igtv' && mt !== 'igtv') return false;
    if (typeFilter === 'photo' && !(mt === 'photo' || mt.startsWith('album') || mt === 'avatar')) return false;
    if (typeFilter === 'story' && mt !== 'story') return false;
    if (typeFilter === 'highlight' && mt !== 'highlight') return false;
    if (typeFilter === 'avatar' && mt !== 'avatar') return false;
    if (query && !(it.title || '').toLowerCase().includes(query)) return false;
    return true;
  });

  const isPhotoKind = (it) => {
    const m = (it.media_type || '').toLowerCase();
    return m === 'photo' || m.startsWith('album') || m === 'avatar' || m === 'story' || m === 'highlight';
  };

  if (sortBy === 'reverse') {
    list = list.slice().reverse();
  } else if (sortBy === 'stories_first') {
    list = list.slice().sort((a, b) => Number((b.media_type || '').toLowerCase() === 'story') - Number((a.media_type || '').toLowerCase() === 'story'));
  } else if (sortBy === 'photos_first') {
    list = list.slice().sort((a, b) => Number(isPhotoKind(b)) - Number(isPhotoKind(a)));
  } else if (sortBy === 'videos_first') {
    list = list.slice().sort((a, b) => Number(isPhotoKind(a)) - Number(isPhotoKind(b)));
  } else if (sortBy === 'duration_desc') {
    list = list.slice().sort((a, b) => parseDurationSeconds(b) - parseDurationSeconds(a));
  } else if (sortBy === 'duration_asc') {
    list = list.slice().sort((a, b) => parseDurationSeconds(a) - parseDurationSeconds(b));
  } else if (sortBy === 'title_asc') {
    list = list.slice().sort((a, b) => (a.title || '').localeCompare(b.title || '', 'th'));
  } else if (sortBy === 'title_desc') {
    list = list.slice().sort((a, b) => (b.title || '').localeCompare(a.title || '', 'th'));
  }

  return list;
}

function renderScanItems() {
  const container = document.getElementById('scan-items-list');
  const visibleItems = getFilteredSortedScannedItems();

  const badge = document.getElementById('scan-count-badge');
  if (badge) {
    if (visibleItems.length !== scannedItems.length) {
      badge.textContent = `แสดง ${visibleItems.length} จาก ${scannedItems.length} รายการ${scanHasMore ? ' (ยังมีเพิ่มอีก)' : ''}`;
    } else {
      badge.textContent = scanHasMore
        ? `แสดง ${scannedItems.length} รายการ (ยังมีเพิ่มอีก)`
        : `พบ ${scannedItems.length} รายการ`;
    }
  }

  if (visibleItems.length === 0) {
    container.innerHTML = `
      <div class="col-span-full p-6 text-center tesla-text-muted text-xs tesla-surface rounded-md">
        ไม่พบรายการที่ตรงกับคำค้นหาหรือตัวกรองที่เลือก
      </div>
    `;
    updateScanSelectionSummary();
    return;
  }

  container.innerHTML = visibleItems.map((it) => {
    const originalIdx = scannedItems.indexOf(it);
    const isChecked = scannedSelectedUrls.has(it.url);
    const mt = (it.media_type || 'video').toLowerCase();
    const isPhotoOrAlbum = mt === 'photo' || mt.startsWith('album') || mt === 'avatar';
    const isStoryOrHighlight = mt === 'story' || mt === 'highlight';

    return `
      <div 
        onclick="toggleScanItem(${originalIdx})" 
        class="p-3.5 rounded-md ${isChecked ? 'tesla-card-selected' : 'tesla-surface'} flex items-start gap-3.5 cursor-pointer transition select-none"
      >
        <input 
          type="checkbox" 
          ${isChecked ? 'checked' : ''} 
          onclick="event.stopPropagation(); toggleScanItem(${originalIdx})"
          class="mt-1 accent-[#3E6AE1] w-4 h-4 shrink-0 cursor-pointer"
        />
        <div 
          onclick="event.stopPropagation(); openPreviewModal(${originalIdx})"
          class="group w-36 h-28 sm:w-44 sm:h-32 rounded bg-black border tesla-divider overflow-hidden shrink-0 flex items-center justify-center relative cursor-pointer"
          title="คลิกเพื่อดูตัวอย่างพรีวิวขนาดใหญ่"
        >
          ${it.thumbnail ? `
            <img src="${escapeHtml(it.thumbnail)}" referrerpolicy="no-referrer" alt="" class="w-full h-full object-cover group-hover:scale-105 transition-transform duration-300" onerror="this.style.display='none'; this.nextElementSibling.style.display='flex';" />
            <div class="hidden w-full h-full items-center justify-center text-slate-500"><i data-lucide="film" class="w-7 h-7"></i></div>
          ` : `
            <div class="flex w-full h-full items-center justify-center text-slate-500"><i data-lucide="film" class="w-7 h-7"></i></div>
          `}
          <div class="absolute inset-0 bg-black/45 opacity-0 group-hover:opacity-100 flex items-center justify-center transition-opacity">
            <div class="w-10 h-10 rounded-full bg-[var(--tesla-accent)] text-white flex items-center justify-center shadow-lg transform group-hover:scale-110 transition-transform">
              <i data-lucide="${isPhotoOrAlbum || isStoryOrHighlight ? 'eye' : 'play'}" class="w-5 h-5"></i>
            </div>
          </div>
          ${it.duration_str ? `<span class="absolute bottom-1.5 right-1.5 px-2 py-0.5 rounded bg-black/80 text-white text-[11px] font-mono shadow">${escapeHtml(it.duration_str)}</span>` : ''}
        </div>
        <div class="min-w-0 flex-1 space-y-2">
          <div class="text-xs sm:text-sm font-semibold tesla-text line-clamp-2 leading-snug" title="${escapeHtml(it.title)}">
            ${escapeHtml(it.title)}
          </div>
          <div class="flex flex-wrap items-center gap-1.5">
            ${getMediaTypePill(it.media_type)}
            ${it.resolution ? `<span class="tesla-badge-neutral px-1.5 py-0.5 rounded text-[10px] font-mono">${escapeHtml(it.resolution)}</span>` : ''}
            <button
              type="button"
              onclick="event.stopPropagation(); openPreviewModal(${originalIdx})"
              class="tesla-btn-secondary px-2 py-1 text-[10px] flex items-center gap-1 cursor-pointer"
            >
              <i data-lucide="eye" class="w-3 h-3"></i> ดูตัวอย่าง
            </button>
            ${mt.startsWith('album') && it.platform === 'instagram' ? `
              <button
                type="button"
                onclick="event.stopPropagation(); expandInstagramAlbum(${originalIdx})"
                class="tesla-btn-secondary px-2 py-1 text-[10px] flex items-center gap-1 cursor-pointer"
                title="แตกดูรูปและคลิปทั้งหมดในอัลบั้มนี้"
              >
                <i data-lucide="layers" class="w-3 h-3 text-pink-500"></i> ดูสไลด์ในอัลบั้ม
              </button>
            ` : ''}
            ${isPhotoOrAlbum || isStoryOrHighlight ? `
              <button
                type="button"
                onclick="event.stopPropagation(); downloadSingleScanItem(${originalIdx}, '${mt === 'story' && it.preview_kind === 'video' ? 'video' : 'photo'}')"
                class="px-2.5 py-1 rounded bg-[var(--tesla-accent)] hover:bg-[var(--tesla-accent-hover)] text-white text-[10px] font-semibold flex items-center gap-1 transition cursor-pointer"
              >
                <i data-lucide="download" class="w-3 h-3"></i> ${mt === 'avatar' ? 'โหลดรูปโปรไฟล์' : (mt === 'story' ? 'โหลดสตอรี่' : (isStoryOrHighlight ? 'โหลดรายการนี้' : 'โหลดรูปภาพนี้'))}
              </button>
              ${mt === 'story' && it.preview_kind === 'video' ? `
                <button
                  type="button"
                  onclick="event.stopPropagation(); downloadSingleScanItem(${originalIdx}, 'audio')"
                  class="tesla-btn-secondary px-2 py-1 text-[10px] flex items-center gap-1 cursor-pointer"
                >
                  <i data-lucide="music" class="w-3 h-3 text-pink-500"></i> MP3
                </button>
              ` : ''}
            ` : `
              <button
                type="button"
                onclick="event.stopPropagation(); downloadSingleScanItem(${originalIdx}, 'video')"
                class="px-2.5 py-1 rounded bg-[var(--tesla-accent)] hover:bg-[var(--tesla-accent-hover)] text-white text-[10px] font-semibold flex items-center gap-1 transition cursor-pointer"
              >
                <i data-lucide="download" class="w-3 h-3"></i> โหลด MP4
              </button>
              <button
                type="button"
                onclick="event.stopPropagation(); downloadSingleScanItem(${originalIdx}, 'audio')"
                class="tesla-btn-secondary px-2 py-1 text-[10px] flex items-center gap-1 cursor-pointer"
              >
                <i data-lucide="music" class="w-3 h-3 text-pink-500"></i> MP3
              </button>
            `}
          </div>
        </div>
      </div>
    `;
  }).join('');

  updateScanSelectionSummary();
  if (window.lucide) lucide.createIcons();
}

function toggleScanItem(idx) {
  const item = scannedItems[idx];
  if (!item) return;
  if (scannedSelectedUrls.has(item.url)) {
    scannedSelectedUrls.delete(item.url);
  } else {
    scannedSelectedUrls.add(item.url);
  }
  renderScanItems();
}

function selectAllScanned(selectAll) {
  const targets = getFilteredSortedScannedItems();

  targets.forEach(it => {
    if (selectAll) scannedSelectedUrls.add(it.url);
    else scannedSelectedUrls.delete(it.url);
  });
  renderScanItems();
}

function updateScanSelectionSummary() {
  const count = scannedSelectedUrls.size;
  const label = document.getElementById('scan-selected-count');
  const btnVideo = document.getElementById('download-selected-btn');
  const btnAudio = document.getElementById('download-selected-audio-btn');
  const btnPhoto = document.getElementById('download-selected-photo-btn');
  const platCfg = (PLATFORM_SCAN_UI[currentScanPlatform] || PLATFORM_SCAN_UI.other).buttons;

  const hasPhotoInItems = scannedItems.some(it => {
    const m = (it.media_type || '').toLowerCase();
    return m === 'photo' || m.startsWith('album') || m === 'avatar' || m === 'story' || m === 'highlight';
  });

  if (label) label.textContent = `เลือกแล้ว ${count} รายการ`;
  if (btnVideo) {
    btnVideo.disabled = count === 0;
    btnVideo.classList.toggle('hidden', !platCfg.video.show);
    btnVideo.innerHTML = `<i data-lucide="video" class="w-4 h-4"></i><span>${escapeHtml(platCfg.video.label)} (${count})</span>`;
  }
  if (btnAudio) {
    btnAudio.disabled = count === 0;
    btnAudio.classList.toggle('hidden', !platCfg.audio.show);
    btnAudio.innerHTML = `<i data-lucide="music" class="w-4 h-4"></i><span>${escapeHtml(platCfg.audio.label)}</span>`;
  }
  if (btnPhoto) {
    const showPhoto = platCfg.photo.show || hasPhotoInItems;
    btnPhoto.disabled = count === 0;
    btnPhoto.classList.toggle('hidden', !showPhoto);
    btnPhoto.innerHTML = `<i data-lucide="image" class="w-4 h-4"></i><span>${escapeHtml(platCfg.photo.label)}</span>`;
  }
}

function closeScanResults() {
  scannedItems = [];
  scannedSelectedUrls = new Set();
  lastScanUrl = '';
  scanHasMore = false;
  currentProfileInfo = null;
  currentProfileSection = 'all';
  document.getElementById('scan-profile-card')?.classList.add('hidden');
  document.getElementById('scan-cookies-notice')?.classList.add('hidden');
  document.getElementById('scan-load-more-bar')?.classList.add('hidden');
  document.getElementById('scan-results-panel').classList.add('hidden');
}

async function expandInstagramAlbum(idx) {
  const item = scannedItems[idx];
  if (!item || !item.url) return;
  const input = document.getElementById('url-input');
  if (input) input.value = item.url;
  showToast('กำลังแตกดูทุกรูป/คลิปในอัลบั้ม...');
  await scanProfileUrl();
}

async function downloadSingleScanItem(idx, modeOverride = null) {
  const item = scannedItems[idx];
  if (!item) return;
  const mt = (item.media_type || 'video').toLowerCase();
  const effectiveMode = modeOverride || ((mt === 'photo' || mt.startsWith('album') || mt === 'avatar' || mt === 'story' || mt === 'highlight') ? 'photo' : selectedMode);
  const customNameInput = document.getElementById('custom-name-input');
  let customTitle = customNameInput ? (customNameInput.value.trim() || null) : null;
  if (!customTitle && mt === 'avatar' && currentProfileInfo?.username) {
    customTitle = `${currentProfileInfo.username}_profile`;
  }

  try {
    const res = await fetch('/api/download', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        urls: item.url,
        mode: effectiveMode,
        quality: selectedVideoQuality,
        custom_title: customTitle,
        referer: getCustomRefererValue() || item.referer || null,
      })
    });
    const result = await res.json();
    if (!res.ok) {
      throw new Error(result.detail || 'ไม่สามารถเพิ่มคิวดาวน์โหลดได้');
    }
    await fetchTasks();
    showToast(`เพิ่มเข้าคิวดาวน์โหลดแล้ว: ${item.title.slice(0, 45)}`);
    document.getElementById('queue-section').scrollIntoView({ behavior: 'smooth', block: 'nearest' });
  } catch (err) {
    alert(`ข้อผิดพลาด: ${formatFetchErrorMessage(err)}`);
  }
}

async function downloadSelectedScanned(modeOverride = null) {
  if (scannedSelectedUrls.size === 0) return;

  const btn = document.getElementById('download-selected-btn');
  const urlsList = Array.from(scannedSelectedUrls);
  const customNameInput = document.getElementById('custom-name-input');
  const customTitle = (urlsList.length === 1 && customNameInput) ? (customNameInput.value.trim() || null) : null;

  // Auto-detect if all selected items are photos/albums when no explicit modeOverride was clicked
  let effectiveMode = modeOverride || selectedMode;
  if (!modeOverride) {
    const selectedObjs = scannedItems.filter(it => scannedSelectedUrls.has(it.url));
    if (selectedObjs.length > 0 && selectedObjs.every(it => {
      const m = (it.media_type || '').toLowerCase();
      return m === 'photo' || m.startsWith('album') || m === 'avatar' || m === 'story' || m === 'highlight';
    })) {
      effectiveMode = 'photo';
    }
  }

  if (btn) {
    btn.disabled = true;
    btn.innerHTML = `<span class="inline-block animate-spin mr-1">⟳</span> กำลังส่งเข้าคิว...`;
  }

  try {
    const firstRef = scannedItems.find(it => scannedSelectedUrls.has(it.url) && it.referer)?.referer || null;
    const res = await fetch('/api/download', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        urls: urlsList.join('\n'),
        mode: effectiveMode,
        quality: selectedVideoQuality,
        custom_title: customTitle,
        referer: getCustomRefererValue() || firstRef,
      })
    });
    const result = await res.json();
    if (!res.ok) {
      throw new Error(result.detail || 'ไม่สามารถเพิ่มคิวดาวน์โหลดได้');
    }

    scannedSelectedUrls.clear();
    renderScanItems();
    await fetchTasks();
    showToast(result.message || `เพิ่มคิวดาวน์โหลดเรียบร้อยแล้ว ${urlsList.length} รายการ`);
    document.getElementById('queue-section').scrollIntoView({ behavior: 'smooth', block: 'nearest' });
  } catch (err) {
    alert(`ข้อผิดพลาด: ${formatFetchErrorMessage(err)}`);
  } finally {
    updateScanSelectionSummary();
    if (window.lucide) lucide.createIcons();
  }
}

// ============================================================
// Media Preview Modal Functions
// ============================================================

function resetPreviewStage() {
  const videoEl = document.getElementById('preview-video-player');
  const audioEl = document.getElementById('preview-audio-sync');
  const embedEl = document.getElementById('preview-embed-player');
  const imgStage = document.getElementById('preview-image-stage');
  const loadingEl = document.getElementById('preview-loading');
  const soundBanner = document.getElementById('preview-sound-banner');

  if (videoEl) {
    videoEl.onplay = null;
    videoEl.onpause = null;
    videoEl.onseeking = null;
    videoEl.onseeked = null;
    videoEl.onratechange = null;
    videoEl.onvolumechange = null;
    videoEl.onended = null;
    videoEl.onerror = null;
    videoEl.pause();
    videoEl.muted = false;
    videoEl.removeAttribute('src');
    videoEl.load();
    videoEl.classList.add('hidden');
  }
  if (audioEl) {
    audioEl.pause();
    audioEl.muted = false;
    audioEl.removeAttribute('src');
    audioEl.load();
  }
  if (embedEl) {
    embedEl.src = '';
    embedEl.classList.add('hidden');
  }
  if (imgStage) imgStage.classList.add('hidden');
  if (loadingEl) loadingEl.classList.add('hidden');
  if (soundBanner) soundBanner.classList.add('hidden');
}

function enablePreviewSoundOrPlay() {
  const videoEl = document.getElementById('preview-video-player');
  const audioEl = document.getElementById('preview-audio-sync');
  const soundBanner = document.getElementById('preview-sound-banner');
  if (!videoEl) return;

  videoEl.muted = false;
  if (videoEl.volume === 0) videoEl.volume = 1;
  if (audioEl && audioEl.getAttribute('src')) {
    audioEl.muted = false;
    audioEl.volume = videoEl.volume;
    if (Math.abs((audioEl.currentTime || 0) - (videoEl.currentTime || 0)) > 0.25) {
      audioEl.currentTime = videoEl.currentTime || 0;
    }
    audioEl.play().catch(() => {});
  }
  if (videoEl.paused) {
    videoEl.play().catch(() => {});
  }
  if (soundBanner) soundBanner.classList.add('hidden');
}

function updatePreviewSelectButton() {
  const btn = document.getElementById('preview-toggle-select-btn');
  const item = previewState.item;
  if (!btn || !item) return;

  const isSelected = scannedSelectedUrls.has(item.url);
  if (isSelected) {
    btn.className = 'tesla-pill-active px-3.5 py-2 text-xs transition cursor-pointer';
    btn.textContent = '✓ เลือกไว้แล้ว (คลิกเพื่อเอาออก)';
  } else {
    btn.className = 'tesla-btn-secondary px-3.5 py-2 text-xs cursor-pointer';
    btn.textContent = '+ เลือกรายการนี้ไว้โหลด';
  }
}

function renderPreviewImageSlide() {
  const imgEl = document.getElementById('preview-image-el');
  const prevBtn = document.getElementById('preview-img-prev');
  const nextBtn = document.getElementById('preview-img-next');
  const counterEl = document.getElementById('preview-img-counter');
  const imgs = previewState.images || [];

  if (!imgs.length || !imgEl) return;
  const idx = Math.max(0, Math.min(imgs.length - 1, previewState.imageIdx));
  previewState.imageIdx = idx;
  imgEl.src = imgs[idx];

  const multi = imgs.length > 1;
  prevBtn?.classList.toggle('hidden', !multi);
  nextBtn?.classList.toggle('hidden', !multi);
  counterEl?.classList.toggle('hidden', !multi);
  if (counterEl && multi) {
    counterEl.textContent = `${idx + 1} / ${imgs.length}`;
  }
}

function stepPreviewImage(delta) {
  const total = previewState.images.length;
  if (total <= 1) return;
  previewState.imageIdx = (previewState.imageIdx + delta + total) % total;
  renderPreviewImageSlide();
}

function applyPreviewData(data) {
  const loadingEl = document.getElementById('preview-loading');
  const videoEl = document.getElementById('preview-video-player');
  const embedEl = document.getElementById('preview-embed-player');
  const imgStage = document.getElementById('preview-image-stage');
  const titleEl = document.getElementById('preview-title');
  const metaRow = document.getElementById('preview-meta-row');
  const descEl = document.getElementById('preview-description');

  loadingEl?.classList.add('hidden');
  if (titleEl && data.title) titleEl.textContent = data.title;

  const metaParts = [];
  if (data.uploader) metaParts.push(`<span>👤 ${escapeHtml(data.uploader)}</span>`);
  if (data.duration_str) metaParts.push(`<span>⏱ ${escapeHtml(data.duration_str)}</span>`);
  if (data.max_quality_label) metaParts.push(`<span class="text-[var(--tesla-accent)] font-medium">✨ สูงสุด ${escapeHtml(data.max_quality_label)}</span>`);
  if (data.resolution) metaParts.push(`<span>📐 ${escapeHtml(data.resolution)}</span>`);
  if (data.filesize_str) metaParts.push(`<span>💾 ประมาณ ${escapeHtml(data.filesize_str)}</span>`);
  if (data.upload_date) metaParts.push(`<span>📅 ${escapeHtml(data.upload_date)}</span>`);
  if (metaRow) metaRow.innerHTML = metaParts.join('<span class="tesla-text-muted">&bull;</span>') || '<span>พร้อมดาวน์โหลด</span>';

  if (descEl) {
    if (data.description) {
      descEl.textContent = data.description;
      descEl.classList.remove('hidden');
    } else {
      descEl.classList.add('hidden');
    }
  }

  const audioEl = document.getElementById('preview-audio-sync');
  const soundBanner = document.getElementById('preview-sound-banner');

  const fallbackToThumbOrEmbed = () => {
    videoEl?.classList.add('hidden');
    soundBanner?.classList.add('hidden');
    if (audioEl) {
      audioEl.pause();
      audioEl.removeAttribute('src');
      audioEl.load();
    }
    if (data.embed_url && embedEl) {
      const sep = data.embed_url.includes('?') ? '&' : '?';
      embedEl.src = `${data.embed_url}${sep}autoplay=1`;
      embedEl.classList.remove('hidden');
      return;
    }
    const imgs = (data.preview_images && data.preview_images.length)
      ? data.preview_images
      : (data.thumbnail_url ? [data.thumbnail_url] : []);
    if (imgs.length && imgStage) {
      previewState.images = imgs;
      previewState.imageIdx = 0;
      renderPreviewImageSlide();
      imgStage.classList.remove('hidden');
    }
  };

  if (data.preview_video_url && videoEl) {
    videoEl.onerror = () => {
      // Fallback cleanly to YouTube embed or high-res thumbnail if codec/stream playback fails
      fallbackToThumbOrEmbed();
    };
    videoEl.muted = false;
    videoEl.volume = 1;
    videoEl.poster = data.thumbnail_url || '';
    videoEl.src = data.preview_video_url;
    videoEl.classList.remove('hidden');

    if (data.preview_audio_url && audioEl) {
      audioEl.src = data.preview_audio_url;
      audioEl.muted = false;
      audioEl.volume = videoEl.volume;

      videoEl.onplay = () => {
        if (Math.abs((audioEl.currentTime || 0) - (videoEl.currentTime || 0)) > 0.25) {
          audioEl.currentTime = videoEl.currentTime || 0;
        }
        audioEl.play().catch(() => {});
      };
      videoEl.onpause = () => audioEl.pause();
      videoEl.onended = () => audioEl.pause();
      videoEl.onseeking = () => {
        audioEl.currentTime = videoEl.currentTime || 0;
      };
      videoEl.onseeked = () => {
        audioEl.currentTime = videoEl.currentTime || 0;
      };
      videoEl.onratechange = () => {
        audioEl.playbackRate = videoEl.playbackRate;
      };
      videoEl.onvolumechange = () => {
        audioEl.muted = videoEl.muted;
        audioEl.volume = videoEl.volume;
        if (!videoEl.muted && soundBanner) soundBanner.classList.add('hidden');
      };
    } else {
      videoEl.onvolumechange = () => {
        if (!videoEl.muted && soundBanner) soundBanner.classList.add('hidden');
      };
    }

    // Attempt unmuted playback first; if browser blocks autoplay with sound, play muted + show sound button
    videoEl.play().then(() => {
      if (soundBanner) soundBanner.classList.add('hidden');
    }).catch(() => {
      videoEl.muted = true;
      if (audioEl && data.preview_audio_url) audioEl.muted = true;
      videoEl.play().then(() => {
        if (soundBanner) {
          soundBanner.innerHTML = `<i data-lucide="volume-2" class="w-4 h-4"></i><span>🔇 คลิกเปิดเสียง</span>`;
          soundBanner.classList.remove('hidden');
          if (window.lucide) lucide.createIcons();
        }
        const unmuteOnTap = () => {
          videoEl.removeEventListener('click', unmuteOnTap);
          if (videoEl.muted) enablePreviewSoundOrPlay();
        };
        videoEl.addEventListener('click', unmuteOnTap, { once: true });
      }).catch(() => {
        videoEl.muted = false;
        if (audioEl && data.preview_audio_url) audioEl.muted = false;
        if (soundBanner) {
          soundBanner.innerHTML = `<i data-lucide="play" class="w-4 h-4"></i><span>▶ คลิกเล่นพรีวิวพร้อมเสียง</span>`;
          soundBanner.classList.remove('hidden');
          if (window.lucide) lucide.createIcons();
        }
      });
    });
  } else if (data.embed_url && embedEl) {
    const sep = data.embed_url.includes('?') ? '&' : '?';
    embedEl.src = `${data.embed_url}${sep}autoplay=1`;
    embedEl.classList.remove('hidden');
  } else {
    fallbackToThumbOrEmbed();
  }
}

async function openPreviewModal(idx) {
  const item = scannedItems[idx];
  if (!item) return;

  previewState.idx = idx;
  previewState.item = item;
  previewState.images = item.thumbnail ? [item.thumbnail] : [];
  previewState.imageIdx = 0;

  resetPreviewStage();

  const modal = document.getElementById('media-preview-modal');
  document.getElementById('preview-title').textContent = item.title || item.url;
  document.getElementById('preview-badges').innerHTML = `${getPlatformBadge(item.platform)} ${getMediaTypePill(item.media_type)}`;
  document.getElementById('preview-external-link').href = item.url;
  document.getElementById('preview-meta-row').innerHTML = item.duration_str ? `<span>⏱ ${escapeHtml(item.duration_str)}</span>` : '';
  document.getElementById('preview-description').classList.add('hidden');

  const orderedList = getFilteredSortedScannedItems();
  const listPos = orderedList.indexOf(item);
  const prevItemBtn = document.getElementById('preview-prev-item-btn');
  const nextItemBtn = document.getElementById('preview-next-item-btn');
  if (listPos !== -1) {
    if (prevItemBtn) prevItemBtn.disabled = listPos <= 0;
    if (nextItemBtn) nextItemBtn.disabled = listPos >= orderedList.length - 1;
  } else {
    if (prevItemBtn) prevItemBtn.disabled = idx <= 0;
    if (nextItemBtn) nextItemBtn.disabled = idx >= scannedItems.length - 1;
  }

  const previewModeSelect = document.getElementById('preview-mode-select');
  if (previewModeSelect) {
    const photoOpt = previewModeSelect.querySelector('option[value="photo"]');
    const isYt = (item.platform || '').toLowerCase() === 'youtube';
    if (photoOpt) photoOpt.hidden = isYt;
    const mtCur = (item.media_type || '').toLowerCase();
    const isPhotoLike = !isYt && (mtCur === 'photo' || mtCur.startsWith('album') || mtCur === 'avatar' || mtCur === 'story' || mtCur === 'highlight');
    previewModeSelect.value = isPhotoLike ? 'photo' : (selectedMode === 'photo' && isYt ? 'video' : selectedMode);
  }

  updatePreviewSelectButton();

  // Synchronous fast-path: if cached OR already pre-extracted on scanned item (e.g. IG Reels/Stories/Highlights/Albums/Avatar),
  // apply BEFORE any await so Chromium keeps full user activation and unmuted audio plays automatically!
  if (previewCache.has(item.url)) {
    const cached = previewCache.get(item.url);
    resetPreviewStage();
    modal.classList.remove('hidden');
    applyPreviewData(cached);
    if (window.lucide) lucide.createIcons();
    return;
  }

  const hasInstantVideo = Boolean(item.preview_video_url);
  const mtLower = (item.media_type || '').toLowerCase();
  const hasInstantImages = Array.isArray(item.preview_images) && item.preview_images.length > 0 && (
    mtLower === 'avatar' || mtLower === 'story' || mtLower === 'highlight' || mtLower.startsWith('album') || mtLower === 'photo'
  );

  if (hasInstantVideo || hasInstantImages) {
    const instantData = {
      url: item.url,
      platform: item.platform,
      media_type: item.media_type,
      preview_kind: hasInstantVideo ? 'video' : 'images',
      title: item.title || item.url,
      uploader: item.uploader || '',
      duration_str: item.duration_str || '',
      upload_date: '',
      view_count: null,
      resolution: '',
      max_quality_label: hasInstantVideo ? 'HD พร้อมเสียง' : '',
      filesize_str: '',
      description: '',
      thumbnail_url: item.thumbnail || '',
      preview_video_url: item.preview_video_url || '',
      preview_audio_url: item.preview_audio_url || '',
      embed_url: '',
      preview_images: item.preview_images || (item.thumbnail ? [item.thumbnail] : []),
    };
    previewCache.set(item.url, instantData);
    resetPreviewStage();
    modal.classList.remove('hidden');
    applyPreviewData(instantData);
    if (window.lucide) lucide.createIcons();
    return;
  }

  // Show initial thumbnail while rich preview loads
  const imgStage = document.getElementById('preview-image-stage');
  if (item.thumbnail && imgStage) {
    renderPreviewImageSlide();
    imgStage.classList.remove('hidden');
  }
  document.getElementById('preview-loading')?.classList.remove('hidden');

  modal.classList.remove('hidden');
  if (window.lucide) lucide.createIcons();

  try {
    const res = await fetch('/api/preview', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ url: item.url })
    });
    const data = await res.json();
    // Guard against user having navigated or closed while awaiting response
    if (previewState.item?.url !== item.url || modal.classList.contains('hidden')) return;

    if (!res.ok) {
      throw new Error(data.detail || 'ไม่สามารถโหลดพรีวิวได้');
    }

    previewCache.set(item.url, data);
    resetPreviewStage();
    applyPreviewData(data);
  } catch (err) {
    if (previewState.item?.url !== item.url || modal.classList.contains('hidden')) return;
    document.getElementById('preview-loading')?.classList.add('hidden');
    document.getElementById('preview-meta-row').innerHTML =
      `<span class="text-amber-400">⚠ แสดงภาพปกเบื้องต้น (${escapeHtml(err.message)})</span>`;
  }
}

function stepPreviewItem(delta) {
  const orderedList = getFilteredSortedScannedItems();
  const listPos = previewState.item ? orderedList.indexOf(previewState.item) : -1;
  if (listPos !== -1) {
    const nextOrderedPos = listPos + delta;
    if (nextOrderedPos >= 0 && nextOrderedPos < orderedList.length) {
      const targetIdx = scannedItems.indexOf(orderedList[nextOrderedPos]);
      if (targetIdx !== -1) openPreviewModal(targetIdx);
    }
    return;
  }
  const nextIdx = previewState.idx + delta;
  if (nextIdx >= 0 && nextIdx < scannedItems.length) {
    openPreviewModal(nextIdx);
  }
}

function togglePreviewItemSelection() {
  if (!previewState.item) return;
  const u = previewState.item.url;
  if (scannedSelectedUrls.has(u)) {
    scannedSelectedUrls.delete(u);
  } else {
    scannedSelectedUrls.add(u);
  }
  updatePreviewSelectButton();
  renderScanItems();
}

async function quickDownloadPreviewItem() {
  if (!previewState.item) return;
  const targetUrl = previewState.item.url;
  const customNameInput = document.getElementById('custom-name-input');
  const customTitle = customNameInput ? (customNameInput.value.trim() || null) : null;
  const modeToUse = document.getElementById('preview-mode-select')?.value || selectedMode;
  const btn = document.getElementById('preview-quick-download-btn');
  if (btn) {
    btn.disabled = true;
    btn.innerHTML = `<span class="inline-block animate-spin mr-1">⟳</span> กำลังส่งเข้าคิว...`;
  }

  try {
    const res = await fetch('/api/download', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        urls: targetUrl,
        mode: modeToUse,
        custom_title: customTitle,
      })
    });
    const result = await res.json();
    if (!res.ok) throw new Error(result.detail || 'ไม่สามารถเริ่มดาวน์โหลดได้');

    closePreviewModal();
    await fetchTasks();
    showToast(result.message || 'ส่งรายการเข้าคิวดาวน์โหลดแล้ว');
    document.getElementById('queue-section').scrollIntoView({ behavior: 'smooth', block: 'nearest' });
  } catch (err) {
    alert(`ข้อผิดพลาด: ${formatFetchErrorMessage(err)}`);
  } finally {
    if (btn) {
      btn.disabled = false;
      btn.innerHTML = `<i data-lucide="download" class="w-3.5 h-3.5"></i> ดาวน์โหลดรายการนี้`;
      if (window.lucide) lucide.createIcons();
    }
  }
}

function closePreviewModal() {
  resetPreviewStage();
  previewState.idx = -1;
  previewState.item = null;
  document.getElementById('media-preview-modal')?.classList.add('hidden');
}
