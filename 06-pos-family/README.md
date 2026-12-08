# 🏪 Zero-Token POS & Family Accounting (Unified Workspace)

> [!IMPORTANT]
> เอกสารนี้รวบรวมข้อมูล โครงสร้างระบบ และการตั้งค่าทั้งหมดจากทั้ง 2 ห้องแชทเดิม (**[POS And Family Accounting](conversation://0b7be91c-dd17-440b-9b89-0d6e47b9263a)** และ **[ADB Device Comparison for POS](conversation://217dbcf6-85a9-48e1-8c71-950eb1dadd4a)**) ให้รวมศูนย์อยู่ใน **ห้องแชทนี้เพียงห้องเดียว** และซิงก์โค้ดทั้งหมดเข้าสู่โฟลเดอร์หลักเรียบร้อยแล้ว

---

## 📁 1. โฟลเดอร์ Workspace หลัก และ URL ระบบออนไลน์

* **โฟลเดอร์ Workspace หลักบน Desktop:** `C:\Users\Punma\Desktop\AGV\family-shop-pos` *(ซิงก์ข้อมูลตรงกับ `C:\Users\Punma\.gemini\antigravity\scratch\zero-token-pos` ครบ 100%)*
* **เว็บไซต์ Production (Vercel):** https://zero-token-pos.vercel.app
* **หน้าช่วยตั้งค่าด่วน MacroDroid:** https://zero-token-pos.vercel.app/macrodroid
* **หน้าตั้งค่าร้านค้า & ทดสอบเสียง:** https://zero-token-pos.vercel.app/settings
* **หน้าแดชบอร์ดสรุปบัญชีครอบครัว:** https://zero-token-pos.vercel.app/dashboard
* **หน้าบันทึกรายจ่าย:** https://zero-token-pos.vercel.app/expenses

---

## 🗺️ 2. โครงสร้างไฟล์สำคัญของระบบ (All-in-One)

| ส่วนการทำงาน | ไฟล์ในโปรเจกต์ | รายละเอียด |
| :--- | :--- | :--- |
| **หน้าคิดเงินหน้าร้าน (POS)** | [page.tsx](file:///C:/Users/Punma/Desktop/AGV/family-shop-pos/src/app/page.tsx) | คิดเงิน, สร้าง QR พร้อมเพย์อัตโนมัติ, รอรับแจ้งเตือนเงินเข้าแบบ Realtime, ขานเสียงภาษาไทย และสแกนตรวจสลิป |
| **แดชบอร์ดบัญชีรายรับ-รายจ่าย** | [page.tsx](file:///C:/Users/Punma/Desktop/AGV/family-shop-pos/src/app/dashboard/page.tsx) | สรุปยอดขายรายวัน/รายเดือน แยกตามวิธีชำระเงิน และกราฟบัญชีร้านค้าครอบครัว |
| **หน้าบันทึกรายจ่าย** | [page.tsx](file:///C:/Users/Punma/Desktop/AGV/family-shop-pos/src/app/expenses/page.tsx) | บันทึกต้นทุนวัตถุดิบ ค่าใช้จ่ายร้าน และค่าใช้จ่ายในครอบครัว |
| **หน้าช่วยตั้งค่าด่วน MacroDroid** | [page.tsx](file:///C:/Users/Punma/Desktop/AGV/family-shop-pos/src/app/macrodroid/page.tsx) | ปุ่มกด Copy URL, Copy JSON Body และดาวน์โหลดไฟล์ `.macro` เข้ามือถือในคลิกเดียว |
| **หน้าตั้งค่าร้านค้า (`/settings`)** | [page.tsx](file:///C:/Users/Punma/Desktop/AGV/family-shop-pos/src/app/settings/page.tsx) | ตั้งชื่อร้าน, เบอร์พร้อมเพย์, รหัสลับ Webhook (`shop1234`), และปุ่มจำลองยิงเงินเข้า |
| **API รับแจ้งเตือนธนาคาร (Webhook)** | [route.ts](file:///C:/Users/Punma/Desktop/AGV/family-shop-pos/src/app/api/webhook/bank-notification/route.ts) | ดักจับยอดเงินเข้าจาก `com.bbl.mobilebanking` และ `com.bangkokbank.mobilebanking` บันทึกลง Supabase + แจ้งเตือน Telegram |
| **ไฟล์ Template MacroDroid** | [ZeroTokenPOS_BankWebhook.macro](file:///C:/Users/Punma/Desktop/AGV/family-shop-pos/public/ZeroTokenPOS_BankWebhook.macro) | ไฟล์พร้อม Import เข้าแอป MacroDroid บนมือถือ |
| **สคริปต์ตั้งค่ามือถือผ่าน ADB** | [setup-android-adb.ps1](file:///C:/Users/Punma/Desktop/AGV/family-shop-pos/setup-android-adb.ps1) | สคริปต์ PowerShell สำหรับตั้งค่า Whitelist แบตเตอรี่และสิทธิ์อ่านแจ้งเตือนผ่านสาย USB |

---

## 📱 3. ข้อมูลเครื่อง POS หน้าร้านที่ปรับแต่งแล้ว (ADB Optimization)

* **รุ่นเครื่อง:** realme 5 Pro (`RMX1971`, Serial: `dbf390f3`)
* **สเปก:** Snapdragon 712, RAM 8 GB (ว่างพร้อมใช้งาน ~4.81 GB หลังทำ Safe Debloat), ROM 128 GB (ว่าง 76 GB), แบตเตอรี่ 4,050 mAh สุขภาพดี (`Good`)
* **การปรับแต่งที่ทำเสร็จแล้ว:**
  1. **Safe Debloat:** ปิดแอปขยะติดเครื่องและบริการโฆษณาของ Realme/ColorOS ไปแล้ว 20 รายการ + ถอดแอปขยะออกจาก Battery Whitelist
  2. **Speed Optimization:** รัน `cmd package bg-dexopt-job` จัดเรียงโค้ดแอปทั้งเครื่องเรียบร้อยแล้ว
  3. **Battery Whitelist:** เพิ่ม `com.bbl.mobilebanking` และ `com.arlosoft.macrodroid` เข้า `deviceidle whitelist` แล้ว
  4. **Notification Listener:** เปิดสิทธิ์อ่านแจ้งเตือนให้ `com.arlosoft.macrodroid` ทั้ง 2 เซอร์วิส (`NotificationService` & `NotificationServiceOreo`) และ Import ไฟล์ `ZeroTokenPOS_BankWebhook.macro` เรียบร้อยแล้ว

---

## 🔗 4. ค่าพารามิเตอร์สำหรับ Webhook ธนาคารกรุงเทพ

* **Webhook URL (`POST`):**
  ```text
  https://zero-token-pos.vercel.app/api/webhook/bank-notification
  ```
* **JSON Body (`application/json`):**
  ```json
  {"secret":"shop1234","title":"{not_title}","text":"{notification}","package":"{not_app_package}"}
  ```
