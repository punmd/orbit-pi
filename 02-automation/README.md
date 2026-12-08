# 02-automation — Workflow Automation & Document Engine

ศูนย์กลางระบบอัตโนมัติ (Orchestrator) สำหรับตั้งเวลาทำงาน รับ Webhook ควบคุมระบบผ่านแชตบอต และสำรองข้อมูลอัตโนมัติ

## ไฟล์ในโมดูลนี้
- `docker-compose.yml` — รัน `n8n` (24/7, `mem_limit: 512m`, auto-prune 72 ชม. / 300 รายการ, `tmpfs /tmp`, `host.docker.internal:host-gateway`) และ `gotenberg` (โปรไฟล์ `pdf` เปิดเฉพาะตอนใช้งาน, `mem_limit: 512m`)
- `.env.example` — ตัวอย่างตัวแปรสภาพแวดล้อมสำหรับ n8n + Telegram Bot (`TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`, `ADBLOCK_ADMIN_KEY`)
- `workflows/01-morning-briefing-telegram.json` — ส่งสรุปข่าวเช้า (`06:35 น.`) จาก Morning Briefing เข้า Telegram
- `workflows/02-health-watchdog-telegram.json` — เช็กสถานะทุกเซอร์วิส + อุณหภูมิ CPU / RAM / microSD ทุก 15 นาที แล้วแจ้งเตือนเมื่อผิดปกติ
- `workflows/pos-daily-backup.json` — สำรองข้อมูล POS Supabase และส่งยอดขายรายวันเข้า Telegram (`02:20 น.`)
- `workflows/04-gold-bot-webhook-alert.json` — รับ Webhook จากบอทเทรดทอง / TradingView แล้วแจ้งเตือนเข้า Telegram
- `workflows/multi-agent-chat-bot.json` — รับคำสั่งแชตส่งต่อ AI Multi-Agent Hub และรองรับ `/whitelist <domain>` สำหรับ Ad Blocker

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
