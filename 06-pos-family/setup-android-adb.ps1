# สคริปต์ตั้งค่าเครื่อง POS (Realme/Android) + แอปธนาคารกรุงเทพ + MacroDroid อัตโนมัติผ่าน ADB
Write-Host "1. ตรวจสอบอุปกรณ์ Android ที่เชื่อมต่อผ่าน ADB..." -ForegroundColor Cyan
adb devices -l

Write-Host "2. เพิ่มแอปธนาคารกรุงเทพ และ MacroDroid เข้า Whitelist แบตเตอรี่ (ป้องกันระบบสั่งหลับ)..." -ForegroundColor Cyan
adb shell cmd deviceidle whitelist +com.bangkokbank.mcpro
adb shell cmd deviceidle whitelist +com.bangkokbank.merchantpro
adb shell cmd deviceidle whitelist +com.bbl.mobilebanking
adb shell cmd deviceidle whitelist +com.bangkokbank.mobilebanking
adb shell cmd deviceidle whitelist +com.arlosoft.macrodroid
adb shell cmd deviceidle whitelist +com.zerotokenpos.notifier

Write-Host "3. เปิดสิทธิ์ Notification Listener ให้แอป MacroDroid ทั้ง 2 เซอร์วิส..." -ForegroundColor Cyan
adb shell cmd notification allow_listener com.arlosoft.macrodroid/com.arlosoft.macrodroid.triggers.services.NotificationService
adb shell cmd notification allow_listener com.arlosoft.macrodroid/com.arlosoft.macrodroid.triggers.services.NotificationServiceOreo

Write-Host "4. ส่งไฟล์ตั้งค่า ZeroTokenPOS_BankWebhook.macro เข้าไปยังโฟลเดอร์ Download บนมือถือ..." -ForegroundColor Cyan
adb push "$PSScriptRoot\public\ZeroTokenPOS_BankWebhook.macro" /sdcard/Download/ZeroTokenPOS_BankWebhook.macro

Write-Host "5. เปิดหน้าช่วยตั้งค่าด่วน /macrodroid บนหน้าจอมือถือ..." -ForegroundColor Cyan
adb shell am start -a android.intent.action.VIEW -d "https://zero-token-pos.vercel.app/macrodroid"

Write-Host "เสร็จสมบูรณ์! ไฟล์ตั้งค่าอยู่ที่ /sdcard/Download/ZeroTokenPOS_BankWebhook.macro บนมือถือแล้ว" -ForegroundColor Green
