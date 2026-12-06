# 05-cloud — Personal Cloud, File Sharing & Daily Backup

ระบบจัดการไฟล์ส่วนตัวและสำรองข้อมูลอัตโนมัติ (ระยะแรกเน้น Backup บน microSD และพร้อมขยายพื้นที่เก็บไฟล์เมื่อย้าย `/mnt/orbit-data` ไป External SSD)

## ไฟล์ในโมดูลนี้
- `docker-compose.yml` — `filebrowser` (`:8085`) + `samba` (`:445`, build จาก Alpine ARM64)
- `scripts/rclone-backup.sh` — สำรองข้อมูล POS snapshots และ n8n ขึ้น Cloud รายวัน (ใช้ `--temp-dir /tmp` ถนอม SD Card)
- `scripts/rclone-mount-vfs.sh` — Mount Cloud Drive ด้วย Rclone VFS Cache

## วิธีเริ่มต้น
```bash
cp .env.example .env && nano .env
docker compose up -d --build
```
