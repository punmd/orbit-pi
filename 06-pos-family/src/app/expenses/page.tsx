'use client';

import React, { useEffect, useState } from 'react';
import {
  Wallet,
  TrendingDown,
  TrendingUp,
  CheckCircle2,
  Loader2,
  User,
  FileText,
  Tag,
  Banknote,
  QrCode,
  Send,
} from 'lucide-react';
import { supabase, Transaction } from '@/lib/supabase';
import { notifyTelegram } from '@/lib/telegram';

const EXPENSE_CATEGORIES = [
  'ค่าวัตถุดิบ/ของสด',
  'ค่าน้ำ/ไฟ/แก๊ส',
  'ค่าอุปกรณ์ร้าน',
  'เบิกใช้ส่วนตัว',
  'อื่นๆ',
];

const INCOME_CATEGORIES = [
  'ขายหน้าร้าน',
  'ออเดอร์พิเศษ/รับเหมา',
  'เติมเงินทอนเข้าเก๊ะ',
  'รายรับอื่นๆ',
];

const FAMILY_MEMBERS = ['แม่', 'พ่อ', 'ลูก', 'พนักงาน'];

export default function ExpensesPage() {
  const [txType, setTxType] = useState<'expense' | 'income'>('expense');
  const [amount, setAmount] = useState<string>('');
  const [category, setCategory] = useState<string>(EXPENSE_CATEGORIES[0]);
  const [paymentMethod, setPaymentMethod] = useState<'cash' | 'qr_manual'>('cash');
  const [note, setNote] = useState<string>('');
  const [recordedBy, setRecordedBy] = useState<string>('แม่');
  const [showCustomMember, setShowCustomMember] = useState<boolean>(false);

  const [isSubmitting, setIsSubmitting] = useState<boolean>(false);
  const [feedback, setFeedback] = useState<{
    type: 'success' | 'error';
    message: string;
  } | null>(null);
  const [recentHistory, setRecentHistory] = useState<Transaction[]>([]);

  useEffect(() => {
    setCategory(txType === 'expense' ? EXPENSE_CATEGORIES[0] : INCOME_CATEGORIES[0]);
  }, [txType]);

  const loadRecentTransactions = async () => {
    const { data } = await supabase
      .from('transactions')
      .select('*')
      .order('created_at', { ascending: false })
      .limit(8);

    if (data) {
      setRecentHistory(data as Transaction[]);
    }
  };

  useEffect(() => {
    loadRecentTransactions();
  }, []);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setFeedback(null);

    const parsedAmount = parseFloat(amount);
    if (isNaN(parsedAmount) || parsedAmount <= 0) {
      setFeedback({
        type: 'error',
        message: 'กรุณากรอกจำนวนเงินให้ถูกต้อง (มากกว่า 0 บาท)',
      });
      return;
    }

    setIsSubmitting(true);

    try {
      const payload = {
        type: txType,
        payment_method: paymentMethod,
        amount: parsedAmount,
        category,
        sender_or_note: note.trim() || null,
        recorded_by: recordedBy.trim() || 'ครอบครัว',
      };

      const { data: inserted, error } = await supabase
        .from('transactions')
        .insert([payload])
        .select()
        .single();

      if (error) {
        setFeedback({
          type: 'error',
          message: `บันทึกไม่สำเร็จ: ${error.message}`,
        });
        setIsSubmitting(false);
        return;
      }

      // Send Telegram alert
      const tgRes = await notifyTelegram({
        ...payload,
        created_at: inserted?.created_at,
      });

      setAmount('');
      setNote('');
      setShowCustomMember(false);
      setFeedback({
        type: 'success',
        message: tgRes.ok
          ? `บันทึก${txType === 'expense' ? 'รายจ่าย' : 'รายรับ'} ${parsedAmount.toLocaleString(
              'th-TH'
            )} บาท และแจ้งเตือนเข้า Telegram เรียบร้อยแล้ว!`
          : `บันทึกลงฐานข้อมูลสำเร็จ! (หมายเหตุ Telegram: ${tgRes.error || 'ไม่สามารถส่งได้'})`,
      });

      await loadRecentTransactions();
    } catch (err: unknown) {
      setFeedback({
        type: 'error',
        message: err instanceof Error ? err.message : String(err),
      });
    } finally {
      setIsSubmitting(false);
    }
  };

  const categoriesToDisplay = txType === 'expense' ? EXPENSE_CATEGORIES : INCOME_CATEGORIES;

  return (
    <div className="space-y-4">
      {/* HEADER */}
      <header className="bg-white rounded-2xl p-4 shadow-sm border border-slate-200/80 flex items-center gap-3">
        <div
          className={`w-11 h-11 rounded-2xl flex items-center justify-center text-white shadow-md shrink-0 ${
            txType === 'expense'
              ? 'bg-rose-600 shadow-rose-600/20'
              : 'bg-emerald-600 shadow-emerald-600/20'
          }`}
        >
          <Wallet className="w-6 h-6" />
        </div>
        <div>
          <h1 className="font-bold text-slate-900 text-base">
            บันทึกรายจ่าย & รายรับเพิ่มเติม
          </h1>
          <p className="text-xs text-slate-500">
            จดบัญชีร้านและครอบครัว พร้อมแจ้งสรุปเข้ากลุ่ม Telegram อัตโนมัติ
          </p>
        </div>
      </header>

      {/* FORM CARD */}
      <form
        onSubmit={handleSubmit}
        className="bg-white rounded-3xl p-5 shadow-sm border border-slate-200/80 space-y-5"
      >
        {/* 1. Transaction Type Toggle */}
        <div className="grid grid-cols-2 gap-2.5 bg-slate-100 p-1.5 rounded-2xl">
          <button
            type="button"
            onClick={() => setTxType('expense')}
            className={`py-3 px-4 rounded-xl font-bold text-sm flex items-center justify-center gap-2 transition ${
              txType === 'expense'
                ? 'bg-rose-600 text-white shadow-md shadow-rose-600/20'
                : 'text-slate-600 hover:text-slate-900'
            }`}
          >
            <TrendingDown className="w-4 h-4" />
            บันทึกรายจ่าย
          </button>

          <button
            type="button"
            onClick={() => setTxType('income')}
            className={`py-3 px-4 rounded-xl font-bold text-sm flex items-center justify-center gap-2 transition ${
              txType === 'income'
                ? 'bg-emerald-600 text-white shadow-md shadow-emerald-600/20'
                : 'text-slate-600 hover:text-slate-900'
            }`}
          >
            <TrendingUp className="w-4 h-4" />
            รายรับอื่นๆ
          </button>
        </div>

        {/* 2. Amount Input */}
        <div className="space-y-1.5">
          <label className="block text-xs font-bold text-slate-700">
            จำนวนเงิน (บาท) *
          </label>
          <div className="relative">
            <span className="absolute left-4 top-1/2 -translate-y-1/2 text-2xl font-extrabold text-slate-400">
              ฿
            </span>
            <input
              type="text"
              inputMode="decimal"
              pattern="[0-9]*[.,]?[0-9]*"
              required
              value={amount}
              onChange={(e) => {
                const val = e.target.value;
                if (/^[0-9]*\.?[0-9]*$/.test(val)) {
                  setAmount(val);
                }
              }}
              placeholder="0.00"
              className={`w-full pl-11 pr-4 py-3.5 rounded-2xl border-2 text-2xl font-extrabold focus:outline-none transition ${
                txType === 'expense'
                  ? 'border-rose-200 focus:border-rose-500 text-rose-700 bg-rose-50/30'
                  : 'border-emerald-200 focus:border-emerald-500 text-emerald-700 bg-emerald-50/30'
              }`}
            />
          </div>
        </div>

        {/* 3. Quick Category Selection */}
        <div className="space-y-2">
          <label className="flex items-center gap-1.5 text-xs font-bold text-slate-700">
            <Tag className="w-4 h-4 text-slate-500" />
            เลือกหมวดหมู่ด่วน
          </label>
          <div className="flex flex-wrap gap-2">
            {categoriesToDisplay.map((cat) => {
              const selected = category === cat;
              return (
                <button
                  key={cat}
                  type="button"
                  onClick={() => setCategory(cat)}
                  className={`px-3.5 py-2.5 rounded-xl text-xs font-bold transition active:scale-95 ${
                    selected
                      ? txType === 'expense'
                        ? 'bg-rose-600 text-white shadow-sm'
                        : 'bg-emerald-600 text-white shadow-sm'
                      : 'bg-slate-100 text-slate-700 hover:bg-slate-200'
                  }`}
                >
                  {cat}
                </button>
              );
            })}
          </div>
        </div>

        {/* 4. Payment Channel */}
        <div className="space-y-2">
          <label className="block text-xs font-bold text-slate-700">
            ช่องทางการเงิน
          </label>
          <div className="grid grid-cols-2 gap-2.5">
            <button
              type="button"
              onClick={() => setPaymentMethod('cash')}
              className={`py-2.5 px-3 rounded-xl border text-xs font-bold flex items-center justify-center gap-1.5 transition ${
                paymentMethod === 'cash'
                  ? 'bg-amber-50 border-amber-400 text-amber-800'
                  : 'bg-white border-slate-200 text-slate-600'
              }`}
            >
              <Banknote className="w-4 h-4" />
              เงินสด
            </button>
            <button
              type="button"
              onClick={() => setPaymentMethod('qr_manual')}
              className={`py-2.5 px-3 rounded-xl border text-xs font-bold flex items-center justify-center gap-1.5 transition ${
                paymentMethod === 'qr_manual'
                  ? 'bg-indigo-50 border-indigo-400 text-indigo-800'
                  : 'bg-white border-slate-200 text-slate-600'
              }`}
            >
              <QrCode className="w-4 h-4" />
              โอนผ่านธนาคาร / QR
            </button>
          </div>
        </div>

        {/* 5. Note Input */}
        <div className="space-y-1.5">
          <label className="flex items-center gap-1.5 text-xs font-bold text-slate-700">
            <FileText className="w-4 h-4 text-slate-500" />
            หมายเหตุ / รายละเอียดเพิ่มเติม
          </label>
          <input
            type="text"
            value={note}
            onChange={(e) => setNote(e.target.value)}
            placeholder="เช่น ซื้อหมูสด 5 กก. ตลาดเช้า, ค่าแก๊สถังใหญ่..."
            className="w-full px-4 py-3 rounded-xl border border-slate-300 text-sm focus:outline-none focus:ring-2 focus:ring-emerald-500"
          />
        </div>

        {/* 6. Recorded By (Family Member) */}
        <div className="space-y-2">
          <label className="flex items-center gap-1.5 text-xs font-bold text-slate-700">
            <User className="w-4 h-4 text-slate-500" />
            ชื่อคนทำรายการ (เช่น แม่, พ่อ, ลูก)
          </label>
          <div className="flex flex-wrap gap-2">
            {FAMILY_MEMBERS.map((member) => (
              <button
                key={member}
                type="button"
                onClick={() => {
                  setRecordedBy(member);
                  setShowCustomMember(false);
                }}
                className={`px-3.5 py-1.5 rounded-xl text-xs font-bold transition active:scale-95 ${
                  recordedBy === member && !showCustomMember
                    ? 'bg-slate-900 text-white shadow-sm'
                    : 'bg-slate-100 text-slate-600 hover:bg-slate-200'
                }`}
              >
                👤 {member}
              </button>
            ))}
            <button
              type="button"
              onClick={() => {
                setShowCustomMember(true);
                if (FAMILY_MEMBERS.includes(recordedBy)) {
                  setRecordedBy('');
                }
              }}
              className={`px-3 py-1.5 rounded-xl text-xs font-bold transition active:scale-95 ${
                showCustomMember
                  ? 'bg-indigo-600 text-white shadow-sm'
                  : 'bg-slate-100 text-indigo-700 hover:bg-slate-200 border border-dashed border-indigo-300'
              }`}
            >
              + พิมพ์ชื่ออื่น
            </button>
          </div>
          {showCustomMember && (
            <input
              type="text"
              autoFocus
              value={recordedBy}
              onChange={(e) => setRecordedBy(e.target.value)}
              placeholder="ระบุชื่อผู้ทำรายการ เช่น น้าสมศรี, น้องบิว..."
              className="w-full px-4 py-2.5 rounded-xl border border-indigo-300 text-sm focus:outline-none focus:ring-2 focus:ring-indigo-500 animate-fadeIn"
            />
          )}
        </div>

        {/* Feedback Alert */}
        {feedback && (
          <div
            className={`p-3.5 rounded-2xl text-xs font-semibold flex items-center gap-2 ${
              feedback.type === 'success'
                ? 'bg-emerald-50 border border-emerald-300 text-emerald-800'
                : 'bg-rose-50 border border-rose-300 text-rose-800'
            }`}
          >
            <CheckCircle2 className="w-5 h-5 shrink-0" />
            <span>{feedback.message}</span>
          </div>
        )}

        {/* Submit Button */}
        <button
          type="submit"
          disabled={isSubmitting}
          className={`w-full py-4 rounded-2xl text-white font-bold text-base flex items-center justify-center gap-2 shadow-lg transition active:scale-95 ${
            txType === 'expense'
              ? 'bg-rose-600 hover:bg-rose-700 shadow-rose-600/25'
              : 'bg-emerald-600 hover:bg-emerald-700 shadow-emerald-600/25'
          }`}
        >
          {isSubmitting ? (
            <>
              <Loader2 className="w-5 h-5 animate-spin" />
              กำลังบันทึกและส่งแจ้งเตือน Telegram...
            </>
          ) : (
            <>
              <Send className="w-5 h-5" />
              บันทึก{txType === 'expense' ? 'รายจ่าย' : 'รายรับ'} & แจ้งเข้า Telegram
            </>
          )}
        </button>
      </form>

      {/* RECENT RECORDED LIST */}
      <section className="bg-white rounded-2xl p-4 shadow-sm border border-slate-200/80">
        <h2 className="font-bold text-sm text-slate-800 mb-3">
          รายการบันทึกล่าสุด
        </h2>
        {recentHistory.length === 0 ? (
          <p className="text-xs text-slate-400 text-center py-4">ยังไม่มีรายการบันทึก</p>
        ) : (
          <div className="divide-y divide-slate-100">
            {recentHistory.map((item) => (
              <div key={item.id} className="py-2.5 flex items-center justify-between gap-2">
                <div className="min-w-0">
                  <div className="flex items-center gap-2">
                    <span
                      className={`px-2 py-0.5 rounded-md text-[10px] font-bold ${
                        item.type === 'income'
                          ? 'bg-emerald-50 text-emerald-700'
                          : 'bg-rose-50 text-rose-700'
                      }`}
                    >
                      {item.type === 'income' ? 'รายรับ' : 'รายจ่าย'}
                    </span>
                    <span className="font-semibold text-xs text-slate-800">
                      {item.category || 'ทั่วไป'}
                    </span>
                    {item.recorded_by && (
                      <span className="text-[11px] text-slate-400">
                        • โดย {item.recorded_by}
                      </span>
                    )}
                  </div>
                  {item.sender_or_note && (
                    <p className="text-xs text-slate-500 truncate mt-0.5">
                      {item.sender_or_note}
                    </p>
                  )}
                </div>
                <span
                  className={`font-bold text-sm shrink-0 ${
                    item.type === 'income' ? 'text-emerald-600' : 'text-rose-600'
                  }`}
                >
                  {item.type === 'income' ? '+' : '-'}
                  {Number(item.amount).toLocaleString('th-TH', {
                    minimumFractionDigits: 2,
                  })}{' '}
                  ฿
                </span>
              </div>
            ))}
          </div>
        )}
      </section>
    </div>
  );
}
