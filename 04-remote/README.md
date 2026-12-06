# 04-remote — Self-Hosted Remote Access & Device Control

ระบบควบคุมและเข้าถึงอุปกรณ์ระยะไกลแบบ 3 ชั้น (Tailscale + Host Agent + Web/Chat Controller)

## โครงสร้าง
- `docker-compose.yml` — รัน RustDesk Server (`hbbs`/`hbbr`), Mosquitto MQTT Broker (`:1883`, memory-only ถนอม SD Card) และ `remote-controller` (`:8040`)
- `controller/` — FastAPI Controller + Web UI สำหรับ Wake-on-LAN, สั่งงานจอ Android รถยนต์/IoT ผ่าน MQTT, และเชื่อมต่อ PC Host Agent
- `host-agent/` — เอเจนต์ฝั่ง PC (`FastAPI` + `psutil`) ดูสถานะเครื่องและสั่ง Lock / Sleep / Shutdown ผ่าน Tailscale
- `scripts/android-scrcpy-connect.sh` — สคริปต์เชื่อมต่อมือถือ Android ผ่าน Wireless ADB & Scrcpy

## วิธีเริ่มต้น
```bash
cp .env.example .env && nano .env
docker compose up -d --build
# เปิด Web Control Panel ที่ http://<PI_TAILSCALE_IP>:8040
```
