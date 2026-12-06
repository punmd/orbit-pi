# 06-pos — Self-Hosted Point of Sale (POS)

ระบบขายหน้าร้าน Offline-First พัฒนาด้วย FastAPI + SQLite (WAL mode) พร้อมระบบสำรองข้อมูลออนไลน์แบบไม่ทำลายไฟล์ฐานข้อมูล

## ฟีเจอร์
- หน้าจอ POS Dark Mode (`http://<PI_IP>:8060`) รองรับเงินสดและพร้อมเพย์ พร้อมคำนวณเงินทอนและตัดสต็อกอัตโนมัติ
- สรุปยอดขายรายวัน (`/api/summary/today`)
- Endpoint `POST /api/backup` สำหรับสร้าง SQLite Online Snapshot (เชื่อมต่อกับ `02-automation` n8n และ `05-cloud` Rclone Backup)

## วิธีรัน
```bash
cp .env.example .env && nano .env
docker compose up -d --build
```
