# PROJECT_CONTEXT.md — OrbitPi (Quick Reference)

> **Source of Truth ฉบับสมบูรณ์อยู่ที่ `PROJECT_BRIEF.md`**
> เอกสารฉบับนี้สรุปค่าคงที่ กฎเหล็ก และตารางเวลาสำคัญสำหรับใช้อ้างอิงเร็ว

---

## 1. สเปกเป้าหมายและ Path มาตรฐาน

- **Dev Workspace (Windows):** `C:\Users\Punma\Desktop\AGV\orbit-pi`
- **Target Server Path (Raspberry Pi 4):** `/srv/orbit-pi` (ออกแบบให้ย้ายขึ้น External SSD USB 3.0 UASP + TRIM ได้ทันที)
- **Hardware:** Raspberry Pi 4 Model B (RAM 8GB, Quad-Core Cortex-A72, `linux/arm64`)
- **OS:** Raspberry Pi OS Lite 64-bit (Headless)
- **Storage (Phase 1):** microSD Samsung EVO Plus 64GB (หลัก) + SanDisk Ultra 32GB (สำรอง)

---

## 2. กฎเหล็ก (Hard Constraints)

1. **ARM64 Native:** ทุก Docker Image ต้องรองรับ `linux/arm64`
2. **Container Resilience & Memory Budget:** ทุก Service ต้องมี `restart: unless-stopped` และกำหนด `mem_limit` เสมอ (Idle ~1.9–2.8 GB / Peak ~4.5–5.5 GB)
3. **SD Card Write Wear Protection:**
   - ปิด `dphys-swapfile`
   - ใช้ `log2ram` (~256MB)
   - Docker Log Rotation ทุก Service (`json-file`, `max-size: "10m"`, `max-file: "3"`)
   - ใช้ `tmpfs` สำหรับ cache / temp / volatile logs
   - เปิด Auto-Prune ใน `n8n` และชะลอการเก็บไฟล์มีเดียขนาดใหญ่จนกว่าจะต่อ External SSD
4. **Secret Management:** ห้าม Hardcode ความลับในโค้ด ใช้ `.env` + สร้าง `.env.example` เสมอ
5. **Agent Workflow:** พัฒนาทีละโมดูล ทดสอบรันจริงบนเครื่องก่อนสรุปผลและถามก่อนเริ่มขั้นถัดไป

---

## 3. ตารางเวลางานอัตโนมัติ (De-conflicted Cron Schedule — UTC+7)

| เวลา (ไทย) | งานอัตโนมัติ | โมดูล |
| :---: | :--- | :--- |
| `02:00` | Auto-Backup ฐานข้อมูล POS + Config ทั้งระบบขึ้น Cloud (Rclone) | `05-cloud` / `06-pos` |
| `03:30` | อัปเดต Filter Lists ของ Custom Ad Blocker (EasyList + Thai Adblock List) | `03-adblock` |
| `04:30` | บำรุงรักษาระบบ / Prune Log และ Execution เก่าของ n8n | `02-automation` |
| `06:25` | รัน Pipeline ของ Personal Morning Briefing Dashboard (บน Pi ระยะที่ 2) | `08-agv-apps` |
| `06:30` | *(ระยะที่ 1)* GitHub Actions รัน Morning Briefing -> GitHub Pages (`30 23 * * *` UTC) | `.github/workflows` |
| `06:35` | ส่งข้อความสรุปข่าวเช้าเข้า Telegram / LINE ผ่าน n8n | `02-automation` |
