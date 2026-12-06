# 02-automation — Workflow Automation & Document Engine

ศูนย์กลางระบบอัตโนมัติ (Orchestrator) สำหรับตั้งเวลาทำงาน รับ Webhook ควบคุมระบบผ่านแชตบอต และสำรองข้อมูลอัตโนมัติ

## ไฟล์ในโมดูลนี้
- `docker-compose.yml` — รัน `n8n` (24/7, `mem_limit: 512m`, auto-prune 72 ชม. / 300 รายการ, `tmpfs /tmp`) และ `gotenberg` (โปรไฟล์ `pdf` เปิดเฉพาะตอนใช้งาน, `mem_limit: 512m`)
- `.env.example` — ตัวอย่างตัวแปรสภาพแวดล้อมสำหรับ n8n
- `workflows/pos-daily-backup.json` — เทมเพลต Workflow สำรองฐานข้อมูล POS ทุกวัน 02:00 น. พร้อมแจ้งเตือน Telegram

## วิธีใช้งาน
```bash
cp .env.example .env && nano .env

# รันเฉพาะ n8n (24/7)
docker compose up -d

# เปิด Gotenberg เฉพาะเมื่อต้องการสร้าง PDF
docker compose --profile pdf up -d gotenberg
# ปิดเมื่อใช้งานเสร็จเพื่อประหยัด RAM
docker compose stop gotenberg
```
