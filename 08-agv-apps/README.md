# 08-agv-apps — Antigravity Apps (Morning Briefing + Multi-Agent Command Hub)

## 1. `morning-briefing/` — Personal Morning Briefing Dashboard (Module 1)
- `config.yaml` — ตั้งค่าดัชนีตลาด, Watchlist หุ้นรายตัว, RSS Feeds และแหล่งเทรนด์
- `briefing.py` — Data Pipeline (Python 3.12+) พร้อม Gemini AI (`gemini-2.5-flash`) + Fallback Mode
- `templates/index.html` — Jinja2 Template ดีไซน์ Bento Grid Dark Mode (`IBM Plex Sans Thai` + `Inter`)

## 2. `multi-agents/` — OrbitPi Multi-Agent Command Hub (Module 1B)
- **Coordinator Agent (`app/orchestrator.py`):** รับคำสั่งภาษาไทย/อังกฤษจาก Web UI (`:8090`) หรือ n8n Telegram/LINE Bot แล้วกระจายงานแบบขนานไปยัง 4 Specialist Agents (รองรับ Gemini AI + Fallback Router Mode)
- **Specialist Agents (`app/specialists.py`):**
  1. `Ops & Remote Agent` -> `03-adblock` & `04-remote`
  2. `POS & Business Agent` -> `06-pos`
  3. `Market & Trading Agent` -> `07-trading-bot` & ตลาดจาก Morning Briefing
  4. `Briefing & Trends Agent` -> `morning-briefing/dist/data.json`

### วิธีรัน Multi-Agent Hub ทดสอบบน Windows PC
```powershell
cd 08-agv-apps\multi-agents
python -m venv .venv
.\.venv\Scripts\pip install -r requirements.txt
.\.venv\Scripts\uvicorn app.main:app --host 127.0.0.1 --port 8090
# เปิดเบราว์เซอร์ที่ http://127.0.0.1:8090
```
