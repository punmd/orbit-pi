'use client';

import React, { useEffect, useState, useRef } from 'react';
import {
  Settings,
  Save,
  Smartphone,
  Copy,
  Check,
  Sparkles,
  Volume2,
  CheckCircle2,
  Loader2,
  ShieldCheck,
  Download,
  ExternalLink,
  Upload,
  QrCode,
  AlertCircle,
  Eye,
  EyeOff,
  Lock,
  ArrowLeft,
} from 'lucide-react';
import Link from 'next/link';
import { QRCodeSVG } from 'qrcode.react';
import { supabase } from '@/lib/supabase';
import { speakPaymentReceived } from '@/lib/speech';
import {
  isEmvcoPayload,
  formatPromptPayDisplay,
  generatePosQrPayload,
} from '@/lib/emvco';

// Official Bangkok Bank Merchant Pro QR EMVCo payload (Merchant ID: 3441756)
const DETECTED_BBL_EMVCO_PAYLOAD =
  '00020101021130820016A000000677010112011501075360003740602150060000034417560320261227L600000000000053037645802TH5911Meedech fam62200716E576903B58838CE463046242';

export default function SettingsPage() {
  const [shopName, setShopName] = useState<string>('ร้านค้าครอบครัว');
  const [promptpayId, setPromptpayId] = useState<string>(DETECTED_BBL_EMVCO_PAYLOAD);
  const [webhookSecret, setWebhookSecret] = useState<string>('shop1234');
  const [originUrl, setOriginUrl] = useState<string>('https://zero-token-pos.vercel.app');

  const [isSaving, setIsSaving] = useState<boolean>(false);
  const [saveMessage, setSaveMessage] = useState<{
    type: 'success' | 'error';
    text: string;
  } | null>(null);

  // QR Upload & Decoding State
  const fileInputRef = useRef<HTMLInputElement>(null);
  const [isDecodingQr, setIsDecodingQr] = useState<boolean>(false);
  const [decodeStatus, setDecodeStatus] = useState<{
    type: 'success' | 'error';
    text: string;
  } | null>(null);

  // Webhook Test Simulator State
  const [testAmount, setTestAmount] = useState<string>('150.00');
  const [testType, setTestType] = useState<'income' | 'expense'>('income');
  const [testBank, setTestBank] = useState<string>('Bangkok Bank');
  const [isTestingWebhook, setIsTestingWebhook] = useState<boolean>(false);
  const [testResult, setTestResult] = useState<{
    ok: boolean;
    message: string;
  } | null>(null);

  const [copiedUrl, setCopiedUrl] = useState<boolean>(false);
  const [copiedJson, setCopiedJson] = useState<boolean>(false);
  const [showSecret, setShowSecret] = useState<boolean>(false);

  // Admin Gate state (uses shop's webhook_secret so storefront staff cannot accidentally edit settings)
  const [isUnlocked, setIsUnlocked] = useState<boolean>(false);
  const [pinInput, setPinInput] = useState<string>('');
  const [pinError, setPinError] = useState<string>('');
  const [settingsLoaded, setSettingsLoaded] = useState<boolean>(false);

  useEffect(() => {
    if (
      typeof window !== 'undefined' &&
      !window.location.origin.includes('localhost')
    ) {
      setOriginUrl(window.location.origin);
    }

    async function loadShopSettings() {
      const { data } = await supabase
        .from('shop_settings')
        .select('*')
        .eq('id', 1)
        .maybeSingle();

      if (data) {
        setShopName(data.shop_name || 'ร้านค้าครอบครัว');
        setPromptpayId(data.promptpay_id || DETECTED_BBL_EMVCO_PAYLOAD);
        setWebhookSecret(data.webhook_secret || 'shop1234');
      }
      if (typeof window !== 'undefined' && sessionStorage.getItem('pos_admin_unlocked') === '1') {
        setIsUnlocked(true);
      }
      setSettingsLoaded(true);
    }

    loadShopSettings();
  }, []);

  const handleUnlockAdmin = (e: React.FormEvent) => {
    e.preventDefault();
    const expected = (webhookSecret || 'shop1234').trim();
    if (pinInput.trim() === expected) {
      setIsUnlocked(true);
      setPinError('');
      setPinInput('');
      if (typeof window !== 'undefined') {
        sessionStorage.setItem('pos_admin_unlocked', '1');
      }
    } else {
      setPinError('รหัสผู้ดูแลไม่ถูกต้อง กรุณาลองใหม่');
    }
  };

  const handleLockAdmin = () => {
    setIsUnlocked(false);
    if (typeof window !== 'undefined') {
      sessionStorage.removeItem('pos_admin_unlocked');
    }
  };

  const handleQrFileUpload = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;

    setIsDecodingQr(true);
    setDecodeStatus(null);

    try {
      // Dynamically import Html5Qrcode to avoid SSR build errors
      const { Html5Qrcode } = await import('html5-qrcode');
      const html5QrCode = new Html5Qrcode('qr-reader-hidden-settings');

      const decodedText = await html5QrCode.scanFile(file, true);
      html5QrCode.clear();

      if (decodedText) {
        setPromptpayId(decodedText.trim());
        setDecodeStatus({
          type: 'success',
          text: `สแกนสำเร็จ! ถอดรหัสข้อความ EMVCo ได้ (${decodedText.length} ตัวอักษร) พร้อมใช้งานทันที`,
        });
      } else {
        setDecodeStatus({
          type: 'error',
          text: 'ไม่พบ QR Code ในไฟล์รูปภาพ กรุณาลองใช้รูปภาพที่ชัดเจนขึ้น',
        });
      }
    } catch (err: unknown) {
      setDecodeStatus({
        type: 'error',
        text: `เกิดข้อผิดพลาดในการอ่านรูป: ${
          err instanceof Error ? err.message : String(err)
        }`,
      });
    } finally {
      setIsDecodingQr(false);
      if (fileInputRef.current) {
        fileInputRef.current.value = '';
      }
    }
  };

  const applyPresetBblPayload = () => {
    setPromptpayId(DETECTED_BBL_EMVCO_PAYLOAD);
    setDecodeStatus({
      type: 'success',
      text: 'โหลดรหัส QR ร้านค้า Bangkok Bank Merchant Pro (รหัส 3441756) เรียบร้อยแล้ว อย่าลืมกดบันทึกด้านล่าง',
    });
  };

  const handleSaveSettings = async (e: React.FormEvent) => {
    e.preventDefault();
    setSaveMessage(null);

    const trimmedPromptPay = promptpayId.trim();
    const isEmvco = isEmvcoPayload(trimmedPromptPay);
    let finalPromptPayId = trimmedPromptPay;

    if (!isEmvco) {
      const cleanedPromptPay = trimmedPromptPay.replace(/[^0-9]/g, '');
      if (
        cleanedPromptPay.length !== 10 &&
        cleanedPromptPay.length !== 13 &&
        cleanedPromptPay.length !== 15
      ) {
        setSaveMessage({
          type: 'error',
          text: 'กรุณากรอกรหัส EMVCo จาก QR ธนาคาร (ขึ้นต้นด้วย 000201) หรือเบอร์พร้อมเพย์ (10 หลัก) หรือเลขบัตรประชาชน (13 หลัก)',
        });
        return;
      }
      finalPromptPayId = cleanedPromptPay;
    }

    setIsSaving(true);
    try {
      const payload = {
        id: 1,
        shop_name: shopName.trim() || 'ร้านค้าครอบครัว',
        promptpay_id: finalPromptPayId,
        webhook_secret: webhookSecret.trim() || 'shop1234',
        updated_at: new Date().toISOString(),
      };

      const { error } = await supabase
        .from('shop_settings')
        .upsert([payload], { onConflict: 'id' });

      if (error) {
        setSaveMessage({
          type: 'error',
          text: `บันทึกไม่สำเร็จ: ${error.message}`,
        });
      } else {
        setPromptpayId(finalPromptPayId);
        setSaveMessage({
          type: 'success',
          text: 'บันทึกข้อมูลร้านค้าและรูปแบบรับเงินพร้อมเพย์เรียบร้อยแล้ว!',
        });
      }
    } catch (err: unknown) {
      setSaveMessage({
        type: 'error',
        text: err instanceof Error ? err.message : String(err),
      });
    } finally {
      setIsSaving(false);
    }
  };

  const webhookEndpoint = `${originUrl}/api/webhook/bank-notification`;

  const macroDroidSampleJson = `{"secret":"${webhookSecret || 'shop1234'}","title":"{not_title}","text":"{notification}","package":"{not_app_package}"}`;

  const handleCopyText = async (text: string, type: 'url' | 'json') => {
    try {
      await navigator.clipboard.writeText(text);
      if (type === 'url') {
        setCopiedUrl(true);
        setTimeout(() => setCopiedUrl(false), 2000);
      } else {
        setCopiedJson(true);
        setTimeout(() => setCopiedJson(false), 2000);
      }
    } catch {
      // Fallback
    }
  };

  const handleTestWebhook = async () => {
    setIsTestingWebhook(true);
    setTestResult(null);

    const amt = parseFloat(testAmount) || 150;
    const formattedAmt = amt.toLocaleString('en-US', {
      minimumFractionDigits: 2,
      maximumFractionDigits: 2,
    });

    const isIncome = testType === 'income';
    const sampleNotificationText = isIncome
      ? testBank === 'Bangkok Bank'
        ? `เงินเข้า ${formattedAmt} บ. เข้าบัญชี xxx-x-x8899-x`
        : `รายการเงินเข้า ${formattedAmt} บาท เข้าบัญชี xxx-x-x8899-x (${testBank})`
      : testBank === 'Bangkok Bank'
      ? `โอนเงิน ${formattedAmt} บ. ไปยัง ร้านค้าขายส่งวัตถุดิบ เข้าบัญชี xxx`
      : `โอนเงินสำเร็จ ${formattedAmt} บาท ไปยัง ร้านค้าขายส่งวัตถุดิบ (${testBank})`;

    try {
      const res = await fetch('/api/webhook/bank-notification', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          secret: webhookSecret || 'shop1234',
          title: testBank,
          text: sampleNotificationText,
          package:
            testBank === 'Bangkok Bank'
              ? isIncome
                ? 'com.bangkokbank.mcpro'
                : 'com.bbl.mobilebanking'
              : 'com.kasikorn.retail.mbanking.wap',
        }),
      });

      const data = await res.json();

      if (res.ok && data.ok) {
        if (isIncome) {
          // Play speech for incoming money only
          speakPaymentReceived(amt);
        }

        setTestResult({
          ok: true,
          message: isIncome
            ? `ทดสอบเงินเข้าสำเร็จ! บันทึกยอดขาย +${formattedAmt} บาท, ขานเสียงลำโพงภาษาไทย และส่งแจ้งเตือน Telegram (🟢)`
            : `ทดสอบเงินออกสำเร็จ! บันทึกเป็นรายจ่าย -${formattedAmt} บาท ลงหน้ารายจ่าย/แดชบอร์ดอัตโนมัติ (ไม่รบกวนเสียงลำโพง) และส่งแจ้งเตือน Telegram (🔴)`,
        });
      } else {
        setTestResult({
          ok: false,
          message: `เกิดข้อผิดพลาด: ${data.error || 'ไม่สามารถยิง Webhook ได้'}`,
        });
      }
    } catch (err: unknown) {
      setTestResult({
        ok: false,
        message: err instanceof Error ? err.message : String(err),
      });
    } finally {
      setIsTestingWebhook(false);
    }
  };

  const isCurrentEmvco = isEmvcoPayload(promptpayId);
  const previewPayload = generatePosQrPayload(promptpayId, 150.0);

  if (!isUnlocked) {
    return (
      <div className="max-w-md mx-auto pt-6 space-y-4">
        <Link
          href="/"
          className="inline-flex items-center gap-1.5 text-xs font-bold text-slate-600 hover:text-slate-900 bg-white px-3.5 py-2 rounded-xl border border-slate-200 shadow-sm transition"
        >
          <ArrowLeft className="w-4 h-4" /> กลับไปหน้าร้าน POS
        </Link>

        <form
          onSubmit={handleUnlockAdmin}
          className="bg-white rounded-3xl p-6 shadow-sm border border-slate-200/80 space-y-4 text-center"
        >
          <div className="w-14 h-14 mx-auto rounded-2xl bg-slate-900 text-white flex items-center justify-center shadow-md">
            <Lock className="w-7 h-7" />
          </div>
          <div>
            <h1 className="font-bold text-base text-slate-900">
              ตั้งค่าระบบ (สำหรับผู้ดูแลร้าน)
            </h1>
            <p className="text-xs text-slate-500 mt-1">
              กรอกรหัสผู้ดูแลเพื่อเข้าแก้ไข QR ร้านค้า, Webhook และตั้งค่าการเชื่อมต่อ
            </p>
          </div>

          <input
            type="password"
            required
            autoFocus
            value={pinInput}
            onChange={(e) => {
              setPinInput(e.target.value);
              setPinError('');
            }}
            placeholder="กรอกรหัสผู้ดูแล (Webhook Secret)"
            className="w-full px-4 py-3 rounded-xl border border-slate-300 text-center font-mono text-sm focus:outline-none focus:ring-2 focus:ring-emerald-500"
          />

          {pinError && (
            <div className="p-2.5 rounded-xl bg-rose-50 border border-rose-200 text-rose-700 text-xs font-semibold">
              {pinError}
            </div>
          )}

          <button
            type="submit"
            disabled={!settingsLoaded}
            className="w-full py-3 rounded-2xl bg-emerald-600 hover:bg-emerald-700 disabled:opacity-50 text-white font-bold text-sm shadow-md transition active:scale-95"
          >
            ปลดล็อกเข้าหน้าตั้งค่า
          </button>
        </form>
      </div>
    );
  }

  return (
    <div className="space-y-4">
      {/* Hidden container for Html5Qrcode DOM requirements */}
      <div id="qr-reader-hidden-settings" style={{ display: 'none' }} />

      {/* SEPARATE ADMIN TOP BAR */}
      <div className="flex items-center justify-between gap-2">
        <Link
          href="/"
          className="inline-flex items-center gap-1.5 text-xs font-bold text-slate-700 hover:text-slate-900 bg-white px-3.5 py-2 rounded-xl border border-slate-200 shadow-sm transition"
        >
          <ArrowLeft className="w-4 h-4" /> กลับไปหน้าร้าน POS
        </Link>
        <button
          type="button"
          onClick={handleLockAdmin}
          className="inline-flex items-center gap-1.5 text-xs font-bold text-rose-700 bg-rose-50 hover:bg-rose-100 px-3.5 py-2 rounded-xl border border-rose-200 transition"
        >
          <Lock className="w-3.5 h-3.5" /> ล็อกหน้าตั้งค่า
        </button>
      </div>

      {/* HEADER */}
      <header className="bg-white rounded-2xl p-4 shadow-sm border border-slate-200/80 flex items-center gap-3">
        <div className="w-11 h-11 rounded-2xl bg-slate-900 text-white flex items-center justify-center shadow-md">
          <Settings className="w-6 h-6" />
        </div>
        <div>
          <h1 className="font-bold text-slate-900 text-base">
            ตั้งค่าร้านค้า & ระบบรับเงินอัตโนมัติ
          </h1>
          <p className="text-xs text-slate-500">
            QR ธนาคารกรุงเทพ (EMVCo มาตรฐานปลอดภัย ไม่ต้องใช้เลขบัตร ปชช.) และ Webhook
          </p>
        </div>
      </header>

      {/* 1. SHOP & PROMPTPAY SETTINGS FORM */}
      <form
        onSubmit={handleSaveSettings}
        className="bg-white rounded-3xl p-5 shadow-sm border border-slate-200/80 space-y-4"
      >
        <h2 className="font-bold text-sm text-slate-900 flex items-center gap-2">
          <span>🏪 ข้อมูลหน้าร้านและพร้อมเพย์ (ตาราง shop_settings)</span>
        </h2>

        <div className="space-y-1.5">
          <label className="block text-xs font-bold text-slate-700">
            ชื่อร้านค้า (`shop_name`)
          </label>
          <input
            type="text"
            required
            value={shopName}
            onChange={(e) => setShopName(e.target.value)}
            placeholder="เช่น ร้านค้าครอบครัวมีเดช"
            className="w-full px-4 py-3 rounded-xl border border-slate-300 text-sm font-semibold focus:outline-none focus:ring-2 focus:ring-emerald-500"
          />
        </div>

        {/* PROMPTPAY / EMVCO FIELD WITH QR UPLOADER */}
        <div className="space-y-2.5 bg-slate-50 p-4 rounded-2xl border border-slate-200">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <label className="block text-xs font-bold text-slate-800">
              รหัสรับเงินพร้อมเพย์ หรือ ข้อความ EMVCo QR (`promptpay_id`)
            </label>
            {isCurrentEmvco ? (
              <span className="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full bg-emerald-100 text-emerald-800 text-[11px] font-bold">
                <ShieldCheck className="w-3.5 h-3.5" /> EMVCo ธ.กรุงเทพ ปลอดภัยสูงสุด
              </span>
            ) : (
              <span className="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full bg-slate-200 text-slate-700 text-[11px] font-semibold">
                เบอร์โทร/เลขประจำตัว
              </span>
            )}
          </div>

          <textarea
            required
            rows={3}
            value={promptpayId}
            onChange={(e) => setPromptpayId(e.target.value)}
            placeholder="000201... (รหัส EMVCo จาก QR ธนาคาร) หรือ 0812345678"
            className="w-full px-3.5 py-2.5 rounded-xl border border-slate-300 text-xs font-mono font-semibold text-emerald-800 focus:outline-none focus:ring-2 focus:ring-emerald-500"
          />

          <div className="flex items-center justify-between text-[11px] text-slate-500">
            <span>แสดงผลบน POS: <strong>{formatPromptPayDisplay(promptpayId)}</strong></span>
            <span>ความยาว: {promptpayId.length} ตัวอักษร</span>
          </div>

          {/* Upload Button & Quick Preset */}
          <div className="flex flex-wrap items-center gap-2 pt-1">
            <input
              type="file"
              ref={fileInputRef}
              accept="image/*"
              onChange={handleQrFileUpload}
              className="hidden"
            />

            <button
              type="button"
              disabled={isDecodingQr}
              onClick={() => fileInputRef.current?.click()}
              className="px-3.5 py-2 rounded-xl bg-indigo-600 hover:bg-indigo-700 text-white font-bold text-xs inline-flex items-center gap-1.5 shadow-sm transition active:scale-95 disabled:opacity-50"
            >
              {isDecodingQr ? (
                <>
                  <Loader2 className="w-3.5 h-3.5 animate-spin" />
                  กำลังถอดรหัสรูปภาพ...
                </>
              ) : (
                <>
                  <Upload className="w-3.5 h-3.5" />
                  📷 สแกน/อัปโหลดรูป QR จากแอปธนาคาร
                </>
              )}
            </button>

            <button
              type="button"
              onClick={applyPresetBblPayload}
              className="px-3.5 py-2 rounded-xl bg-white hover:bg-slate-100 text-slate-800 border border-slate-300 font-semibold text-xs inline-flex items-center gap-1.5 transition active:scale-95"
            >
              <Sparkles className="w-3.5 h-3.5 text-amber-500" />
              ⚡ ใช้ QR ร้านค้า Merchant Pro (รหัส 3441756)
            </button>
          </div>

          {decodeStatus && (
            <div
              className={`p-3 rounded-xl text-xs font-semibold flex items-center gap-2 ${
                decodeStatus.type === 'success'
                  ? 'bg-emerald-50 border border-emerald-300 text-emerald-800'
                  : 'bg-rose-50 border border-rose-300 text-rose-800'
              }`}
            >
              {decodeStatus.type === 'success' ? (
                <CheckCircle2 className="w-4 h-4 shrink-0" />
              ) : (
                <AlertCircle className="w-4 h-4 shrink-0" />
              )}
              <span>{decodeStatus.text}</span>
            </div>
          )}

          {/* LIVE PREVIEW OF GENERATED QR */}
          <div className="mt-3 p-3.5 bg-white rounded-xl border border-slate-200 flex flex-col sm:flex-row items-center gap-4">
            <div className="p-2 bg-white rounded-xl border border-slate-200 shadow-sm shrink-0">
              <QRCodeSVG value={previewPayload} size={90} level="M" />
            </div>
            <div className="text-xs text-slate-600 space-y-1">
              <p className="font-bold text-slate-900 flex items-center gap-1.5">
                <QrCode className="w-4 h-4 text-emerald-600" />
                ตัวอย่าง QR Code ที่สร้างอัตโนมัติ (Dynamic 150.00 บาท)
              </p>
              <p className="text-[11px] text-slate-500">
                ระบบจะนำรหัสนี้ไปแปลงเป็น Dynamic QR ฝังยอดเงินแบบ Real-time โดยคำนวณ CRC16 ใหม่ท้ายสตริงอย่างถูกต้องตามมาตรฐาน EMVCo ของธนาคารแห่งประเทศไทย
              </p>
            </div>
          </div>
        </div>

        <div className="space-y-1.5">
          <label className="flex items-center gap-1.5 text-xs font-bold text-slate-700">
            <ShieldCheck className="w-4 h-4 text-emerald-600" />
            รหัสลับ Webhook (`webhook_secret`)
          </label>
          <div className="relative">
            <input
              type={showSecret ? 'text' : 'password'}
              required
              value={webhookSecret}
              onChange={(e) => setWebhookSecret(e.target.value)}
              placeholder="shop1234"
              className="w-full px-4 py-2.5 pr-11 rounded-xl border border-slate-300 text-sm font-mono focus:outline-none focus:ring-2 focus:ring-emerald-500"
            />
            <button
              type="button"
              onClick={() => setShowSecret((prev) => !prev)}
              className="absolute right-2.5 top-1/2 -translate-y-1/2 p-1.5 text-slate-500 hover:text-slate-800 transition"
              title={showSecret ? 'ซ่อนรหัสลับ' : 'แสดงรหัสลับ'}
            >
              {showSecret ? <EyeOff className="w-4 h-4" /> : <Eye className="w-4 h-4" />}
            </button>
          </div>
        </div>

        {saveMessage && (
          <div
            className={`p-3.5 rounded-2xl text-xs font-semibold flex items-center gap-2 ${
              saveMessage.type === 'success'
                ? 'bg-emerald-50 border border-emerald-300 text-emerald-800'
                : 'bg-rose-50 border border-rose-300 text-rose-800'
            }`}
          >
            <CheckCircle2 className="w-4 h-4 shrink-0" />
            <span>{saveMessage.text}</span>
          </div>
        )}

        <button
          type="submit"
          disabled={isSaving}
          className="w-full py-3.5 rounded-2xl bg-emerald-600 hover:bg-emerald-700 text-white font-bold text-sm flex items-center justify-center gap-2 shadow-md shadow-emerald-600/20 transition active:scale-95"
        >
          {isSaving ? (
            <>
              <Loader2 className="w-4 h-4 animate-spin" />
              กำลังบันทึกการตั้งค่า...
            </>
          ) : (
            <>
              <Save className="w-4 h-4" />
              บันทึกการตั้งค่าร้านค้า
            </>
          )}
        </button>
      </form>

      {/* 2. TEST WEBHOOK SIMULATOR */}
      <section className="bg-gradient-to-br from-emerald-900 to-slate-900 text-white rounded-3xl p-5 shadow-lg space-y-4">
        <div className="flex items-start justify-between gap-3">
          <div>
            <span className="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full bg-emerald-500/20 text-emerald-300 text-[11px] font-bold mb-1">
              <Sparkles className="w-3.5 h-3.5" /> ทดสอบระบบได้ทันที
            </span>
            <h2 className="font-bold text-base">
              จำลองการยิงแจ้งเตือนเงินเข้า (Test Webhook)
            </h2>
            <p className="text-xs text-slate-300 mt-0.5">
              กดปุ่มด้านล่างเพื่อจำลองเหตุการณ์เงินเข้าจากธนาคาร ทดสอบทั้งการบันทึกฐานข้อมูล เสียงพูดภาษาไทย และการส่งข้อความเข้ากลุ่ม Telegram
            </p>
          </div>
        </div>

        <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
          <div>
            <label className="block text-[11px] font-semibold text-emerald-200 mb-1">
              ประเภทการทดสอบ
            </label>
            <select
              value={testType}
              onChange={(e) => setTestType(e.target.value as 'income' | 'expense')}
              className="w-full px-3.5 py-2.5 rounded-xl bg-slate-800 border border-white/20 text-white font-semibold text-xs focus:outline-none"
            >
              <option value="income">🟢 เงินเข้า (รายรับหน้าร้าน)</option>
              <option value="expense">🔴 เงินออก (รายจ่ายซื้อของ)</option>
            </select>
          </div>

          <div>
            <label className="block text-[11px] font-semibold text-emerald-200 mb-1">
              ยอดเงินจำลอง (บาท)
            </label>
            <input
              type="number"
              step="0.01"
              value={testAmount}
              onChange={(e) => setTestAmount(e.target.value)}
              className="w-full px-3.5 py-2.5 rounded-xl bg-white/10 border border-white/20 text-white font-bold text-sm focus:outline-none focus:ring-2 focus:ring-emerald-400"
            />
          </div>

          <div>
            <label className="block text-[11px] font-semibold text-emerald-200 mb-1">
              แอปธนาคารจำลอง
            </label>
            <select
              value={testBank}
              onChange={(e) => setTestBank(e.target.value)}
              className="w-full px-3.5 py-2.5 rounded-xl bg-slate-800 border border-white/20 text-white font-semibold text-xs focus:outline-none"
            >
              <option value="Bangkok Bank">Bangkok Bank (ธนาคารกรุงเทพ)</option>
              <option value="K PLUS">K PLUS (กสิกรไทย)</option>
              <option value="SCB EASY">SCB EASY (ไทยพาณิชย์)</option>
              <option value="Krungthai NEXT">Krungthai NEXT (กรุงไทย)</option>
              <option value="LINE BK">LINE BK</option>
            </select>
          </div>
        </div>

        {testResult && (
          <div
            className={`p-3.5 rounded-2xl text-xs font-medium ${
              testResult.ok
                ? 'bg-emerald-500/20 border border-emerald-400/40 text-emerald-100'
                : 'bg-rose-500/20 border border-rose-400/40 text-rose-100'
            }`}
          >
            {testResult.message}
          </div>
        )}

        <button
          type="button"
          disabled={isTestingWebhook}
          onClick={handleTestWebhook}
          className="w-full py-4 rounded-2xl bg-emerald-500 hover:bg-emerald-400 text-slate-950 font-extrabold text-sm flex items-center justify-center gap-2 shadow-lg shadow-emerald-500/25 transition active:scale-95"
        >
          {isTestingWebhook ? (
            <>
              <Loader2 className="w-5 h-5 animate-spin" />
              กำลังจำลองการยิงแจ้งเตือนเงินเข้า...
            </>
          ) : (
            <>
              <Volume2 className="w-5 h-5" />
              จำลองการยิงแจ้งเตือนเงินเข้า (Test Webhook + เสียงพูด + Telegram)
            </>
          )}
        </button>
      </section>

      {/* 3. MACRODROID ANDROID SETUP GUIDE */}
      <section className="bg-white rounded-3xl p-5 shadow-sm border border-slate-200/80 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-2.5">
          <div className="flex items-center gap-2.5">
            <Smartphone className="w-5 h-5 text-indigo-600" />
            <div>
              <h2 className="font-bold text-sm text-slate-900">
                การตั้งค่าแอป MacroDroid บน Android (1-Click Import)
              </h2>
              <p className="text-xs text-slate-500">
                ดาวน์โหลดไฟล์ตั้งค่า .macro เพื่อนำเข้าแอป MacroDroid ได้ทันที หรือคัดลอกค่าด้านล่าง
              </p>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <Link
              href="/macrodroid"
              className="px-4 py-2.5 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white font-bold text-xs inline-flex items-center gap-1.5 shadow-sm transition active:scale-95"
            >
              <ExternalLink className="w-4 h-4" />
              เปิดหน้าช่วยตั้งค่าด่วน (/macrodroid)
            </Link>

            <a
              href={`/api/macrodroid-config?secret=${encodeURIComponent(
                webhookSecret || 'shop1234'
              )}&webhook=${encodeURIComponent(webhookEndpoint)}`}
              download="ZeroTokenPOS_BankWebhook.macro"
              className="px-4 py-2.5 rounded-xl bg-indigo-600 hover:bg-indigo-700 text-white font-bold text-xs inline-flex items-center gap-1.5 shadow-sm transition active:scale-95"
            >
              <Download className="w-4 h-4" />
              ดาวน์โหลดไฟล์ตั้งค่า MacroDroid (.macro)
            </a>
          </div>
        </div>

        {/* Webhook URL */}
        <div className="space-y-1.5">
          <div className="flex items-center justify-between">
            <span className="text-xs font-bold text-slate-700">
              1. Webhook URL (Method: POST)
            </span>
            <button
              type="button"
              onClick={() => handleCopyText(webhookEndpoint, 'url')}
              className="text-xs font-semibold text-indigo-600 hover:text-indigo-700 inline-flex items-center gap-1"
            >
              {copiedUrl ? (
                <>
                  <Check className="w-3.5 h-3.5 text-emerald-600" /> คัดลอกแล้ว
                </>
              ) : (
                <>
                  <Copy className="w-3.5 h-3.5" /> คัดลอก URL
                </>
              )}
            </button>
          </div>
          <div className="p-3 rounded-xl bg-slate-900 text-emerald-400 font-mono text-xs break-all">
            {webhookEndpoint}
          </div>
        </div>

        {/* Sample JSON Body */}
        <div className="space-y-1.5">
          <div className="flex items-center justify-between">
            <span className="text-xs font-bold text-slate-700">
              2. ตัวอย่าง JSON Body (Content-Type: application/json)
            </span>
            <button
              type="button"
              onClick={() => handleCopyText(macroDroidSampleJson, 'json')}
              className="text-xs font-semibold text-indigo-600 hover:text-indigo-700 inline-flex items-center gap-1"
            >
              {copiedJson ? (
                <>
                  <Check className="w-3.5 h-3.5 text-emerald-600" /> คัดลอกแล้ว
                </>
              ) : (
                <>
                  <Copy className="w-3.5 h-3.5" /> คัดลอก JSON
                </>
              )}
            </button>
          </div>
          <pre className="p-3.5 rounded-xl bg-slate-900 text-sky-300 font-mono text-xs overflow-x-auto">
            {macroDroidSampleJson}
          </pre>
        </div>
      </section>
    </div>
  );
}
