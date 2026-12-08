# Media Downloader Pro 🚀

Web Application สำหรับดาวน์โหลดวิดีโอ คลิปสั้น และรูปภาพความละเอียดสูงสุดจาก **YouTube**, **TikTok**, **Facebook** และ **Instagram** ใช้งานส่วนตัวบนเครื่อง (Localhost)

---

## ✨ ฟีเจอร์หลัก (Features)

1. **รองรับ 4 แพลตฟอร์มหลัก**:
   - **YouTube**: วิดีโอ 4K / 1080p, YouTube Shorts, เพลง MP3 (320kbps)
   - **TikTok**: วิดีโอ HD แบบไม่มีลายน้ำ (No Watermark) และสไลด์รูปภาพ (Photo Slides)
   - **Facebook**: วิดีโอ Facebook Watch, FB Reels, โพสต์สาธารณะ
   - **Instagram**: IG Reels, โพสต์อัลบั้มรูปภาพ (Carousels), Stories

2. **Backend ขับเคลื่อนด้วย FastAPI + yt-dlp + gallery-dl + FFmpeg**:
   - ดึงวิดีโอความละเอียดสูงสุด `bestvideo+bestaudio` และรวมไฟล์เป็น `.mp4` อัตโนมัติด้วย **FFmpeg**
   - รองรับการสกัดเสียงคุณภาพสูงเป็น `.mp3` (สูงสุด 320 kbps)
   - ดึงรูปภาพ/อัลบั้มภาพต้นฉบับด้วย **gallery-dl**
   - มีระบบคิวดาวน์โหลดแบบ Background Async ทำงานได้ต่อเนื่องพร้อมแถบความคืบหน้า (Progress Bar) แสดงความเร็วและเวลาที่เหลือ (ETA)
   - รองรับการใส่คุกกี้ `cookies.txt` สำหรับดาวน์โหลดโพสต์ที่ต้องล็อกอินบน IG และ FB

3. **Dashboard ทันสมัย สวยงาม**:
   - รองรับการวางทีละหลาย URL (ขึ้นบรรทัดใหม่)
   - แสดงสถานะ FFmpeg และ Cookies ในระบบแบบ Realtime
   - จัดเก็บไฟล์แยกตามโฟลเดอร์แพลตฟอร์มใน `./downloads/`
   - สามารถกดปุ่มเปิดโฟลเดอร์ใน Windows Explorer หรือเปิดเล่นไฟล์ได้ทันทีจากหน้าเว็บ

---

## 🛠️ โครงสร้างโปรเจกต์ (Structure)

```
personal-media-downloader/
├── app/
│   ├── config.py             # ตั้งค่าระบบ, ที่อยู่โฟลเดอร์, ตรวจจับ FFmpeg & Cookies
│   ├── downloader.py         # ตัวจัดการคิวและเอนจิ้น yt-dlp / gallery-dl
│   ├── utils.py              # ตัวตรวจจับแพลตฟอร์ม, จัดการโฟลเดอร์, ดึงรายการไฟล์
│   └── static/
│       ├── index.html        # หน้า Dashboard
│       ├── style.css         # สไตล์และแอนิเมชัน
│       └── app.js            # ตรรกะฝั่ง Frontend และการเชื่อมต่อ API
├── downloads/                # จัดเก็บไฟล์แยกตามแพลตฟอร์ม
│   ├── youtube/
│   ├── tiktok/
│   ├── facebook/
│   ├── instagram/
│   └── other/
├── cookies.txt               # (ออปชัน) ไฟล์คุกกี้สำหรับ IG / FB
├── main.py                   # FastAPI Server
├── run.bat                   # ดับเบิลคลิกเพื่อรันบน Windows ทันที
└── requirements.txt
```

---

## 🚀 วิธีเริ่มต้นใช้งาน (Quick Start)

### วิธีที่ 1: ดับเบิลคลิก `run.bat`
เพียงดับเบิลคลิกที่ไฟล์ `run.bat` ระบบจะเปิดหน้าเว็บ `http://127.0.0.1:8000` ให้อัตโนมัติ

### วิธีที่ 2: รันผ่าน Terminal / PowerShell
```powershell
# 1. ใช้งาน Virtual Environment
.\.venv\Scripts\activate

# 2. เริ่มต้นเซิร์ฟเวอร์
uvicorn main:app --host 127.0.0.1 --port 8000 --reload
```
จากนั้นเปิดเบราว์เซอร์ไปที่: [http://127.0.0.1:8000](http://127.0.0.1:8000)

---

## 🍪 การตั้งค่า Cookies (สำหรับ Instagram & Facebook)

หากต้องการดาวน์โหลดโพสต์ที่จำกัดสิทธิ์ หรือต้องเข้าสู่ระบบ:
1. ติดตั้งส่วนขยาย Chrome/Edge เช่น **Get cookies.txt LOCALLY**
2. เปิดหน้าเว็บ Instagram หรือ Facebook แล้วกด Export คุกกี้เป็นไฟล์ชื่อ `cookies.txt`
3. นำมาวางไว้ที่โฟลเดอร์หลักของโปรเจกต์ (`c:\Users\Punma\Desktop\AGV\personal-media-downloader\cookies.txt`)
4. ระบบจะตรวจพบและนำไปใช้กับ `yt-dlp` และ `gallery-dl` อัตโนมัติ
