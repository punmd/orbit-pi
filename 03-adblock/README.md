# 03-adblock — Custom Ad Blocker & Local DNS Sinkhole

ระบบบล็อกโฆษณาแบบ Self-Hosted ที่เขียนด้วย Go (Pure Stdlib ไม่พึ่งพาไลบรารีภายนอก) รันใน Docker บน ARM64 ใช้ RAM ต่ำและไม่เขียนลง SD Card

## โครงสร้าง
- `cmd/sinkhole/main.go` — เซิร์ฟเวอร์ DNS Sinkhole + HTTP Admin API (`:8053` -> `/health`, `/stats`, `/reload`) โหลด Filter List เข้า RAM อัตโนมัติทุก 24 ชม.
- `internal/abp/parser.go` — Shared ABP Parser รองรับ `||domain^`, `@@||allow^`, และ Hosts format
- `internal/dns/server.go` — Pure-Go UDP DNS Server + Upstream Forwarder
- `lists/custom-rules.txt` — กฎบล็อกและ Whitelist ส่วนตัว
- `extension/` + `scripts/abp_to_dnr.py` — ส่วนขยายเบราว์เซอร์ Manifest V3 (ทางเลือกเสริม) พร้อมสคริปต์แปลง ABP -> `rules.json`

## วิธีรัน
```bash
docker compose up -d --build
curl http://localhost:8053/stats
```
จากนั้นตั้งค่า **Tailscale Admin Console -> DNS -> Global Nameservers** ชี้มาที่ Tailscale IP ของ Raspberry Pi 4
