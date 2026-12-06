# 07-trading-bot — 24/7 Gold Trading Bot (`XAUUSD`)

บอตเทรดทองคำ 24/7 รับสัญญาณผ่าน Webhook (TradingView / n8n) พร้อมระบบ Risk Management และ Trade Journal ใน SQLite

## ฟีเจอร์หลัก
- **Safety-First Default:** เริ่มต้นในโหมด `PAPER` (จำลองการเทรดและบันทึกใน SQLite) ก่อนสลับเป็น `LIVE`
- **Risk Guards (`app/risk.py`):** ตรวจสอบ Lot สูงสุด, จำนวนออเดอร์ต่อวัน, ขาดทุนสูงสุดต่อวัน และความถูกต้องของ SL/TP
- **Webhook Receiver (`POST /webhook/signal`):** ป้องกันด้วย `WEBHOOK_SECRET` และแจ้งเตือนผ่าน `ALERT_WEBHOOK_URL` (เช่น n8n -> Telegram/LINE)

## วิธีรัน
```bash
cp .env.example .env && nano .env
docker compose up -d --build
```
