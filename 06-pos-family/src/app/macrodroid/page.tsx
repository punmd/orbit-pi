'use client';

import React, { useState } from 'react';
import Link from 'next/link';
import {
  Smartphone,
  Copy,
  Check,
  Download,
  CheckCircle2,
  ArrowLeft,
  Send,
  Loader2,
  ShieldCheck,
  Zap,
} from 'lucide-react';
import { speakPaymentReceived } from '@/lib/speech';

const DEFAULT_WEBHOOK_URL =
  'https://zero-token-pos.vercel.app/api/webhook/bank-notification';
const DEFAULT_SECRET = 'shop1234';

export default function MacroDroidQuickSetupPage() {
  const [webhookUrl, setWebhookUrl] = useState<string>(DEFAULT_WEBHOOK_URL);
  const [secret, setSecret] = useState<string>(DEFAULT_SECRET);

  const [copiedUrl, setCopiedUrl] = useState<boolean>(false);
  const [copiedJson, setCopiedJson] = useState<boolean>(false);
  const [copiedCompactJson, setCopiedCompactJson] = useState<boolean>(false);

  const [isTesting, setIsTesting] = useState<boolean>(false);
  const [testStatus, setTestStatus] = useState<{
    ok: boolean;
    message: string;
  } | null>(null);

  const compactJsonBody = `{"secret":"${secret || 'shop1234'}","title":"{not_title}","text":"{notification}","package":"{not_app_package}"}`;

  const formattedJsonBody = JSON.stringify(
    {
      secret: secret || 'shop1234',
      title: '{not_title}',
      text: '{notification}',
      package: '{not_app_package}',
    },
    null,
    2
  );

  const handleCopy = async (
    text: string,
    target: 'url' | 'json' | 'compact'
  ) => {
    try {
      await navigator.clipboard.writeText(text);
      if (target === 'url') {
        setCopiedUrl(true);
        setTimeout(() => setCopiedUrl(false), 2000);
      } else if (target === 'compact') {
        setCopiedCompactJson(true);
        setTimeout(() => setCopiedCompactJson(false), 2000);
      } else {
        setCopiedJson(true);
        setTimeout(() => setCopiedJson(false), 2000);
      }
    } catch {
      // Fallback copy for older mobile WebViews
      const textarea = document.createElement('textarea');
      textarea.value = text;
      document.body.appendChild(textarea);
      textarea.select();
      document.execCommand('copy');
      document.body.removeChild(textarea);
      if (target === 'url') {
        setCopiedUrl(true);
        setTimeout(() => setCopiedUrl(false), 2000);
      } else if (target === 'compact') {
        setCopiedCompactJson(true);
        setTimeout(() => setCopiedCompactJson(false), 2000);
      } else {
        setCopiedJson(true);
        setTimeout(() => setCopiedJson(false), 2000);
      }
    }
  };

  const handleQuickTest = async () => {
    setIsTesting(true);
    setTestStatus(null);
    try {
      const res = await fetch('/api/webhook/bank-notification', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          secret: secret || 'shop1234',
          title: 'Bangkok Bank',
          text: 'เงินเข้า 150.00 บ. เข้าบัญชี xxx-x-x8899-x',
          package: 'com.bbl.mobilebanking',
        }),
      });
      const data = await res.json();
      if (res.ok && data.ok) {
        speakPaymentReceived(150);
        setTestStatus({
          ok: true,
          message:
            'ยิงทดสอบสำเร็จ! บันทึกยอดเงินเข้า +150.00 บาท (Bangkok Bank) เรียบร้อยแล้ว',
        });
      } else {
        setTestStatus({
          ok: false,
          message: `ผิดพลาด: ${data.error || 'ไม่สามารถส่งข้อมูลได้'}`,
        });
      }
    } catch (err: unknown) {
      setTestStatus({
        ok: false,
        message: err instanceof Error ? err.message : String(err),
      });
    } finally {
      setIsTesting(false);
    }
  };

  return (
    <div className="space-y-4 pb-8">
      {/* HEADER */}
      <header className="bg-gradient-to-r from-indigo-900 via-slate-900 to-emerald-900 text-white rounded-3xl p-5 shadow-lg space-y-3">
        <div className="flex items-center justify-between">
          <Link
            href="/settings"
            className="inline-flex items-center gap-1.5 text-xs font-semibold text-indigo-200 hover:text-white transition"
          >
            <ArrowLeft className="w-4 h-4" />
            กลับไปหน้าตั้งค่า (/settings)
          </Link>
          <span className="inline-flex items-center gap-1 px-2.5 py-1 rounded-full bg-emerald-500/20 border border-emerald-400/30 text-emerald-300 text-[11px] font-bold">
            <Zap className="w-3.5 h-3.5" /> Quick Setup
          </span>
        </div>

        <div className="flex items-center gap-3">
          <div className="w-12 h-12 rounded-2xl bg-indigo-600 text-white flex items-center justify-center shadow-md shrink-0">
            <Smartphone className="w-6 h-6" />
          </div>
          <div>
            <h1 className="font-extrabold text-lg leading-tight">
              ตัวช่วยตั้งค่าด่วน MacroDroid (ธนาคารกรุงเทพ)
            </h1>
            <p className="text-xs text-slate-300 mt-0.5">
              ดักจับแจ้งเตือนเงินเข้าจาก <code className="text-emerald-300">com.bbl.mobilebanking</code> &amp;{' '}
              <code className="text-emerald-300">com.bangkokbank.mobilebanking</code>
            </p>
          </div>
        </div>
      </header>

      {/* 1. ONE-CLICK DOWNLOAD .MACRO TEMPLATE */}
      <section className="bg-indigo-50 rounded-3xl p-5 border-2 border-indigo-200 shadow-sm space-y-3">
        <div className="flex items-start justify-between gap-3">
          <div>
            <span className="inline-block px-2.5 py-0.5 rounded-md bg-indigo-600 text-white text-[10px] font-extrabold mb-1">
              วิธีที่เร็วที่สุด (แนะนำ)
            </span>
            <h2 className="font-bold text-slate-900 text-base">
              ดาวน์โหลดไฟล์ Template (.macro) เข้าแอปทันที
            </h2>
            <p className="text-xs text-slate-600 mt-0.5">
              กดปุ่มด้านล่างบนมือถือเครื่องที่มีแอป MacroDroid แล้วแตะเปิดไฟล์ที่ดาวน์โหลดมาเพื่อ Import อัตโนมัติ
            </p>
          </div>
        </div>

        <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5 pt-1">
          <a
            href={`/api/macrodroid-config?secret=${encodeURIComponent(
              secret || 'shop1234'
            )}&webhook=${encodeURIComponent(webhookUrl)}`}
            download="ZeroTokenPOS_BankWebhook.macro"
            className="w-full py-3.5 px-4 rounded-2xl bg-indigo-600 hover:bg-indigo-700 text-white font-extrabold text-xs flex items-center justify-center gap-2 shadow-md shadow-indigo-600/25 transition active:scale-95"
          >
            <Download className="w-4 h-4 shrink-0" />
            ดาวน์โหลดไฟล์ .macro (พร้อมใช้งานทันที)
          </a>

          <a
            href="/ZeroTokenPOS_BankWebhook.macro"
            download="ZeroTokenPOS_BankWebhook.macro"
            className="w-full py-3.5 px-4 rounded-2xl bg-white hover:bg-slate-50 text-indigo-700 border border-indigo-300 font-bold text-xs flex items-center justify-center gap-2 transition active:scale-95"
          >
            <Download className="w-4 h-4 shrink-0" />
            ลิงก์สำรอง (ไฟล์ Static .macro)
          </a>
        </div>
      </section>

      {/* 2. COPY URL & COPY JSON BODY */}
      <section className="bg-white rounded-3xl p-5 shadow-sm border border-slate-200/80 space-y-4">
        <h2 className="font-bold text-sm text-slate-900 flex items-center gap-2">
          <ShieldCheck className="w-5 h-5 text-emerald-600" />
          คัดลอกค่าสำหรับตั้งค่า HTTP Request (POST) ด้วยตัวเอง
        </h2>

        {/* Webhook URL Box */}
        <div className="space-y-2">
          <div className="flex items-center justify-between">
            <label className="text-xs font-bold text-slate-700">
              1. Webhook URL (Method: <span className="text-emerald-600">POST</span>)
            </label>
            <span className="text-[11px] text-slate-400 font-mono">
              Content-Type: application/json
            </span>
          </div>

          <div className="p-3.5 rounded-2xl bg-slate-900 text-emerald-400 font-mono text-xs break-all border border-slate-800">
            {webhookUrl}
          </div>

          <button
            type="button"
            onClick={() => handleCopy(webhookUrl, 'url')}
            className={`w-full py-3.5 rounded-2xl font-extrabold text-xs flex items-center justify-center gap-2 shadow-sm transition active:scale-95 ${
              copiedUrl
                ? 'bg-emerald-600 text-white'
                : 'bg-slate-900 hover:bg-slate-800 text-white'
            }`}
          >
            {copiedUrl ? (
              <>
                <Check className="w-4 h-4" />
                คัดลอก Webhook URL เรียบร้อยแล้ว!
              </>
            ) : (
              <>
                <Copy className="w-4 h-4" />
                กดปุ่มนี้เพื่อ Copy URL
              </>
            )}
          </button>
        </div>

        <hr className="border-slate-100" />

        {/* Compact JSON Body Box (Exact match requested) */}
        <div className="space-y-2">
          <div className="flex items-center justify-between">
            <label className="text-xs font-bold text-slate-700">
              2. JSON Body สำหรับวางในช่อง Content Body ของ MacroDroid
            </label>
          </div>

          <div className="p-3.5 rounded-2xl bg-slate-900 text-amber-300 font-mono text-xs break-all border border-slate-800">
            {compactJsonBody}
          </div>

          <button
            type="button"
            onClick={() => handleCopy(compactJsonBody, 'compact')}
            className={`w-full py-3.5 rounded-2xl font-extrabold text-xs flex items-center justify-center gap-2 shadow-md transition active:scale-95 ${
              copiedCompactJson
                ? 'bg-emerald-600 text-white'
                : 'bg-indigo-600 hover:bg-indigo-700 text-white shadow-indigo-600/20'
            }`}
          >
            {copiedCompactJson ? (
              <>
                <Check className="w-4 h-4" />
                คัดลอก JSON Body เรียบร้อยแล้ว!
              </>
            ) : (
              <>
                <Copy className="w-4 h-4" />
                กดปุ่มนี้เพื่อ Copy JSON Body (บรรทัดเดียว)
              </>
            )}
          </button>

          {/* Pretty printed preview */}
          <div className="pt-2 space-y-1.5">
            <div className="flex items-center justify-between">
              <span className="text-[11px] font-semibold text-slate-500">
                รูปแบบอ่านง่าย (Pretty JSON):
              </span>
              <button
                type="button"
                onClick={() => handleCopy(formattedJsonBody, 'json')}
                className="text-[11px] font-bold text-indigo-600 hover:text-indigo-700 inline-flex items-center gap-1"
              >
                {copiedJson ? (
                  <>
                    <Check className="w-3.5 h-3.5 text-emerald-600" /> คัดลอกแล้ว
                  </>
                ) : (
                  <>
                    <Copy className="w-3.5 h-3.5" /> คัดลอกแบบหลายบรรทัด
                  </>
                )}
              </button>
            </div>
            <pre className="p-3 rounded-xl bg-slate-950 text-sky-300 font-mono text-xs overflow-x-auto">
              {formattedJsonBody}
            </pre>
          </div>
        </div>

        {/* Customizer if user wants to change secret or URL */}
        <details className="pt-1 text-xs text-slate-600">
          <summary className="cursor-pointer font-bold text-slate-700 select-none">
            ⚙️ ปรับแก้ URL หรือรหัสลับ (Secret) เพิ่มเติม
          </summary>
          <div className="mt-3 space-y-2.5 bg-slate-50 p-3.5 rounded-2xl border border-slate-200">
            <div>
              <label className="block text-[11px] font-bold text-slate-700 mb-1">
                Webhook URL
              </label>
              <input
                type="text"
                value={webhookUrl}
                onChange={(e) => setWebhookUrl(e.target.value)}
                className="w-full px-3 py-2 rounded-xl border border-slate-300 font-mono text-xs"
              />
            </div>
            <div>
              <label className="block text-[11px] font-bold text-slate-700 mb-1">
                Secret
              </label>
              <input
                type="text"
                value={secret}
                onChange={(e) => setSecret(e.target.value)}
                className="w-full px-3 py-2 rounded-xl border border-slate-300 font-mono text-xs"
              />
            </div>
          </div>
        </details>
      </section>

      {/* 3. STEP-BY-STEP GUIDE FOR BANGKOK BANK */}
      <section className="bg-white rounded-3xl p-5 shadow-sm border border-slate-200/80 space-y-3">
        <h2 className="font-bold text-sm text-slate-900">
          📋 ขั้นตอนตั้งค่าในแอป MacroDroid (กรณีตั้งค่าเอง 3 ขั้นตอน)
        </h2>
        <ol className="space-y-2.5 text-xs text-slate-700 list-decimal list-inside">
          <li>
            <span className="font-bold text-slate-900">Triggers (ตัวกระตุ้น):</span> เลือก{' '}
            <code className="px-1.5 py-0.5 rounded bg-slate-100 font-semibold">
              Device Events &gt; Notification &gt; Notification Received
            </code>{' '}
            &gt; เลือกแอป <strong>Bangkok Bank (BualuangM)</strong> (แพ็กเกจ{' '}
            <code className="text-indigo-700 font-mono">com.bbl.mobilebanking</code> หรือ{' '}
            <code className="text-indigo-700 font-mono">com.bangkokbank.mobilebanking</code>)
          </li>
          <li>
            <span className="font-bold text-slate-900">Actions (การกระทำ):</span> เลือก{' '}
            <code className="px-1.5 py-0.5 rounded bg-slate-100 font-semibold">
              Web Interactions &gt; HTTP Request
            </code>
            <ul className="pl-5 mt-1 space-y-1 list-disc text-slate-600">
              <li>
                Request Method: <strong>POST</strong>
              </li>
              <li>
                URL: กดปุ่ม <strong>Copy URL</strong> ด้านบนมาวาง
              </li>
              <li>
                Content Type: <strong>application/json</strong>
              </li>
              <li>
                Content Body: กดปุ่ม <strong>Copy JSON Body</strong> ด้านบนมาวาง
              </li>
            </ul>
          </li>
          <li>
            <span className="font-bold text-slate-900">บันทึก Macro:</span> ตั้งชื่อ เช่น{' '}
            <strong>&quot;POS ดักจับเงินเข้า BBL&quot;</strong> แล้วกดเปิดสวิตช์ใช้งานได้ทันที
          </li>
        </ol>
      </section>

      {/* 4. QUICK TEST BUTTON */}
      <section className="bg-emerald-950 text-white rounded-3xl p-5 shadow-md space-y-3">
        <h2 className="font-bold text-sm flex items-center gap-2">
          <CheckCircle2 className="w-4 h-4 text-emerald-400" />
          ทดสอบยิงแจ้งเตือนเงินเข้าธนาคารกรุงเทพ (150.00 บาท)
        </h2>
        {testStatus && (
          <div
            className={`p-3 rounded-2xl text-xs font-semibold ${
              testStatus.ok
                ? 'bg-emerald-500/20 border border-emerald-400/40 text-emerald-200'
                : 'bg-rose-500/20 border border-rose-400/40 text-rose-200'
            }`}
          >
            {testStatus.message}
          </div>
        )}
        <button
          type="button"
          disabled={isTesting}
          onClick={handleQuickTest}
          className="w-full py-3.5 rounded-2xl bg-emerald-500 hover:bg-emerald-400 text-slate-950 font-extrabold text-xs flex items-center justify-center gap-2 transition active:scale-95"
        >
          {isTesting ? (
            <>
              <Loader2 className="w-4 h-4 animate-spin" />
              กำลังส่งข้อมูลทดสอบ...
            </>
          ) : (
            <>
              <Send className="w-4 h-4" />
              กดทดสอบยิง Webhook เงินเข้า 150.00 บ.
            </>
          )}
        </button>
      </section>
    </div>
  );
}
