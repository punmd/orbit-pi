# 03-adblock — Custom Ad Blocker (Go DNS Sinkhole + Shared ABP + MV3 Extension)

ระบบบล็อกโฆษณาแบบ Self-Hosted รองรับ **Adblock Plus (ABP) Syntax** (EasyList, Thai Adblock List) ทั้งระดับเครือข่ายและระดับเบราว์เซอร์

## โครงสร้าง
- `cmd/sinkhole/main.go` — Go Local DNS Sinkhole + HTTP Admin API (`:8053` -> `/health`, `/stats`, `/reload`, `POST /whitelist` สำหรับ Telegram Bot/n8n) โหลด Filter List เข้า RAM อัตโนมัติ
- `internal/abp/parser.go` — Shared ABP Parser (Go) รองรับ `||domain^`, `@@||allow^`, `AllowDomain()` และ Hosts format
- `internal/dns/server.go` — Pure-Go UDP DNS Server + Upstream Forwarder
- `extension/` — Browser Extension (Manifest V3) พร้อม `background.js`, `popup.html`, `popup.js` เปิด-ปิดและยกเว้นโดเมนรายเว็บได้ทันที
- `scripts/abp_to_dnr.py` — Shared ABP Parser (Python) แปลงรายการกฎในเครื่องหรือ URL (EasyList / Thai Adblock List) เป็น `extension/rules.json`

## วิธีทดสอบ MV3 Extension บน Chrome / Edge (Windows PC)
1. (ตัวเลือก) อัปเดตกฎล่าสุด:
   ```powershell
   cd 03-adblock
   python scripts/abp_to_dnr.py lists/custom-rules.txt
   ```
2. เปิด `chrome://extensions` (หรือ `edge://extensions`) -> เปิด **Developer mode** -> กด **Load unpacked** -> เลือกโฟลเดอร์ `03-adblock/extension`
