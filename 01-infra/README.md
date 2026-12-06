# 01-infra — Core Infrastructure & System Tuning

โครงสร้างพื้นฐานหลักของเครื่อง Raspberry Pi 4 (ARM64) และการปรับจูนระบบเพื่อรัน 24/7 อย่างเสถียรและถนอม microSD Card

## ไฟล์ในโมดูลนี้
- `scripts/01-sd-card-tune.sh` — สร้าง `/mnt/orbit-data`, ปิด Swap, ติดตั้ง `log2ram`, ตั้งค่า Docker log rotation (`10m` x `3`)
- `scripts/02-install-tailscale-casaos.sh` — ติดตั้ง Docker, Tailscale (Subnet Router / Exit Node) และ CasaOS
- `scripts/03-migrate-to-ssd.sh` — ย้ายข้อมูล `/mnt/orbit-data` จาก microSD ไปยัง External USB 3.0 SSD พร้อมตรวจสอบ UASP และเปิด `fstrim.timer`
- `docker-compose.yml` — รัน `cloudflared` (Cloudflare Tunnel) และ `portainer` (ARM64, จำกัด RAM, log rotation)

## วิธีเริ่มต้นใช้งานบน Raspberry Pi 4
```bash
sudo bash scripts/01-sd-card-tune.sh
sudo reboot

sudo bash scripts/02-install-tailscale-casaos.sh
cp .env.example .env && nano .env
docker compose up -d
```
