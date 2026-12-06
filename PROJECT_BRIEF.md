# MASTER PROJECT BRIEF: OrbitPi
**All-in-One Home Micro-Server & Personal Command Center (24/7)**

---

## 1. ภาพรวมและปรัชญาของโปรเจกต์ (Project Vision & Principles)
* **ชื่อโปรเจกต์:** `OrbitPi`
* **Workspace บนเครื่องพัฒนา (Windows PC):** `C:\Users\Punma\Desktop\AGV\orbit-pi`
* **เป้าหมายหลัก:** เปลี่ยน **Raspberry Pi 4 Model B (RAM 8GB)** เพียง 1 เครื่องให้เป็นเซิร์ฟเวอร์ส่วนตัวอเนกประสงค์ที่ทำงานตลอด 24 ชั่วโมง เพื่อทดแทนการเปิดคอมพิวเตอร์หลักทิ้งไว้ โดยทำหน้าที่เป็นศูนย์กลางควบคุมงานอัตโนมัติ, แดชบอร์ดข้อมูลประจำวัน, ระบบบล็อกโฆษณาระดับเครือข่าย, ระบบรีโมทควบคุมอุปกรณ์ส่วนตัวข้ามเครือข่าย, คลาวด์ส่วนตัว, ระบบหน้าร้าน (POS) และบอทเทรดทองคำอัตโนมัติ
* **หลักการออกแบบ (Non-Negotiable Philosophy):**
  1. **100% Free & Open-Source:** ใช้เครื่องมือโอเพนซอร์สและซอฟต์แวร์ฟรีทั้งหมด ไม่มีค่าบริการรายเดือน (Zero Monthly Subscription)
  2. **Self-Hosted & Local-First:** ข้อมูลและสิทธิ์การควบคุมทั้งหมดอยู่กับเจ้าของระบบ (Zero Third-Party Dependency) ไม่ติดข้อจำกัดเชิงพาณิชย์หรือโควตาเวลาของบริการภายนอก
  3. **Modular & Composable:** แยกแต่ละระบบออกเป็นโมดูลอิสระใน Docker/Service แต่สื่อสารและส่งข้อมูลข้ามกันได้ผ่าน REST API, WebSockets, Webhooks และ MQTT
  4. **Resilient 24/7:** ต้องกู้คืนตัวเองได้อัตโนมัติหลังไฟดับหรือสคริปต์หลุด และต้องมีระบบแจ้งเตือนเมื่อเซอร์วิสมีปัญหา

---

## 2. สเปกฮาร์ดแวร์และข้อจำกัดทางวิศวกรรม (Hardware & Hard Constraints)
**ทุกไฟล์โค้ด, Dockerfile, และ `docker-compose.yml` ที่เขียนในโปรเจกต์นี้ต้องยึดเงื่อนไขต่อไปนี้อย่างเคร่งครัด:**

### 2.1 Target Server Environment
* **บอร์ดหลัก:** Raspberry Pi 4 Model B — **RAM 8GB**, CPU Quad-Core ARM Cortex-A72 (**Architecture: `linux/arm64`**)
* **ระบบปฏิบัติการ:** Raspberry Pi OS Lite (64-bit / Headless ไม่มี Desktop GUI)
* **การเชื่อมต่อและเสถียรภาพ:** เชื่อมต่อสาย LAN ตรงเข้า Router, ใช้อะแดปเตอร์ไฟเลี้ยง 5V/3A (15W) ที่นิ่ง, เคสระบายความร้อนพร้อมพัดลม (Active Cooling) และรองรับการทำงานร่วมกับ UPS
* **Container Engine:** Docker + Docker Compose ครอบด้วยหน้าจอจัดการแบบเบาเครื่อง (CasaOS หรือ Portainer)

### 2.2 Storage Strategy & SD Card Protection Rules (สำคัญมาก)
* **ระยะเริ่มต้น (Current Storage):**
  * **ตัวหลัก:** microSD **Samsung EVO Plus 64GB** (UHS-I U3) สำหรับรัน OS และ Docker Stacks
  * **ตัวสำรอง:** microSD **SanDisk Ultra 32GB** สำหรับเก็บ Image สำรอง / ทดสอบระบบ
* **ระยะขยายผล (Future Upgrade Path):** ออกแบบ Path และ Volume Mount ให้อยู่ภายใต้ `/srv/orbit-pi/` เพื่อรองรับการโคลนย้ายไป **External SSD (USB 3.0 UASP + TRIM)** และเปิดโหมด USB Boot ในอนาคตได้ทันทีโดยไม่ต้องแก้โครงสร้างโค้ด
* **มาตรการบังคับเพื่อลดการเขียนลง SD Card (Write Wear Protection):**
  1. **ปิด Swap File:** ปิด `dphys-swapfile` บน SD Card ทันที (ใช้ RAM 8GB แทน)
  2. **System Logs บน RAM:** ติดตั้งและตั้งค่า `log2ram` (จัดสรร RAM ~256MB) เพื่อย้าย `/var/log` ขึ้น RAM แล้วค่อยซิงก์ลงการ์ดวันละครั้ง
  3. **Docker Log Rotation:** ทุก Service ใน `docker-compose.yml` ต้องใส่:
     ```yaml
     logging:
       driver: "json-file"
       options:
         max-size: "10m"
         max-file: "3"
     ```
  4. **Volatile Data ใช้ `tmpfs`:** แคชชั่วคราว, ไฟล์ Temp และ Log ที่เขียนถี่ (เช่น DNS query log ชั่วคราว หรือไฟล์เรนเดอร์ระหว่างทาง) ให้ mount ลง RAM (`tmpfs`)
  5. **Database & Execution Pruning:** ตั้งค่า Auto-Prune ประวัติการรันเก่าใน n8n (เก็บเฉพาะที่จำเป็น) และสำรองฐานข้อมูล POS + ไฟล์ Config สำคัญขึ้น Cloud อัตโนมัติทุกคืนด้วย Rclone
  6. **ชะลอการเก็บไฟล์ใหญ่:** ช่วงใช้ microSD 64GB ให้ยังไม่เก็บไฟล์มีเดียขนาดใหญ่ใน Personal Cloud จนกว่าจะต่อ External SSD

### 2.3 Memory Budget & Scheduling Rules (บน RAM 8GB)
* **ประมาณการ RAM:** ช่วง Idle ~1.9–2.8 GB | ช่วง Peak ~4.5–5.5 GB (เหลือพื้นที่ปลอดภัยสำหรับ Linux File Cache)
* **บังคับกำหนด `mem_limit` และ `restart: unless-stopped`** ในทุก Container เพื่อไม่ให้ Service ใด Service หนึ่ง (โดยเฉพาะ Gotenberg หรือสคริปต์ Scrape) แย่ง RAM จนทำให้ **POS, บอทเทรดทอง หรือ DNS Server** ล่ม
* **ตารางเวลางานอัตโนมัติ (De-conflicted Cron Schedule - เวลาไทย UTC+7):**
  * `02:00` — Auto-Backup ฐานข้อมูล POS + Config ทั้งระบบขึ้น Cloud (Rclone)
  * `03:30` — อัปเดต Filter Lists ของ Custom Ad Blocker (EasyList + Thai Adblock List)
  * `04:30` — บำรุงรักษาระบบ / Prune Log และ Execution เก่าของ n8n
  * `06:25` — รัน Pipeline ของ Personal Morning Briefing Dashboard (บน Pi ระยะที่ 2)
  * `06:35` — ส่งข้อความสรุปข่าวเช้าเข้า Telegram / LINE ผ่าน n8n

### 2.4 Network Architecture (Zero Port Forwarding & CGNAT Traversal)
* **Tailscale (Private Mesh Network):** โครงข่ายหลักเชื่อม Raspberry Pi, PC, มือถือ Android และอุปกรณ์เฉพาะทาง (จอ Android รถยนต์) ให้อยู่เสมือนวง LAN เดียวกัน ใช้สำหรับเข้าหน้า Admin, เชื่อมต่อ Host Agent, รีโมท และตั้ง **Global DNS** ชี้กลับมาที่ Local DNS Ad Blocker บน Pi เพื่อให้มือถือบล็อกโฆษณาได้แม้อยู่นอกบ้าน
* **Cloudflare Tunnel (`cloudflared`):** ใช้เผยแพร่หน้าเว็บ (Dashboard / POS / Public Webhooks) ออกสู่อินเทอร์เน็ตอย่างปลอดภัยผ่าน HTTPS โดยไม่ต้องเปิด Port บน Router และรองรับเน็ตที่ติด CGNAT

---

## 3. โครงสร้างโฟลเดอร์กลาง (Monorepo Directory Structure)
โครงสร้างบน Windows (`C:\Users\Punma\Desktop\AGV\orbit-pi`) และบน Raspberry Pi (`/srv/orbit-pi`) ใช้ผังเดียวกันทั้งหมด:

```text
orbit-pi/
├── .github/workflows/     # GitHub Actions (เช่น morning-briefing.yml ระยะที่ 1)
├── PROJECT_BRIEF.md       # เอกสารบรีฟหลักฉบับนี้ (Source of Truth)
├── PROJECT_CONTEXT.md     # บริบทสรุปสำหรับอ้างอิงเร็ว
├── .gitignore             # กันไฟล์ลับ (.env, *.key, *.db, venv, node_modules, dist, logs)
├── 01-infra/              # Tailscale, Cloudflare Tunnel, CasaOS/Portainer, สคริปต์ตั้งค่า Pi 4 & SD Card Tuning
├── 02-automation/         # n8n (24/7), Gotenberg (จำกัด RAM / on-demand), Workflow JSON Templates
├── 03-adblock/            # Shared ABP Filter Parser + Go Local DNS Sinkhole + Optional MV3 Browser Extension
├── 04-remote/             # RustDesk Server (hbbs/hbbr), Mosquitto MQTT, WoL Gateway, Host Agents & Web Controller
├── 05-cloud/              # CasaOS config, Samba, FileBrowser, Rclone VFS Cache & Daily Backup Scripts
├── 06-pos/                # Self-Hosted POS App, Local Database & Backup Hooks
├── 07-trading-bot/        # 24/7 Gold Trading Bot (Python API / TradingView Webhook)
└── 08-agv-apps/           # Personal Morning Briefing Dashboard และโปรเจกต์/สคริปต์อื่นจาก Antigravity
```

---

## 4. รายละเอียดเชิงลึกของทั้ง 7 โมดูล (Detailed Module Specifications)

### Module 1: Personal Morning Briefing Dashboard & AGV Apps (`08-agv-apps/morning-briefing/`)
* **เป้าหมาย:** หน้าเว็บสรุปสถานการณ์โลก ตลาดการเงิน ข่าวไทย/เทค และเทรนด์โซเชียลประจำวันแบบครบจบในหน้าเดียว เปิดอ่านเร็วทุกเช้าทั้งบนมือถือและคอมพิวเตอร์
* **Backend Data Pipeline (Python 3.12+):** `yfinance`, `feedparser`, `beautifulsoup4`, `requests`, `google-genai`, `jinja2`, `pyyaml`
* **แหล่งข้อมูลที่ต้องรองรับ (ตั้งค่าผ่าน `config.yaml` ได้ง่าย):**
  1. *Market Ticker & Economy:* ดึงผ่าน `yfinance` (`period="5d"` เพื่อคำนวณ % เปลี่ยนแปลงได้ถูกต้องแม้ตรงวันหยุด) — SET (`^SET.BK`), S&P 500 (`^GSPC`), ทองคำ (`GC=F`), Bitcoin (`BTC-USD`), USD/THB (`THB=X`) และ Watchlist หุ้นรายตัว
  2. *ข่าวเศรษฐกิจ/การลงทุน (RSS):* InfoQuest, THE STANDARD WEALTH, ประชาชาติธุรกิจ, กรุงเทพธุรกิจ, Reuters, CNBC, Yahoo Finance
  3. *ข่าวทั่วไปไทย/โลก (Direct RSS / Google News RSS):* Thai PBS, THE STANDARD, BBC Thai, Reuters, AP, Nikkei Asia
  4. *ข่าวเทคโนโลยี & AI:* Blognone, Techsauce, Hacker News API (Top Stories), TechCrunch
  5. *Social Pulse & Trends:* Top 10 แฮชแท็ก X (Twitter) ประเทศไทย (Scrape Trends24 และ fallback ไป GetDayTrends พร้อม User-Agent) + Google Trends Thailand RSS (`https://trends.google.com/trending/rss?geo=TH`)
  6. *AI Executive Summary:* ใช้ `google-genai` SDK (ค่าเริ่มต้น `gemini-3.5-flash-lite` อ่านจาก ENV) คัดกรองข่าวซ้ำและสรุปประเด็นสำคัญเป็นภาษาไทยแบบ Bullet Points แยกตามหมวดหมู่ **ต้องมี Fallback Mode** แสดงพาดหัวข่าวดิบที่จัดกลุ่มแล้วหากยังไม่ได้ใส่ `GEMINI_API_KEY` หรือ API ขัดข้อง
* **Frontend UI (`templates/index.html` -> `dist/index.html` + `dist/data.json`):**
  * Static HTML + TailwindCSS (CDN) + ฟอนต์ภาษาไทย (`IBM Plex Sans Thai` / `Inter`) ดีไซน์ **Bento Grid Dark Mode**
  * แสดงเวลาอัปเดตล่าสุดเป็นเวลาไทย (ICT / UTC+7), ป้ายสถานะ AI Summary vs Fallback Mode และรองรับส่วน **`orbitpi_status`** (ซ่อนเมื่อไม่มีข้อมูล) เพื่อเชื่อมแสดงสถานะจากโมดูลอื่น (บอทเทรดทอง, ยอดขาย POS, สถิติ Ad Blocker, สถานะอุปกรณ์รีโมท) ในระยะที่ 2
* **Deployment 2 ระยะ:**
  * *ระยะที่ 1 (เริ่มทำทันที):* รันอัตโนมัติผ่าน **GitHub Actions** (Cron `30 23 * * *` = 06:30 น. ไทย + `workflow_dispatch`) Build `dist/index.html` และ Deploy ขึ้น **GitHub Pages** ฟรี
  * *ระยะที่ 2 (ย้ายลง Pi 4):* รันด้วย Docker (`python:3.12-slim` ARM64) บน Raspberry Pi เวลา 06:25 น. เพื่อใช้ Residential IP ลดการโดนบล็อกตอน Scrape และเชื่อมข้อมูลกับทุกโมดูลในเครื่อง

### Module 1B: OrbitPi Multi-Agent Command Hub (`08-agv-apps/multi-agents/`)
* **เป้าหมาย:** ระบบ AI Multi-Agents แบบเบาเครื่องสำหรับ Raspberry Pi 4 (ARM64) ทำหน้าที่รับคำสั่งภาษาไทย/อังกฤษจากหน้า Web UI หรือ Telegram/LINE (ผ่าน n8n) แล้วกระจายงานให้ Specialist Agent แต่ละด้านไปเรียก API ของโมดูลต่างๆ ใน OrbitPi พร้อมสรุปผลกลับ
* **สถาปัตยกรรม (Coordinator + 4 Specialist Agents):**
  1. **Coordinator Agent:** วิเคราะห์เจตนาและแตกงานไปยัง Specialist Agent ที่เกี่ยวข้อง (รองรับ `google-genai` `gemini-2.5-flash` และมี **Fallback Mode** แบบ Deterministic Router ทำงานได้แม้ไม่มี API Key)
  2. **Ops & Remote Agent:** คุยกับ `03-adblock` (ดูสถิติ/Reload กฎ) และ `04-remote` (WoL ปลุก PC, ดู Telemetry, ส่งคำสั่ง MQTT รถยนต์/IoT)
  3. **POS & Business Agent:** คุยกับ `06-pos` (สรุปยอดขายวันนี้, เช็กสินค้าใกล้หมด, สั่ง SQLite Online Backup)
  4. **Market & Trading Agent:** คุยกับ `07-trading-bot` (ดูสถานะบอต/PnL/ประวัติเทรด) และดึงข้อมูลตลาด/ทองคำจาก Morning Briefing
  5. **Briefing & Trends Agent:** อ่าน `morning-briefing/dist/data.json` เพื่อตอบคำถามสรุปข่าวเศรษฐกิจ ไทย โลก เทค และเทรนด์โซเชียลประจำวัน
* **Docker & SD-Card Protection:** `python:3.12-slim` (`linux/arm64`), `mem_limit: 256m`, `restart: unless-stopped`, `tmpfs /tmp`, Docker log rotation (`10m` x `3`)

### Module 2: Automation & Orchestration Hub (`02-automation/`)
* **Tech Stack:**
  * **n8n** (Self-Hosted Docker รัน 24/7, ARM64) ทำหน้าที่เป็นศูนย์กลางประสานงาน (Orchestrator)
  * **Gotenberg** (Docker Container เสริมสำหรับแปลง HTML/Markdown/Word เป็น PDF) — **ต้องจำกัด `mem_limit` หรือรันแบบ On-Demand (Profile)** เพื่อไม่ให้กิน CPU/RAM สูงเกินไปบน Pi 4
* **บทบาทและ Workflow หลัก:**
  * **Unified Chat Controller (Telegram / LINE Bot):** ส่งสรุปข่าวเช้าจาก `data.json`, แจ้งเตือนสถานะ/ออเดอร์จากบอทเทรดทอง, แจ้งเตือนเมื่อ Container/Service ล่ม, รับคำสั่ง Whitelist โดเมนของ Ad Blocker และรับคำสั่งรีโมท/Wake-on-LAN
  * **Webhook & Scheduler Hub:** รับ Webhook จาก TradingView / Host Agents / POS และตั้งเวลารันสคริปต์ Auto-Backup รายวัน
  * **Automated PDF Generator:** นำ HTML Template มาหยอดข้อมูล (เช่น สรุปยอดขาย POS รายวัน/รายเดือน หรือรายงานสรุปข้อมูล) แล้วส่งให้ Gotenberg แปลงเป็น PDF ส่งเข้าแชตหรือเก็บลง Cloud

### Module 3: Custom Ad Blocker รองรับกฎ Adblock Plus (`03-adblock/`)
* **เป้าหมาย:** สร้างระบบบล็อกโฆษณาส่วนตัวที่อ่านและแปลงกฎมาตรฐาน **Adblock Plus (ABP Filter Syntax)** เช่น **EasyList** และ **Thai Adblock List** ได้โดยตรง
* **Shared Core — ABP Filter Parser:** แยกโค้ดส่วนแปลงกฎเป็นแกนกลางเพื่อให้ดึงรายการล่าสุดมาแปลงและ Export ไปใช้ได้ทั้งระบบ DNS และ Browser Extension
* **แนวทางหลัก (Network-Wide บน Pi 4) — Local DNS Sinkhole:**
  * เขียนด้วยภาษา **Go** (แนะนำสูงสุดสำหรับ Pi 4 เพราะกิน RAM แค่หลักสิบ MB และตอบ DNS เร็วบน ARM64) หรือ Node.js รันใน Docker พอร์ต 53
  * ดัก DNS Query ที่ตรงกับโดเมนในกฎ ABP (`||ads.example.com^`) แล้วตอบกลับเป็น `0.0.0.0`
  * บล็อกได้ทุกอุปกรณ์ในวงแลนบ้าน และใช้งานบนมือถือนอกบ้านได้ผ่าน **Tailscale Global DNS**
  * เก็บสถิติการบล็อก (พักบน RAM/`tmpfs` เพื่อถนอม SD Card) ส่งขึ้น Dashboard และมี API สำหรับสั่ง Whitelist โดเมนด่วนผ่าน Telegram Bot
* **แนวทางเสริม (Browser-Level) — Browser Extension (Manifest V3):**
  * ใช้งานบน Chrome / Edge / Brave (โหลดผ่าน Developer Mode / Load unpacked) สำหรับบล็อกระดับ URL Path และซ่อนกล่องโฆษณาที่ DNS ทำไม่ได้
  * โครงสร้าง: `manifest.json`, `background.js`, `rules.json` (ใช้ `declarativeNetRequest`) + สคริปต์แปลงกฎ ABP เป็น JSON Rules + หน้า Popup UI เปิด-ปิดและยกเว้นโดเมน

### Module 4: Self-Hosted Remote Access Module (`04-remote/`)
* **เป้าหมาย:** ระบบรีโมทควบคุมและมอนิเตอร์อุปกรณ์ส่วนตัวข้ามเครือข่าย ทะลุ NAT/Firewall/CGNAT ได้เอง 100% แบบแยกโมดูลเพื่อให้รวมเข้ากับ Dashboard หลักได้ทันที
* **สถาปัตยกรรม 3 ชั้น (3-Layer Architecture):**
  1. *Network Layer:* **Tailscale / WireGuard** (Private Mesh) + **Cloudflare Tunnel / Reverse SSH / FRP** สำหรับอุปกรณ์ติด CGNAT
  2. *Host Agent (ฝั่งอุปกรณ์ปลายทาง):* Background Service น้ำหนักเบาเขียนด้วย **Python (FastAPI)**, **Go** หรือ **Rust** รับคำสั่งผ่าน REST API / WebSockets / MQTT ดึง Telemetry และสตรีมภาพหน้าจอ
  3. *Client / Controller:* Web Dashboard (HTML/JS/React) และ Chat Bot (Telegram/LINE)
* **Central Services ที่รันบน Raspberry Pi 4:**
  * **RustDesk Self-Hosted Server (`hbbs` / `hbbr`)** (ARM64) เป็น Relay ส่วนตัว
  * **Mosquitto MQTT Broker** เป็นท่อกลางส่ง Telemetry และคำสั่ง IoT/รถยนต์
  * **Wake-on-LAN (WoL) API Gateway** สำหรับปลุกคอมพิวเตอร์ในวง LAN จากนอกบ้าน
* **Target Device Modules (รองรับ 2 โหมด: Interactive Screen Control และ Headless Telemetry & Command):**

| ประเภทอุปกรณ์ | เทคโนโลยีหลัก (Core Stack) | ความสามารถหลัก (Key Features) |
| :--- | :--- | :--- |
| **มือถือ Android** | ADB over Wi-Fi, Scrcpy, Python Wrapper (FastAPI + WebSockets) | จำลองหน้าจอความหน่วงต่ำ, เปิด-ปิดแอป, ดึง Log, รันสคริปต์อัตโนมัติ, จัดการไฟล์ |
| **คอมพิวเตอร์ (Windows / Linux)** | RustDesk (Self-Hosted) หรือ WebRTC / `mss` + `pyautogui` / `psutil` | ควบคุมหน้าจอระยะไกล, ดู CPU/RAM/GPU เรียลไทม์, สั่งรันงานหลังบ้าน, Shutdown, Wake-on-LAN |
| **อุปกรณ์เฉพาะทาง (จอ Android รถยนต์ / IoT)** | Tailscale / Cloudflare Tunnel + MQTT หรือ WebSockets | ทะลุซิม 4G/5G (CGNAT), ดึงค่า Telemetry/GPS, สั่งปรับตั้งค่าระบบจากระยะไกล |

### Module 5: Personal Cloud & File Management (`05-cloud/`)
* **Lightweight Stack สำหรับ Pi 4:** ใช้ **CasaOS + Samba + FileBrowser** (หลีกเลี่ยง Nextcloud เพื่อประหยัด CPU/RAM บน Pi 4)
* **Cloud Sync & Backup:** รัน **Rclone & VFS Cache** 24/7 เพื่อเชื่อมต่อ Cloud Storage เป็น Network Drive ในวง LAN และใช้เป็นตัวกลางสำรองข้อมูลอัตโนมัติ
* **ข้อกำหนดตามระยะพื้นที่เก็บข้อมูล:** ช่วงใช้ microSD 64GB ให้โฟกัสที่ Rclone Backup (ฐานข้อมูล POS + Config) และแชร์ไฟล์ขนาดเล็ก เมื่ออัปเกรดเป็น External SSD จึงขยายเป็นคลังไฟล์ส่วนตัวเต็มรูปแบบ

### Module 6: Self-Hosted POS (`06-pos/`)
* รันระบบหน้าร้าน (POS Web App) และฐานข้อมูล (SQLite / PostgreSQL / MariaDB) แบบ Local บน Pi 4 เพื่อความเร็วสูงสุดและสามารถขายหน้าร้านต่อได้แม้เน็ตบ้านล่ม
* ตั้งระบบ **Auto-Backup ฐานข้อมูลขึ้น Cloud ทุกคืน** ผ่าน Rclone/n8n พร้อมแจ้งเตือนยืนยันผล Backup
* เปิด Endpoint หรือ Query สรุปยอดขายรายวันเพื่อส่งแสดงบน Morning Briefing Dashboard / สร้างรายงาน PDF ผ่าน Gotenberg

### Module 7: 24/7 Gold Trading Bot (`07-trading-bot/`)
* ย้ายบอทเทรดทองคำมารันตลอด 24 ชม. บน Pi 4 พร้อมระบบ Auto-Restart (`restart: unless-stopped` / Healthcheck) เมื่อสคริปต์หลุดหรือเครื่องรีบูต
* เชื่อมต่อกับ **Module 2 (n8n)** ผ่าน Webhook เพื่อแจ้งเตือนสถานะบอท, จุดเข้า-ออกออเดอร์, กำไร/ขาดทุน และส่งข้อมูลสรุปขึ้นหน้า Dashboard
* **ข้อจำกัดสถาปัตยกรรม ARM64:** รองรับเต็มรูปแบบสำหรับบอทที่พัฒนาด้วย **Python API** หรือรับ **TradingView Webhook** (หมายเหตุ: หากใช้ EA บน MT4/MT5 ที่บังคับ x86 Windows จะไม่สามารถรันตรงบน Pi 4 ได้อย่างเสถียร)

---

## 5. ผังการเชื่อมโยงข้ามโมดูล (Inter-Module Integration Map)
1. **n8n (`02-automation`) เป็นศูนย์กลางแจ้งเตือนและสั่งการ (Control Plane):** รับเหตุการณ์จากทุกโมดูล -> ส่งแจ้งเตือนและรับคำสั่งผ่าน Telegram/LINE Bot
2. **Morning Briefing (`08-agv-apps`) เป็นหน้าจอสรุปภาพรวม (Unified Dashboard):** ในระยะที่ 2 จะอ่านข้อมูลจาก `data.json` รวมกับสถานะย่อจาก POS (ยอดขายเมื่อวาน), บอทเทรดทอง (สถานะ/PnL), Ad Blocker (จำนวนโฆษณาที่บล็อกได้) และ Remote Access (สถานะออนไลน์ของ PC/Android/รถยนต์)
3. **Tailscale (`01-infra`) เป็นท่อเครือข่ายกลาง:** เชื่อมทั้ง Remote Access (Module 4) และชี้ Global DNS เข้าหา Custom Ad Blocker (Module 3)
4. **Rclone (`05-cloud`) เป็นระบบสำรองข้อมูลกลาง:** สำรอง Config ของทุกโฟลเดอร์และฐานข้อมูล POS ขึ้น Cloud ตามเวลาที่กำหนด

---

## 6. แผนการดำเนินงานและสถานะปัจจุบัน (Roadmap & Current Status)
* **สถานะปัจจุบัน:**
  * สร้าง Workspace และโครงสร้างโฟลเดอร์ 8 โมดูลที่ `C:\Users\Punma\Desktop\AGV\orbit-pi` เรียบร้อยแล้ว
  * กำลังเริ่มต้น **Phase 1** ด้วยการพัฒนา **Module 1 (Personal Morning Briefing Dashboard)**
* **Phase 1 — พัฒนาและทดสอบโค้ดบน PC ผ่าน Antigravity:**
  1. สร้างและทดสอบ **Module 1 (Morning Briefing Dashboard)** + Deploy ระยะที่ 1 ขึ้น GitHub Actions & GitHub Pages
  2. สร้าง **Module 3 (Shared ABP Parser + ต้นแบบ Custom Ad Blocker)**
  3. สร้าง **Module 4 (Host Agent Prototype สำหรับ PC/Android)** ทดสอบผ่าน LAN/Tailscale
* **Phase 2 — ติดตั้งระบบพื้นฐานบน Raspberry Pi 4 (8GB) + Samsung EVO Plus 64GB:**
  1. แฟลช Raspberry Pi OS Lite 64-bit และรันสคริปต์เตรียมเครื่องใน `01-infra/` (ปิด Swap, ติดตั้ง `log2ram`, Docker, Docker Compose, Tailscale, Cloudflare Tunnel, CasaOS)
  2. Deploy Core Services 24/7 (`02-automation`, `03-adblock`, `04-remote`, `05-cloud`)
* **Phase 3 — ย้ายระบบงานจริงและเชื่อมต่อครบวงจร:**
  1. นำ **Module 6 (POS)**, **Module 7 (Gold Trading Bot)** และ Pipeline ของ **Module 1** ขึ้นรันบน Pi 4
  2. เชื่อมอุปกรณ์ปลายทางทุกตัว (PC, Android, จอ Android รถยนต์) และผูกหน้า Dashboard + Telegram Bot เข้าด้วยกัน
  3. (อนาคต) โคลนระบบจาก microSD 64GB ย้ายขึ้น External SSD ผ่าน USB 3.0 UASP และเปิดใช้ Personal Cloud เต็มรูปแบบ

---

## 7. ข้อมูลที่รอการระบุเพิ่มเติมเมื่อถึงคิวพัฒนานั้น ๆ (Pending Decisions)
* **Module 3 (Ad Blocker):** จะเลือกเริ่มสร้าง *Go Local DNS Sinkhole* ก่อน, *Browser Extension (MV3)* ก่อน หรือทำควบคู่กัน
* **Module 4 (Remote Access):** อุปกรณ์ตัวแรกที่จะเริ่มพัฒนา Host Agent ก่อน (*PC Windows*, *มือถือ Android*, หรือ *จอ Android รถยนต์*)
* **Module 6 (POS):** ใช้โค้ดที่เขียนเอง (ระบุ Stack/DB) หรือเลือกติดตั้ง Open-Source POS ที่เบาเครื่องสำหรับ Pi 4
* **Module 7 (Gold Trading Bot):** ระบุรูปแบบการเชื่อมต่อ (*Python API ของโบรกเกอร์*, *TradingView Webhook*, หรือรูปแบบอื่น)

---

## 8. กฎการทำงานสำหรับ Agent ใน Antigravity IDE (Agent Operating Rules)
1. **ยึดไฟล์นี้เป็น Source of Truth:** ก่อนสร้างหรือแก้ไขโมดูลใด ให้ตรวจสอบความสอดคล้องกับสถาปัตยกรรม, โครงสร้างโฟลเดอร์ และข้อจำกัดของ Pi 4 (ARM64, RAM 8GB, SD Card Protection) ในเอกสารนี้เสมอ
2. **ความปลอดภัยของความลับ (Secret Management):** ห้าม Hardcode API Key, Token, รหัสผ่าน หรือ Tailscale Auth Key ลงในโค้ดเด็ดขาด ให้ใช้ไฟล์ `.env` พร้อมสร้าง `.env.example` เสมอ
3. **Production-Ready Docker Standards:** ทุกไฟล์ `docker-compose.yml` ต้องระบุ Image ที่รองรับ `linux/arm64`, มี `restart: unless-stopped`, มี `mem_limit`, มี Docker Log Rotation และใช้ `tmpfs` กับไฟล์ชั่วคราว/แคชที่เขียนถี่
4. **Resilient Code:** ทุกสคริปต์ที่ต่อเน็ต/ดึง API/Scrape ต้องมี Timeout, Error Handling แยกเป็นรายแหล่ง และ Fallback Mode เพื่อไม่ให้จุดเดียวพังแล้วลากทั้งระบบหยุดทำงาน
5. **ทำทีละโมดูลและทดสอบจริง:** อย่าสร้างโค้ดข้ามโมดูลโดยไม่จำเป็น ให้พัฒนาเป็นขั้นตอน ทดสอบรันยืนยันผลบนเครื่องก่อน แล้วจึงสรุปสถานะและถามก่อนไปขั้นถัดไป
