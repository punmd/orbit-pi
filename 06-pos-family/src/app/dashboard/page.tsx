'use client';

import React, { useEffect, useState, useMemo, useCallback } from 'react';
import {
  BarChart3,
  TrendingUp,
  TrendingDown,
  Wallet,
  Receipt,
  Download,
  Filter,
  Clock,
  PieChart as PieChartIcon,
  RefreshCw,
  Send,
  CheckCircle2,
  AlertCircle,
  Loader2,
  Sparkles,
  ShieldCheck,
  Scale,
  Landmark,
  AlertTriangle,
  Info,
  Trash2,
  ChevronDown,
  ChevronUp,
  ChevronLeft,
  ChevronRight,
  Calendar,
  Settings,
} from 'lucide-react';
import Link from 'next/link';
import {
  ResponsiveContainer,
  BarChart,
  Bar,
  XAxis,
  YAxis,
  Tooltip,
  Legend,
  CartesianGrid,
  PieChart,
  Pie,
  Cell,
} from 'recharts';
import { supabase, Transaction } from '@/lib/supabase';

const PIE_COLORS = ['#e11d48', '#f59e0b', '#6366f1', '#10b981', '#8b5cf6', '#06b6d4'];

export default function DashboardPage() {
  const [transactions, setTransactions] = useState<Transaction[]>([]);
  const [loading, setLoading] = useState<boolean>(true);
  const [chartPeriod, setChartPeriod] = useState<'7days' | 'monthly'>('7days');

  // Helper: get today's YYYY-MM-DD in Asia/Bangkok timezone
  const todayDateStr = useMemo(
    () => new Date().toLocaleDateString('sv-SE', { timeZone: 'Asia/Bangkok' }),
    []
  );

  // Selected Date (YYYY-MM-DD) — drives summary cards, charts, peak hours, tax year, and table
  const [selectedDate, setSelectedDate] = useState<string>(todayDateStr);
  const [showAllDatesInTable, setShowAllDatesInTable] = useState<boolean>(false);

  // Table Filters
  const [filterType, setFilterType] = useState<'all' | 'income' | 'expense'>('all');

  const isViewingToday = selectedDate === todayDateStr;
  const selectedYear = Number(selectedDate.slice(0, 4)) || Number(todayDateStr.slice(0, 4));

  const selectedDateLabel = useMemo(() => {
    const d = new Date(`${selectedDate}T12:00:00+07:00`);
    if (isNaN(d.getTime())) return selectedDate;
    return d.toLocaleDateString('th-TH', {
      timeZone: 'Asia/Bangkok',
      day: 'numeric',
      month: 'short',
      year: 'numeric',
    });
  }, [selectedDate]);

  const selectedDateShort = useMemo(() => {
    const d = new Date(`${selectedDate}T12:00:00+07:00`);
    if (isNaN(d.getTime())) return selectedDate;
    return d.toLocaleDateString('th-TH', {
      timeZone: 'Asia/Bangkok',
      day: 'numeric',
      month: 'short',
    });
  }, [selectedDate]);

  const shiftSelectedDate = (deltaDays: number) => {
    const d = new Date(`${selectedDate}T12:00:00+07:00`);
    d.setDate(d.getDate() + deltaDays);
    const nextStr = d.toLocaleDateString('sv-SE', { timeZone: 'Asia/Bangkok' });
    if (nextStr > todayDateStr) return;
    setSelectedDate(nextStr);
    setShowAllDatesInTable(false);
  };

  // Daily Closing Telegram State
  const [isSendingTelegram, setIsSendingTelegram] = useState<boolean>(false);
  const [telegramStatus, setTelegramStatus] = useState<{
    type: 'success' | 'error';
    text: string;
  } | null>(null);

  // Collapsible Accordion State for Tax Meter (open by default on desktop via effect or closed on mobile)
  const [isTaxMeterOpen, setIsTaxMeterOpen] = useState<boolean>(true);
  const [deletingId, setDeletingId] = useState<string | null>(null);
  const [shopName, setShopName] = useState<string>('ร้านค้าครอบครัวมีเดช');

  // Year-to-Date (YTD) Tax & e-Payment Quota Stats (follows selectedDate's year)
  const [ytdTaxStats, setYtdTaxStats] = useState({
    year: selectedYear,
    totalIncome: 0,
    totalTxCount: 0,
    bankIncome: 0,
    bankTxCount: 0,
    cashIncome: 0,
  });

  const fetchTransactions = useCallback(async () => {
    setLoading(true);
    const targetYear = selectedYear;
    const startOfYearIso = `${targetYear}-01-01T00:00:00+07:00`;
    const nextYearIso = `${targetYear + 1}-01-01T00:00:00+07:00`;

    // 0. Load shop_name from shop_settings
    const { data: settingsRow } = await supabase
      .from('shop_settings')
      .select('shop_name')
      .eq('id', 1)
      .maybeSingle();
    if (settingsRow?.shop_name) {
      setShopName(settingsRow.shop_name);
    }

    // 1. Fetch transactions (ensure selectedDate's range + recent 1000 rows are covered)
    const { data, error } = await supabase
      .from('transactions')
      .select('*')
      .order('created_at', { ascending: false })
      .limit(1000);

    if (!error && data) {
      setTransactions(data as Transaction[]);
    }

    // 2. Fetch ALL YTD income rows for selectedYear via pagination (avoid PostgREST 1,000-row cap)
    try {
      let totIncome = 0;
      let totTx = 0;
      let bnkIncome = 0;
      let bnkTx = 0;
      let cshIncome = 0;

      const pageSize = 1000;
      let from = 0;
      while (true) {
        const { data: ytdRows, error: ytdErr } = await supabase
          .from('transactions')
          .select('type, payment_method, amount, category')
          .eq('type', 'income')
          .gte('created_at', startOfYearIso)
          .lt('created_at', nextYearIso)
          .range(from, from + pageSize - 1);

        if (ytdErr || !ytdRows || ytdRows.length === 0) break;

        for (const r of ytdRows) {
          // Exclude non-revenue cash float top-ups from taxable sales
          if (r.category === 'เติมเงินทอนเข้าเก๊ะ') continue;
          const amt = Number(r.amount) || 0;
          totIncome += amt;
          totTx += 1;
          if (r.payment_method === 'cash') {
            cshIncome += amt;
          } else {
            bnkIncome += amt;
            bnkTx += 1;
          }
        }

        if (ytdRows.length < pageSize) break;
        from += pageSize;
      }

      setYtdTaxStats({
        year: targetYear,
        totalIncome: Math.round(totIncome * 100) / 100,
        totalTxCount: totTx,
        bankIncome: Math.round(bnkIncome * 100) / 100,
        bankTxCount: bnkTx,
        cashIncome: Math.round(cshIncome * 100) / 100,
      });
    } catch (err) {
      console.error('Failed to compute YTD tax stats:', err);
    }

    setLoading(false);
  }, [selectedYear]);

  useEffect(() => {
    fetchTransactions();

    const channel = supabase
      .channel('dashboard-realtime')
      .on(
        'postgres_changes',
        { event: '*', schema: 'public', table: 'transactions' },
        () => {
          fetchTransactions();
        }
      )
      .subscribe();

    return () => {
      supabase.removeChannel(channel);
    };
  }, [fetchTransactions]);

  // Helper: get YYYY-MM-DD in Bangkok timezone
  const toBangkokDateStr = (isoStr: string) => {
    const d = new Date(isoStr);
    return d.toLocaleDateString('sv-SE', { timeZone: 'Asia/Bangkok' }); // YYYY-MM-DD
  };

  // 1. Selected Day's Summary Cards (synced with selectedDate)
  const todayStats = useMemo(() => {
    let totalIncome = 0;
    let qrIncome = 0;
    let cashIncome = 0;
    let totalExpense = 0;
    let billCount = 0;

    for (const tx of transactions) {
      if (toBangkokDateStr(tx.created_at) === selectedDate) {
        const amt = Number(tx.amount) || 0;
        if (tx.type === 'income') {
          totalIncome += amt;
          billCount += 1;
          if (tx.payment_method === 'cash') {
            cashIncome += amt;
          } else {
            qrIncome += amt;
          }
        } else if (tx.type === 'expense') {
          totalExpense += amt;
        }
      }
    }

    return {
      totalIncome: Math.round(totalIncome * 100) / 100,
      qrIncome: Math.round(qrIncome * 100) / 100,
      cashIncome: Math.round(cashIncome * 100) / 100,
      totalExpense: Math.round(totalExpense * 100) / 100,
      netProfit: Math.round((totalIncome - totalExpense) * 100) / 100,
      billCount,
    };
  }, [transactions, selectedDate]);

  // 2. Bar Chart Data: 7 Days ending on selectedDate vs 6 Months ending on selectedDate's month
  const incomeExpenseChartData = useMemo(() => {
    const anchor = new Date(`${selectedDate}T12:00:00+07:00`);
    if (chartPeriod === '7days') {
      const days: { dateStr: string; label: string; รายรับ: number; รายจ่าย: number }[] = [];
      for (let i = 6; i >= 0; i--) {
        const d = new Date(anchor);
        d.setDate(d.getDate() - i);
        const dateStr = d.toLocaleDateString('sv-SE', { timeZone: 'Asia/Bangkok' });
        const label = d.toLocaleDateString('th-TH', {
          timeZone: 'Asia/Bangkok',
          day: 'numeric',
          month: 'short',
        });
        days.push({ dateStr, label, รายรับ: 0, รายจ่าย: 0 });
      }

      const map = new Map(days.map((item) => [item.dateStr, item]));
      for (const tx of transactions) {
        const dStr = toBangkokDateStr(tx.created_at);
        const bucket = map.get(dStr);
        if (bucket) {
          const amt = Number(tx.amount) || 0;
          if (tx.type === 'income') bucket.รายรับ = Math.round((bucket.รายรับ + amt) * 100) / 100;
          else bucket.รายจ่าย = Math.round((bucket.รายจ่าย + amt) * 100) / 100;
        }
      }
      return days;
    } else {
      // Last 6 months up to selectedDate's month
      const months: { monthKey: string; label: string; รายรับ: number; รายจ่าย: number }[] = [];
      for (let i = 5; i >= 0; i--) {
        const d = new Date(anchor.getFullYear(), anchor.getMonth() - i, 15);
        const dateStr = d.toLocaleDateString('sv-SE', { timeZone: 'Asia/Bangkok' });
        const monthKey = dateStr.slice(0, 7); // YYYY-MM
        const label = d.toLocaleDateString('th-TH', {
          timeZone: 'Asia/Bangkok',
          month: 'short',
          year: '2-digit',
        });
        months.push({ monthKey, label, รายรับ: 0, รายจ่าย: 0 });
      }

      const map = new Map(months.map((item) => [item.monthKey, item]));
      for (const tx of transactions) {
        const mKey = toBangkokDateStr(tx.created_at).slice(0, 7);
        const bucket = map.get(mKey);
        if (bucket) {
          const amt = Number(tx.amount) || 0;
          if (tx.type === 'income') bucket.รายรับ = Math.round((bucket.รายรับ + amt) * 100) / 100;
          else bucket.รายจ่าย = Math.round((bucket.รายจ่าย + amt) * 100) / 100;
        }
      }
      return months;
    }
  }, [transactions, chartPeriod, selectedDate]);

  // 3. Pie Chart Data: Expenses by Category for selectedDate
  const expensePieData = useMemo(() => {
    const catMap = new Map<string, number>();
    for (const tx of transactions) {
      if (tx.type === 'expense' && toBangkokDateStr(tx.created_at) === selectedDate) {
        const cat = tx.category || 'อื่นๆ';
        catMap.set(cat, (catMap.get(cat) || 0) + (Number(tx.amount) || 0));
      }
    }
    return Array.from(catMap.entries()).map(([name, value]) => ({
      name,
      value: Math.round(value * 100) / 100,
    }));
  }, [transactions, selectedDate]);

  // 4. Peak Hours Chart Data (Hourly Income for selectedDate)
  const peakHoursData = useMemo(() => {
    const hours = Array.from({ length: 24 }, (_, hr) => ({
      hour: `${String(hr).padStart(2, '0')}:00`,
      ยอดขาย: 0,
      จำนวนบิล: 0,
    }));

    for (const tx of transactions) {
      if (tx.type === 'income' && toBangkokDateStr(tx.created_at) === selectedDate) {
        const d = new Date(tx.created_at);
        const hrStr = d.toLocaleTimeString('en-GB', {
          timeZone: 'Asia/Bangkok',
          hour: '2-digit',
          hour12: false,
        });
        const hr = parseInt(hrStr, 10);
        if (!isNaN(hr) && hours[hr]) {
          hours[hr].ยอดขาย = Math.round((hours[hr].ยอดขาย + (Number(tx.amount) || 0)) * 100) / 100;
          hours[hr].จำนวนบิล += 1;
        }
      }
    }

    // Filter to 06:00 - 22:00 unless there is activity outside
    return hours.filter((h, idx) => (idx >= 6 && idx <= 22) || h.ยอดขาย > 0);
  }, [transactions, selectedDate]);

  // 5. Filtered Transactions for Table (synced with selectedDate unless "all dates" is toggled)
  const filteredTransactions = useMemo(() => {
    return transactions.filter((tx) => {
      if (filterType !== 'all' && tx.type !== filterType) return false;
      if (!showAllDatesInTable && toBangkokDateStr(tx.created_at) !== selectedDate) return false;
      return true;
    });
  }, [transactions, filterType, selectedDate, showAllDatesInTable]);

  // 6. Export CSV with UTF-8 BOM for Thai language support in Excel
  const handleExportCsv = () => {
    const headers = [
      'วันที่-เวลา',
      'ประเภท',
      'ช่องทาง',
      'จำนวนเงิน (บาท)',
      'หมวดหมู่',
      'หมายเหตุ/ผู้โอน',
      'รหัสอ้างอิงสลิป (Ref ID)',
      'ผู้บันทึก',
    ];

    const rows = filteredTransactions.map((tx) => {
      const dt = new Date(tx.created_at).toLocaleString('th-TH', {
        timeZone: 'Asia/Bangkok',
      });
      const typeLabel = tx.type === 'income' ? 'รายรับ' : 'รายจ่าย';
      const cols = [
        dt,
        typeLabel,
        tx.payment_method || '',
        Number(tx.amount).toFixed(2),
        tx.category || '',
        (tx.sender_or_note || '').replace(/"/g, '""'),
        tx.ref_id || '',
        tx.recorded_by || '',
      ];
      return cols.map((c) => `"${c}"`).join(',');
    });

    const csvContent = '\uFEFF' + [headers.join(','), ...rows].join('\r\n');
    const blob = new Blob([csvContent], { type: 'text/csv;charset=utf-8;' });
    const url = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = url;
    link.setAttribute(
      'download',
      `transactions_${showAllDatesInTable ? 'all' : selectedDate}.csv`
    );
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
    URL.revokeObjectURL(url);
  };

  const handleSendDailyClosingToTelegram = async () => {
    setIsSendingTelegram(true);
    setTelegramStatus(null);
    try {
      const res = await fetch('/api/send-daily-summary', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          totalIncome: todayStats.totalIncome,
          qrIncome: todayStats.qrIncome,
          cashIncome: todayStats.cashIncome,
          totalExpense: todayStats.totalExpense,
          netProfit: todayStats.netProfit,
          billCount: todayStats.billCount,
          dateStr: selectedDateLabel,
          shopName,
        }),
      });

      const data = await res.json();
      if (res.ok && data.ok) {
        setTelegramStatus({
          type: 'success',
          text: `ส่งสรุปยอดขาย ${isViewingToday ? 'วันนี้' : `วันที่ ${selectedDateLabel}`} (รับ ฿${todayStats.totalIncome.toLocaleString()} / กำไร ฿${todayStats.netProfit.toLocaleString()}) เข้า Telegram เรียบร้อยแล้ว!`,
        });
        setTimeout(() => setTelegramStatus(null), 6000);
      } else {
        setTelegramStatus({
          type: 'error',
          text: `ส่งไม่สำเร็จ: ${data.error || 'โปรดตรวจสอบการตั้งค่า Telegram'}`,
        });
      }
    } catch (err: unknown) {
      setTelegramStatus({
        type: 'error',
        text: err instanceof Error ? err.message : String(err),
      });
    } finally {
      setIsSendingTelegram(false);
    }
  };

  const handleDeleteTransaction = async (tx: Transaction) => {
    const isIncome = tx.type === 'income';
    const label = `${isIncome ? 'รายรับ' : 'รายจ่าย'} ฿${Number(tx.amount).toLocaleString('th-TH', { minimumFractionDigits: 2 })}`;
    const confirmText = `ต้องการลบรายการนี้ใช่หรือไม่?\n\n• ${label}\n• หมวดหมู่: ${tx.category || '-'}\n• วันที่: ${new Date(tx.created_at).toLocaleString('th-TH')}`;

    if (!window.confirm(confirmText)) {
      return;
    }

    setDeletingId(tx.id);
    try {
      const { error } = await supabase
        .from('transactions')
        .delete()
        .eq('id', tx.id);

      if (error) {
        alert(`ลบรายการไม่สำเร็จ: ${error.message}`);
      } else {
        setTransactions((prev) => prev.filter((item) => item.id !== tx.id));
        fetchTransactions();
      }
    } catch (err: unknown) {
      alert(`เกิดข้อผิดพลาดในการลบ: ${err instanceof Error ? err.message : String(err)}`);
    } finally {
      setDeletingId(null);
    }
  };

  return (
    <div className="space-y-4">
      {/* HEADER + GLOBAL DATE SELECTOR */}
      <header className="bg-white rounded-2xl p-4 shadow-sm border border-slate-200/80 space-y-3">
        <div className="flex items-center justify-between gap-2">
          <div className="flex items-center gap-3 min-w-0">
            <div className="w-11 h-11 rounded-2xl bg-indigo-600 text-white flex items-center justify-center shadow-md shadow-indigo-600/20 shrink-0">
              <BarChart3 className="w-6 h-6" />
            </div>
            <div className="min-w-0">
              <h1 className="font-bold text-slate-900 text-base truncate">
                Dashboard สรุปยอด & บัญชีครอบครัว
              </h1>
              <p className="text-xs text-slate-500 truncate">
                {isViewingToday
                  ? `อัปเดตแบบ Real-time • วันนี้ (${selectedDateLabel})`
                  : `กำลังดูข้อมูลย้อนหลัง • วันที่ ${selectedDateLabel}`}
              </p>
            </div>
          </div>
          <div className="flex items-center gap-2 shrink-0">
            <button
              type="button"
              onClick={fetchTransactions}
              className="p-2.5 rounded-xl bg-slate-100 hover:bg-slate-200 text-slate-700 transition"
              title="รีเฟรชข้อมูล"
            >
              <RefreshCw className={`w-4 h-4 ${loading ? 'animate-spin' : ''}`} />
            </button>
            <Link
              href="/settings"
              className="p-2.5 rounded-xl bg-slate-100 hover:bg-slate-200 text-slate-700 transition"
              title="ตั้งค่าระบบ (ผู้ดูแลร้าน)"
            >
              <Settings className="w-4 h-4" />
            </Link>
          </div>
        </div>

        {/* GLOBAL DATE PICKER BAR (Syncs Cards, Charts, Peak Hours, Tax Year & Table) */}
        <div className="flex flex-wrap items-center justify-between gap-2 pt-2.5 border-t border-slate-100">
          <div className="flex items-center gap-1.5">
            <button
              type="button"
              onClick={() => shiftSelectedDate(-1)}
              className="p-2 rounded-xl bg-slate-100 hover:bg-slate-200 text-slate-700 transition active:scale-95"
              title="วันก่อนหน้า"
            >
              <ChevronLeft className="w-4 h-4" />
            </button>

            <div className="relative flex items-center">
              <Calendar className="w-3.5 h-3.5 text-indigo-600 absolute left-2.5 pointer-events-none" />
              <input
                type="date"
                max={todayDateStr}
                value={selectedDate}
                onChange={(e) => {
                  if (e.target.value) {
                    setSelectedDate(e.target.value);
                    setShowAllDatesInTable(false);
                  }
                }}
                aria-label="เลือกวันที่ดูสรุปบัญชี"
                className="pl-8 pr-2.5 py-1.5 rounded-xl border border-slate-300 text-xs font-bold text-slate-800 bg-white focus:outline-none focus:ring-2 focus:ring-indigo-500"
              />
            </div>

            <button
              type="button"
              disabled={isViewingToday}
              onClick={() => shiftSelectedDate(1)}
              className="p-2 rounded-xl bg-slate-100 hover:bg-slate-200 disabled:opacity-40 text-slate-700 transition active:scale-95"
              title="วันถัดไป"
            >
              <ChevronRight className="w-4 h-4" />
            </button>
          </div>

          <div className="flex items-center gap-1.5">
            {!isViewingToday && (
              <button
                type="button"
                onClick={() => {
                  setSelectedDate(todayDateStr);
                  setShowAllDatesInTable(false);
                }}
                className="px-3 py-1.5 rounded-xl bg-indigo-600 hover:bg-indigo-700 text-white text-xs font-bold transition active:scale-95"
              >
                กลับมาวันนี้
              </button>
            )}
            <span className="text-[11px] font-semibold px-2.5 py-1 rounded-full bg-indigo-50 text-indigo-700 border border-indigo-200">
              {isViewingToday ? `วันนี้ • ${selectedDateShort}` : `วันที่ ${selectedDateShort}`}
            </span>
          </div>
        </div>
      </header>

      {/* DAILY CLOSING TELEGRAM BANNER */}
      <section className="bg-gradient-to-r from-sky-900 via-indigo-900 to-slate-900 text-white rounded-2xl p-4 shadow-sm space-y-3">
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
          <div className="space-y-0.5">
            <div className="inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full bg-sky-500/20 border border-sky-400/30 text-sky-300 text-[11px] font-bold">
              <Sparkles className="w-3.5 h-3.5" /> รายงานสรุปยอดประจำวัน ({selectedDateShort})
            </div>
            <h2 className="font-bold text-sm sm:text-base text-white">
              สรุปยอดขายปิดร้านส่งเข้ากลุ่ม Telegram
            </h2>
            <p className="text-xs text-slate-300">
              กดส่งสรุปยอดขาย {isViewingToday ? 'วันนี้' : `วันที่ ${selectedDateLabel}`} (รับ ฿{todayStats.totalIncome.toLocaleString()} | กำไร ฿{todayStats.netProfit.toLocaleString()} | {todayStats.billCount} บิล) แจ้งทุกคนในบ้านทันที
            </p>
          </div>

          <button
            type="button"
            disabled={isSendingTelegram}
            onClick={handleSendDailyClosingToTelegram}
            className="px-4 py-3 rounded-xl bg-sky-500 hover:bg-sky-400 text-slate-950 font-extrabold text-xs inline-flex items-center justify-center gap-2 shadow-md shadow-sky-500/20 transition active:scale-95 disabled:opacity-50 shrink-0"
          >
            {isSendingTelegram ? (
              <>
                <Loader2 className="w-4 h-4 animate-spin" />
                กำลังส่งรายงานเข้า Telegram...
              </>
            ) : (
              <>
                <Send className="w-4 h-4" />
                📢 กดส่งสรุปยอดปิดร้านเข้า Telegram
              </>
            )}
          </button>
        </div>

        {telegramStatus && (
          <div
            className={`p-3 rounded-xl text-xs font-semibold flex items-center gap-2 ${
              telegramStatus.type === 'success'
                ? 'bg-emerald-500/25 border border-emerald-400/50 text-emerald-200'
                : 'bg-rose-500/25 border border-rose-400/50 text-rose-200'
            }`}
          >
            {telegramStatus.type === 'success' ? (
              <CheckCircle2 className="w-4 h-4 shrink-0" />
            ) : (
              <AlertCircle className="w-4 h-4 shrink-0" />
            )}
            <span>{telegramStatus.text}</span>
          </div>
        )}
      </section>

      {/* SELECTED DAY SUMMARY CARDS */}
      <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
        {/* Card 1: Total Income (split QR & Cash) */}
        <div className="bg-white rounded-2xl p-4 shadow-sm border border-emerald-200/80">
          <div className="flex items-center justify-between text-emerald-600 mb-1">
            <span className="text-xs font-bold">
              {isViewingToday ? 'รายรับวันนี้' : `รายรับ (${selectedDateShort})`}
            </span>
            <TrendingUp className="w-4 h-4" />
          </div>
          <p className="text-xl sm:text-2xl font-extrabold text-emerald-700">
            ฿{todayStats.totalIncome.toLocaleString('th-TH', { minimumFractionDigits: 2 })}
          </p>
          <div className="mt-2 pt-2 border-t border-slate-100 text-[11px] text-slate-500 space-y-0.5">
            <div className="flex justify-between">
              <span>สแกน QR/โอน:</span>
              <span className="font-semibold text-slate-700">
                ฿{todayStats.qrIncome.toLocaleString('th-TH')}
              </span>
            </div>
            <div className="flex justify-between">
              <span>เงินสด:</span>
              <span className="font-semibold text-slate-700">
                ฿{todayStats.cashIncome.toLocaleString('th-TH')}
              </span>
            </div>
          </div>
        </div>

        {/* Card 2: Total Expense */}
        <div className="bg-white rounded-2xl p-4 shadow-sm border border-rose-200/80">
          <div className="flex items-center justify-between text-rose-600 mb-1">
            <span className="text-xs font-bold">
              {isViewingToday ? 'รายจ่ายวันนี้' : `รายจ่าย (${selectedDateShort})`}
            </span>
            <TrendingDown className="w-4 h-4" />
          </div>
          <p className="text-xl sm:text-2xl font-extrabold text-rose-600">
            ฿{todayStats.totalExpense.toLocaleString('th-TH', { minimumFractionDigits: 2 })}
          </p>
          <p className="mt-2 pt-2 border-t border-slate-100 text-[11px] text-slate-400">
            รวมค่าวัตถุดิบและค่าใช้จ่ายของวันที่เลือก
          </p>
        </div>

        {/* Card 3: Net Profit */}
        <div className="bg-white rounded-2xl p-4 shadow-sm border border-indigo-200/80">
          <div className="flex items-center justify-between text-indigo-600 mb-1">
            <span className="text-xs font-bold">
              {isViewingToday ? 'กำไรสุทธิวันนี้' : `กำไรสุทธิ (${selectedDateShort})`}
            </span>
            <Wallet className="w-4 h-4" />
          </div>
          <p
            className={`text-xl sm:text-2xl font-extrabold ${
              todayStats.netProfit >= 0 ? 'text-indigo-700' : 'text-rose-600'
            }`}
          >
            ฿{todayStats.netProfit.toLocaleString('th-TH', { minimumFractionDigits: 2 })}
          </p>
          <p className="mt-2 pt-2 border-t border-slate-100 text-[11px] text-slate-400">
            รายรับรวม หักลบ รายจ่ายรวม
          </p>
        </div>

        {/* Card 4: Bill Count */}
        <div className="bg-white rounded-2xl p-4 shadow-sm border border-amber-200/80">
          <div className="flex items-center justify-between text-amber-600 mb-1">
            <span className="text-xs font-bold">
              {isViewingToday ? 'จำนวนบิลวันนี้' : `จำนวนบิล (${selectedDateShort})`}
            </span>
            <Receipt className="w-4 h-4" />
          </div>
          <p className="text-xl sm:text-2xl font-extrabold text-slate-900">
            {todayStats.billCount} <span className="text-sm font-semibold">รายการ</span>
          </p>
          <p className="mt-2 pt-2 border-t border-slate-100 text-[11px] text-slate-400">
            เฉลี่ยบิลละ{' '}
            ฿
            {todayStats.billCount > 0
              ? Math.round(todayStats.totalIncome / todayStats.billCount).toLocaleString('th-TH')
              : 0}
          </p>
        </div>
      </div>

      {/* TAX & E-PAYMENT QUOTA METERS (โควต้าภาษีและเกณฑ์ส่งสรรพากร) */}
      <section className="bg-white rounded-2xl sm:rounded-3xl p-3.5 sm:p-5 shadow-sm border border-slate-200/80 space-y-3 sm:space-y-4">
        {/* Accordion Toggle Header for Mobile & Desktop */}
        <div
          onClick={() => setIsTaxMeterOpen((prev) => !prev)}
          className="flex flex-col sm:flex-row sm:items-center justify-between gap-2.5 cursor-pointer select-none"
        >
          <div className="flex items-center justify-between sm:justify-start gap-2.5">
            <div className="flex items-center gap-2.5 min-w-0">
              <div className="w-9 h-9 sm:w-10 sm:h-10 rounded-xl sm:rounded-2xl bg-amber-500/10 text-amber-600 flex items-center justify-center font-bold shrink-0">
                <Scale className="w-4 h-4 sm:w-5 sm:h-5" />
              </div>
              <div className="min-w-0">
                <div className="flex items-center gap-1.5 sm:gap-2">
                  <h2 className="font-bold text-xs sm:text-base text-slate-900 truncate">
                    มิเตอร์เช็คโควต้าภาษี &amp; เกณฑ์ส่งสรรพากร
                  </h2>
                  <span className="px-2 py-0.5 rounded-full bg-amber-100 text-amber-800 text-[9px] sm:text-[10px] font-extrabold shrink-0">
                    ปี {ytdTaxStats.year + 543}
                  </span>
                </div>
                <p className="text-[10px] sm:text-xs text-slate-500 truncate">
                  คำนวณยอดสะสมทั้งปี เพื่อทราบโควต้าที่เหลือก่อนเข้าเกณฑ์ภาษี
                </p>
              </div>
            </div>

            {/* Toggle Arrow on Mobile */}
            <div className="sm:hidden p-1 rounded-lg bg-slate-100 text-slate-600">
              {isTaxMeterOpen ? (
                <ChevronUp className="w-4 h-4" />
              ) : (
                <ChevronDown className="w-4 h-4" />
              )}
            </div>
          </div>

          <div className="flex items-center justify-between sm:justify-end gap-2">
            <div className="flex items-center gap-1.5 text-[11px] sm:text-xs text-slate-600 font-semibold bg-slate-50 px-2.5 py-1 sm:px-3 sm:py-1.5 rounded-xl border border-slate-200 shrink-0">
              <Landmark className="w-3.5 h-3.5 text-emerald-600" />
              <span>
                ยอดขายสะสมปีนี้: <strong>฿{ytdTaxStats.totalIncome.toLocaleString('th-TH', { minimumFractionDigits: 2 })}</strong>
              </span>
            </div>
            {/* Desktop Toggle icon */}
            <div className="hidden sm:flex items-center gap-1 text-xs font-bold text-slate-400 hover:text-slate-600">
              <span>{isTaxMeterOpen ? 'ย่อแถบ' : 'ดูกล่องมิเตอร์'}</span>
              {isTaxMeterOpen ? (
                <ChevronUp className="w-4 h-4" />
              ) : (
                <ChevronDown className="w-4 h-4" />
              )}
            </div>
          </div>
        </div>

        {/* Compact Mobile Strip when Collapsed */}
        {!isTaxMeterOpen && (
          <div
            onClick={() => setIsTaxMeterOpen(true)}
            className="sm:hidden p-2.5 bg-slate-50 rounded-xl border border-dashed border-slate-200 flex items-center justify-between text-xs text-slate-600 cursor-pointer active:scale-98 transition"
          >
            <div className="space-y-0.5">
              <div className="flex items-center gap-1.5 text-[11px]">
                <span className="w-1.5 h-1.5 rounded-full bg-emerald-500" />
                <span>ปลอดภาษีเหลือ: <strong>฿{Math.max(0, 525000 - ytdTaxStats.totalIncome).toLocaleString('th-TH')}</strong></span>
              </div>
              <div className="flex items-center gap-1.5 text-[11px] text-slate-500">
                <span className="w-1.5 h-1.5 rounded-full bg-sky-500" />
                <span>e-Payment: <strong>{ytdTaxStats.bankTxCount}/3,000 ครั้ง</strong></span>
              </div>
            </div>
            <span className="text-[10px] font-bold text-indigo-600 bg-indigo-50 px-2 py-1 rounded-lg">
              แตะเพื่อกางดู ▾
            </span>
          </div>
        )}

        {/* Expanded 3 TAX METERS GRID (Respects toggle on both mobile and desktop) */}
        <div className={`${isTaxMeterOpen ? 'block' : 'hidden'} space-y-4 pt-2 border-t border-slate-100`}>
          <div className="grid grid-cols-1 md:grid-cols-3 gap-3.5">
          {/* METER 1: e-Payment Bank Report (3,000 txs or 400 txs & 2M THB) */}
          {(() => {
            const isOverTxs = ytdTaxStats.bankTxCount >= 3000;
            const isOverAmount = ytdTaxStats.bankTxCount >= 400 && ytdTaxStats.bankIncome >= 2000000;
            const isTriggered = isOverTxs || isOverAmount;
            const isWarning =
              !isTriggered &&
              (ytdTaxStats.bankTxCount >= 2400 ||
                (ytdTaxStats.bankTxCount >= 320 && ytdTaxStats.bankIncome >= 1600000));

            const txPercent = Math.min(100, (ytdTaxStats.bankTxCount / 3000) * 100);
            const tx400Percent = Math.min(100, (ytdTaxStats.bankTxCount / 400) * 100);
            const amt2mPercent = Math.min(100, (ytdTaxStats.bankIncome / 2000000) * 100);
            const remainingTx = Math.max(0, 3000 - ytdTaxStats.bankTxCount);

            return (
              <div className="rounded-2xl p-4 bg-slate-50/80 border border-slate-200/90 flex flex-col justify-between space-y-3">
                <div>
                  <div className="flex items-center justify-between mb-1.5">
                    <span className="text-xs font-bold text-slate-800 flex items-center gap-1.5">
                      <ShieldCheck className="w-4 h-4 text-sky-600" />
                      1. เกณฑ์ e-Payment ธนาคาร
                    </span>
                    <span
                      className={`text-[10px] font-extrabold px-2 py-0.5 rounded-full ${
                        isTriggered
                          ? 'bg-rose-100 text-rose-800'
                          : isWarning
                          ? 'bg-amber-100 text-amber-800'
                          : 'bg-emerald-100 text-emerald-800'
                      }`}
                    >
                      {isTriggered
                        ? 'เข้าเกณฑ์รายงานแล้ว'
                        : isWarning
                        ? 'ใกล้ถึงเกณฑ์'
                        : 'ปกติ (ปลอดภัย)'}
                    </span>
                  </div>
                  <p className="text-[11px] text-slate-500">
                    นับเฉพาะยอดโอนเข้าบัญชี (3,000 ครั้ง หรือ 400 ครั้ง + 2 ล้านบาท/ปี)
                  </p>
                </div>

                <div className="space-y-2.5">
                  <div>
                    <div className="flex justify-between text-xs font-semibold mb-1">
                      <span className="text-slate-600">เกณฑ์ A (จำนวนครั้ง):</span>
                      <span className="text-slate-900 font-bold">
                        {ytdTaxStats.bankTxCount.toLocaleString()} / 3,000 ครั้ง
                      </span>
                    </div>
                    <div className="w-full h-2 rounded-full bg-slate-200 overflow-hidden">
                      <div
                        className={`h-full rounded-full transition-all duration-500 ${
                          isTriggered
                            ? 'bg-rose-500'
                            : isWarning
                            ? 'bg-amber-500'
                            : 'bg-emerald-500'
                        }`}
                        style={{ width: `${txPercent}%` }}
                      />
                    </div>
                  </div>

                  <div>
                    <div className="flex justify-between text-xs font-semibold mb-1">
                      <span className="text-slate-600">เกณฑ์ B (400 ครั้ง + 2 ล้าน):</span>
                      <span className="text-slate-900 font-bold">
                        {ytdTaxStats.bankTxCount}/400 • ฿{ytdTaxStats.bankIncome.toLocaleString('th-TH', { minimumFractionDigits: 2 })}
                      </span>
                    </div>
                    <div className="w-full h-2 rounded-full bg-slate-200 overflow-hidden">
                      <div
                        className={`h-full rounded-full transition-all duration-500 ${
                          isOverAmount ? 'bg-rose-500' : 'bg-sky-500'
                        }`}
                        style={{ width: `${Math.min(tx400Percent, amt2mPercent)}%` }}
                      />
                    </div>
                  </div>

                  <div className="pt-2 border-t border-slate-200/70 text-xs space-y-1">
                    <div className="flex justify-between text-slate-600">
                      <span>เหลือโควต้า (เกณฑ์ 3,000 ครั้ง):</span>
                      <strong className="text-emerald-700">
                        อีก {remainingTx.toLocaleString()} ครั้ง
                      </strong>
                    </div>
                    <p className="text-[10px] text-slate-400">
                      หมายเหตุ: แอป Merchant Pro รวมยอดโอนเข้าบัญชีวันละ 1 รอบ ทำให้จำนวนครั้งเข้าบัญชีจริงน้อยกว่าจำนวนบิล
                    </p>
                  </div>
                </div>
              </div>
            );
          })()}

          {/* METER 2: Zero Personal Income Tax Threshold (525,000 THB) */}
          {(() => {
            const taxFreeCeiling = 525000;
            const filingThreshold = 60000;
            const remainingQuota = Math.max(0, taxFreeCeiling - ytdTaxStats.totalIncome);
            const percent = Math.min(
              100,
              (ytdTaxStats.totalIncome / taxFreeCeiling) * 100
            );
            const isExceeded = ytdTaxStats.totalIncome > taxFreeCeiling;
            const mustFileReturn = ytdTaxStats.totalIncome > filingThreshold;
            const isNear = !isExceeded && percent >= 80;

            return (
              <div className="rounded-2xl p-4 bg-emerald-50/50 border border-emerald-200/90 flex flex-col justify-between space-y-3">
                <div>
                  <div className="flex items-center justify-between mb-1.5">
                    <span className="text-xs font-bold text-slate-800 flex items-center gap-1.5">
                      <Wallet className="w-4 h-4 text-emerald-600" />
                      2. โควต้าปลอดภาษีเงินได้ (0%)
                    </span>
                    <span
                      className={`text-[10px] font-extrabold px-2 py-0.5 rounded-full ${
                        isExceeded
                          ? 'bg-amber-100 text-amber-800'
                          : 'bg-emerald-100 text-emerald-800'
                      }`}
                    >
                      {isExceeded ? 'เริ่มคิดภาษี 5%' : 'ภาษีที่ต้องจ่าย 0 บาท'}
                    </span>
                  </div>
                  <p className="text-[11px] text-slate-500">
                    หักเหมา 60% + ลดหย่อนส่วนตัว 60,000 บ. (เงินได้สุทธิไม่เกิน 150,000 บ.)
                  </p>
                </div>

                <div className="space-y-2">
                  <div>
                    <div className="flex justify-between text-xs font-semibold mb-1">
                      <span className="text-slate-600">ยอดขายรวมทั้งปี:</span>
                      <span className="text-slate-900 font-bold">
                        ฿{ytdTaxStats.totalIncome.toLocaleString('th-TH', { minimumFractionDigits: 2 })} / ฿525,000
                      </span>
                    </div>
                    <div className="w-full h-2 rounded-full bg-slate-200 overflow-hidden">
                      <div
                        className={`h-full rounded-full transition-all duration-500 ${
                          isExceeded
                            ? 'bg-amber-500'
                            : isNear
                            ? 'bg-emerald-500'
                            : 'bg-emerald-600'
                        }`}
                        style={{ width: `${percent}%` }}
                      />
                    </div>
                  </div>

                  <div className="pt-2 border-t border-emerald-200/70 text-xs space-y-1">
                    <div className="flex justify-between text-slate-700">
                      <span>เหลือโควต้าปลอดภาษี:</span>
                      <strong className="text-emerald-700 text-sm">
                        ฿{remainingQuota.toLocaleString('th-TH', { minimumFractionDigits: 2 })}
                      </strong>
                    </div>
                    <p className="text-[10px] text-slate-500">
                      {isExceeded
                        ? 'ยอดขายเกิน 525,000 บ. ส่วนที่เกินเริ่มคำนวณภาษีขั้นบันได 5% (ต้องยื่นแบบ ภ.ง.ด.90/94)'
                        : mustFileReturn
                        ? 'ภาษีที่ต้องจ่าย 0 บาท แต่ยอดขายเกิน 60,000 บ./ปี มีหน้าที่ยื่นแบบ ภ.ง.ด.90/94'
                        : 'ขายได้อีกตามจำนวนนี้โดยไม่ต้องเสียภาษี (หากเกิน 60,000 บ./ปี ต้องยื่นแบบ ภ.ง.ด.90 แม้จ่าย 0 บ.)'}
                    </p>
                  </div>
                </div>
              </div>
            );
          })()}

          {/* METER 3: VAT Ceiling (1,800,000 THB) */}
          {(() => {
            const vatCeiling = 1800000;
            const remainingVatQuota = Math.max(0, vatCeiling - ytdTaxStats.totalIncome);
            const vatPercent = Math.min(
              100,
              (ytdTaxStats.totalIncome / vatCeiling) * 100
            );
            const isVatExceeded = ytdTaxStats.totalIncome >= vatCeiling;
            const isVatNear = !isVatExceeded && vatPercent >= 80;

            return (
              <div className="rounded-2xl p-4 bg-slate-50/80 border border-slate-200/90 flex flex-col justify-between space-y-3">
                <div>
                  <div className="flex items-center justify-between mb-1.5">
                    <span className="text-xs font-bold text-slate-800 flex items-center gap-1.5">
                      <Receipt className="w-4 h-4 text-indigo-600" />
                      3. เพดานภาษีมูลค่าเพิ่ม (VAT 7%)
                    </span>
                    <span
                      className={`text-[10px] font-extrabold px-2 py-0.5 rounded-full ${
                        isVatExceeded
                          ? 'bg-rose-100 text-rose-800'
                          : isVatNear
                          ? 'bg-amber-100 text-amber-800'
                          : 'bg-indigo-100 text-indigo-800'
                      }`}
                    >
                      {isVatExceeded ? 'ต้องจด VAT' : 'ยังไม่ต้องจด VAT'}
                    </span>
                  </div>
                  <p className="text-[11px] text-slate-500">
                    เกณฑ์ยอดขายรวม 1.8 ล้านบาทต่อปี หากเกินต้องจดทะเบียนภาษีมูลค่าเพิ่ม
                  </p>
                </div>

                <div className="space-y-2">
                  <div>
                    <div className="flex justify-between text-xs font-semibold mb-1">
                      <span className="text-slate-600">ยอดขายสะสม:</span>
                      <span className="text-slate-900 font-bold">
                        ฿{ytdTaxStats.totalIncome.toLocaleString('th-TH', { minimumFractionDigits: 2 })} / ฿1,800,000
                      </span>
                    </div>
                    <div className="w-full h-2 rounded-full bg-slate-200 overflow-hidden">
                      <div
                        className={`h-full rounded-full transition-all duration-500 ${
                          isVatExceeded
                            ? 'bg-rose-500'
                            : isVatNear
                            ? 'bg-amber-500'
                            : 'bg-indigo-600'
                        }`}
                        style={{ width: `${vatPercent}%` }}
                      />
                    </div>
                  </div>

                  <div className="pt-2 border-t border-slate-200/70 text-xs space-y-1">
                    <div className="flex justify-between text-slate-700">
                      <span>เหลือโควต้าก่อนจด VAT:</span>
                      <strong className="text-indigo-700">
                        ฿{remainingVatQuota.toLocaleString('th-TH', { minimumFractionDigits: 2 })}
                      </strong>
                    </div>
                    <p className="text-[10px] text-slate-400">
                      {isVatExceeded
                        ? 'ยอดขายเกิน 1.8 ล้านบาท มีหน้าที่ต้องจด VAT ภายใน 30 วัน'
                        : 'ไม่รวมหมวด "เติมเงินทอนเข้าเก๊ะ" เพื่อความแม่นยำของยอดขายจริง'}
                    </p>
                  </div>
                </div>
              </div>
            );
          })()}
        </div>

        {/* HELPFUL NOTE */}
        <div className="p-3 bg-amber-50/70 rounded-2xl border border-amber-200/80 text-[11px] text-amber-900 flex items-start gap-2">
          <Info className="w-4 h-4 text-amber-600 shrink-0 mt-0.5" />
          <div>
            <strong>สรุปกฎหมายภาษีร้านค้าบุคคลธรรมดา (มาตรา 40(8)):</strong> หักค่าใช้จ่ายเหมาได้ 60% + ลดหย่อนส่วนตัว 60,000 บ. หากยอดขายทั้งปีไม่เกิน <strong>525,000 บาท</strong> ภาษีที่ต้องจ่าย = <strong>0 บาท</strong> (แต่หากยอดขายเกิน 60,000 บ./ปี สำหรับโสด หรือ 120,000 บ./ปี สำหรับสมรส มีหน้าที่ยื่นแบบ ภ.ง.ด.90/94) • หากยอดขายตั้งแต่ <strong>1,000,000 บ./ปี</strong> ขึ้นไป ให้เทียบภาษีเหมา 0.5% (มาตรา 48(2)) และหากเกิน <strong>1,800,000 บ./ปี</strong> ต้องจด VAT 7% ภายใน 30 วัน
          </div>
        </div>
        </div>
      </section>

      {/* CHART 1: INCOME VS EXPENSE (7 DAYS / MONTHLY) */}
      <section className="bg-white rounded-3xl p-4 sm:p-5 shadow-sm border border-slate-200/80">
        <div className="flex flex-wrap items-center justify-between gap-2 mb-4">
          <div>
            <h2 className="font-bold text-sm text-slate-900">
              กราฟเปรียบเทียบรายรับ - รายจ่าย
            </h2>
            <p className="text-xs text-slate-500">
              วิเคราะห์แนวโน้มรายได้และต้นทุนของร้าน
            </p>
          </div>
          <div className="flex bg-slate-100 p-1 rounded-xl">
            <button
              type="button"
              onClick={() => setChartPeriod('7days')}
              className={`px-3 py-1.5 rounded-lg text-xs font-bold transition ${
                chartPeriod === '7days'
                  ? 'bg-white text-slate-900 shadow-sm'
                  : 'text-slate-600'
              }`}
            >
              ย้อนหลัง 7 วัน
            </button>
            <button
              type="button"
              onClick={() => setChartPeriod('monthly')}
              className={`px-3 py-1.5 rounded-lg text-xs font-bold transition ${
                chartPeriod === 'monthly'
                  ? 'bg-white text-slate-900 shadow-sm'
                  : 'text-slate-600'
              }`}
            >
              รายเดือน
            </button>
          </div>
        </div>

        <div className="h-64 w-full">
          <ResponsiveContainer width="100%" height="100%">
            <BarChart data={incomeExpenseChartData}>
              <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
              <XAxis dataKey="label" tick={{ fontSize: 11 }} />
              <YAxis tick={{ fontSize: 11 }} />
              <Tooltip />
              <Legend wrapperStyle={{ fontSize: '12px' }} />
              <Bar dataKey="รายรับ" fill="#10b981" radius={[6, 6, 0, 0]} />
              <Bar dataKey="รายจ่าย" fill="#f43f5e" radius={[6, 6, 0, 0]} />
            </BarChart>
          </ResponsiveContainer>
        </div>
      </section>

      {/* CHART 2 & 3: EXPENSE PIE CHART + PEAK HOURS CHART */}
      <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
        {/* Pie Chart: Expense Breakdown by Category */}
        <section className="bg-white rounded-3xl p-4 sm:p-5 shadow-sm border border-slate-200/80">
          <div className="flex items-center gap-2 mb-3">
            <PieChartIcon className="w-4 h-4 text-rose-600" />
            <h2 className="font-bold text-sm text-slate-900">
              สัดส่วนรายจ่ายแยกตามหมวดหมู่
            </h2>
          </div>

          {expensePieData.length === 0 ? (
            <div className="h-56 flex items-center justify-center text-xs text-slate-400">
              ยังไม่มีข้อมูลรายจ่ายสำหรับสร้างกราฟวงกลม
            </div>
          ) : (
            <div className="h-60 w-full">
              <ResponsiveContainer width="100%" height="100%">
                <PieChart>
                  <Pie
                    data={expensePieData}
                    cx="50%"
                    cy="45%"
                    innerRadius={42}
                    outerRadius={72}
                    paddingAngle={3}
                    dataKey="value"
                    nameKey="name"
                  >
                    {expensePieData.map((_, idx) => (
                      <Cell key={idx} fill={PIE_COLORS[idx % PIE_COLORS.length]} />
                    ))}
                  </Pie>
                  <Tooltip
                    formatter={(value: unknown) => [
                      `฿${Number(value || 0).toLocaleString('th-TH', { minimumFractionDigits: 2 })}`,
                      'ยอดรายจ่าย',
                    ]}
                  />
                  <Legend wrapperStyle={{ fontSize: '11px' }} />
                </PieChart>
              </ResponsiveContainer>
            </div>
          )}
        </section>

        {/* Peak Hours Chart */}
        <section className="bg-white rounded-3xl p-4 sm:p-5 shadow-sm border border-slate-200/80">
          <div className="flex items-center gap-2 mb-3">
            <Clock className="w-4 h-4 text-indigo-600" />
            <h2 className="font-bold text-sm text-slate-900">
              ช่วงเวลาขายดี ({selectedDateShort})
            </h2>
          </div>
          <div className="h-60 w-full">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={peakHoursData}>
                <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                <XAxis dataKey="hour" tick={{ fontSize: 10 }} />
                <YAxis tick={{ fontSize: 10 }} />
                <Tooltip />
                <Bar dataKey="ยอดขาย" fill="#6366f1" radius={[6, 6, 0, 0]} />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </section>
      </div>

      {/* TRANSACTIONS TABLE + FILTERS + CSV EXPORT */}
      <section className="bg-white rounded-3xl p-4 sm:p-5 shadow-sm border border-slate-200/80 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-2">
            <Filter className="w-4 h-4 text-slate-600" />
            <h2 className="font-bold text-sm text-slate-900">
              รายการธุรกรรม{showAllDatesInTable ? 'ทั้งหมด' : ` (${selectedDateShort})`} ({filteredTransactions.length} รายการ)
            </h2>
          </div>

          <button
            type="button"
            onClick={handleExportCsv}
            className="px-4 py-2 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white font-bold text-xs flex items-center gap-1.5 shadow-sm transition"
          >
            <Download className="w-4 h-4" />
            Export เป็นไฟล์ CSV (UTF-8 ภาษาไทย)
          </button>
        </div>

        {/* Filter Controls */}
        <div className="grid grid-cols-1 sm:grid-cols-3 gap-2.5">
          <div>
            <label className="block text-[11px] font-semibold text-slate-500 mb-1">
              กรองตามประเภท
            </label>
            <select
              value={filterType}
              onChange={(e) =>
                setFilterType(e.target.value as 'all' | 'income' | 'expense')
              }
              className="w-full px-3 py-2 rounded-xl border border-slate-300 text-xs font-semibold bg-white"
            >
              <option value="all">ทั้งหมด (รายรับ + รายจ่าย)</option>
              <option value="income">เฉพาะรายรับ (Income)</option>
              <option value="expense">เฉพาะรายจ่าย (Expense)</option>
            </select>
          </div>

          <div>
            <label className="block text-[11px] font-semibold text-slate-500 mb-1">
              ขอบเขตวันที่ในตาราง
            </label>
            <div className="grid grid-cols-2 gap-1.5">
              <button
                type="button"
                onClick={() => setShowAllDatesInTable(false)}
                className={`py-2 px-2.5 rounded-xl text-xs font-bold border transition ${
                  !showAllDatesInTable
                    ? 'bg-indigo-600 text-white border-indigo-600'
                    : 'bg-white text-slate-600 border-slate-300'
                }`}
              >
                เฉพาะ {selectedDateShort}
              </button>
              <button
                type="button"
                onClick={() => setShowAllDatesInTable(true)}
                className={`py-2 px-2.5 rounded-xl text-xs font-bold border transition ${
                  showAllDatesInTable
                    ? 'bg-indigo-600 text-white border-indigo-600'
                    : 'bg-white text-slate-600 border-slate-300'
                }`}
              >
                ดูทุกวันรวมกัน
              </button>
            </div>
          </div>

          <div className="flex items-end">
            <button
              type="button"
              onClick={() => {
                setFilterType('all');
                setSelectedDate(todayDateStr);
                setShowAllDatesInTable(false);
              }}
              className="w-full py-2 px-3 rounded-xl bg-slate-100 hover:bg-slate-200 text-slate-700 text-xs font-semibold transition"
            >
              รีเซ็ตกลับเป็นวันนี้
            </button>
          </div>
        </div>

        {/* 1. Mobile Card View (block md:hidden) */}
        <div className="block md:hidden space-y-2.5">
          {filteredTransactions.length === 0 ? (
            <div className="py-8 text-center text-slate-400 text-xs">
              ไม่พบรายการธุรกรรมตามเงื่อนไขที่เลือก
            </div>
          ) : (
            filteredTransactions.map((tx) => {
              const isIncome = tx.type === 'income';
              const isDeleting = deletingId === tx.id;

              return (
                <div
                  key={tx.id}
                  className="bg-slate-50/90 border border-slate-200/90 rounded-2xl p-3 shadow-xs space-y-2"
                >
                  <div className="flex items-center justify-between">
                    <div className="flex items-center gap-1.5">
                      <span
                        className={`px-2 py-0.5 rounded-md text-[10px] font-bold ${
                          isIncome
                            ? 'bg-emerald-100 text-emerald-800'
                            : 'bg-rose-100 text-rose-800'
                        }`}
                      >
                        {isIncome ? 'รายรับ' : 'รายจ่าย'}
                      </span>
                      <span className="text-[10px] text-slate-500 font-medium bg-white px-2 py-0.5 rounded-md border border-slate-200">
                        {tx.payment_method || '-'}
                      </span>
                    </div>

                    <span className="text-[11px] text-slate-400">
                      {new Date(tx.created_at).toLocaleString('th-TH', {
                        day: '2-digit',
                        month: 'short',
                        hour: '2-digit',
                        minute: '2-digit',
                      })}
                    </span>
                  </div>

                  <div className="flex items-start justify-between gap-2">
                    <div className="min-w-0">
                      <div className="font-bold text-xs text-slate-900 truncate">
                        {tx.category || '-'}
                      </div>
                      {tx.sender_or_note && (
                        <p className="text-[11px] text-slate-600 line-clamp-1 mt-0.5">
                          {tx.sender_or_note}
                        </p>
                      )}
                      <div className="flex items-center gap-2 mt-1 text-[10px] text-slate-400">
                        {tx.recorded_by && <span>ผู้จด: {tx.recorded_by}</span>}
                        {tx.ref_id && (
                          <span className="font-mono text-indigo-600 truncate max-w-[120px]">
                            Ref: {tx.ref_id}
                          </span>
                        )}
                      </div>
                    </div>

                    <div className="text-right shrink-0">
                      <div
                        className={`font-extrabold text-sm ${
                          isIncome ? 'text-emerald-600' : 'text-rose-600'
                        }`}
                      >
                        {isIncome ? '+' : '-'}
                        {Number(tx.amount).toLocaleString('th-TH', {
                          minimumFractionDigits: 2,
                        })}{' '}
                        ฿
                      </div>

                      <button
                        type="button"
                        disabled={isDeleting}
                        onClick={() => handleDeleteTransaction(tx)}
                        className="mt-1.5 inline-flex items-center gap-1 text-[10px] font-bold text-rose-600 bg-rose-50 hover:bg-rose-100 border border-rose-200 px-2 py-0.5 rounded-lg active:scale-95 transition disabled:opacity-50"
                        title="ลบรายการนี้"
                      >
                        <Trash2 className="w-3 h-3" />
                        <span>{isDeleting ? 'กำลังลบ...' : 'ลบรายการ'}</span>
                      </button>
                    </div>
                  </div>
                </div>
              );
            })
          )}
        </div>

        {/* 2. Desktop Table View (hidden md:block) */}
        <div className="hidden md:block overflow-x-auto">
          <table className="w-full text-left border-collapse min-w-[650px]">
            <thead>
              <tr className="border-b border-slate-200 text-[11px] text-slate-500 uppercase bg-slate-50">
                <th className="py-2.5 px-3 font-bold">วัน-เวลา</th>
                <th className="py-2.5 px-3 font-bold">ประเภท</th>
                <th className="py-2.5 px-3 font-bold">หมวดหมู่ / ช่องทาง</th>
                <th className="py-2.5 px-3 font-bold">หมายเหตุ / Ref ID</th>
                <th className="py-2.5 px-3 font-bold">ผู้บันทึก</th>
                <th className="py-2.5 px-3 font-bold text-right">จำนวนเงิน</th>
                <th className="py-2.5 px-3 font-bold text-center">จัดการ</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100 text-xs">
              {filteredTransactions.length === 0 ? (
                <tr>
                  <td colSpan={7} className="py-8 text-center text-slate-400">
                    ไม่พบรายการธุรกรรมตามเงื่อนไขที่เลือก
                  </td>
                </tr>
              ) : (
                filteredTransactions.map((tx) => {
                  const isDeleting = deletingId === tx.id;
                  return (
                    <tr key={tx.id} className="hover:bg-slate-50/80">
                      <td className="py-2.5 px-3 whitespace-nowrap text-slate-600">
                        {new Date(tx.created_at).toLocaleString('th-TH', {
                          day: '2-digit',
                          month: 'short',
                          hour: '2-digit',
                          minute: '2-digit',
                        })}
                      </td>
                      <td className="py-2.5 px-3">
                        <span
                          className={`px-2 py-0.5 rounded-md text-[10px] font-bold ${
                            tx.type === 'income'
                              ? 'bg-emerald-50 text-emerald-700'
                              : 'bg-rose-50 text-rose-700'
                          }`}
                        >
                          {tx.type === 'income' ? 'รายรับ' : 'รายจ่าย'}
                        </span>
                      </td>
                      <td className="py-2.5 px-3">
                        <div className="font-semibold text-slate-800">
                          {tx.category || '-'}
                        </div>
                        <div className="text-[10px] text-slate-400">
                          {tx.payment_method || '-'}
                        </div>
                      </td>
                      <td className="py-2.5 px-3 max-w-[220px]">
                        <div className="truncate text-slate-700">
                          {tx.sender_or_note || '-'}
                        </div>
                        {tx.ref_id && (
                          <div className="text-[10px] font-mono text-indigo-600 truncate">
                            Ref: {tx.ref_id}
                          </div>
                        )}
                      </td>
                      <td className="py-2.5 px-3 text-slate-600">
                        {tx.recorded_by || '-'}
                      </td>
                      <td
                        className={`py-2.5 px-3 font-bold text-right whitespace-nowrap ${
                          tx.type === 'income' ? 'text-emerald-600' : 'text-rose-600'
                        }`}
                      >
                        {tx.type === 'income' ? '+' : '-'}
                        {Number(tx.amount).toLocaleString('th-TH', {
                          minimumFractionDigits: 2,
                        })}{' '}
                        ฿
                      </td>
                      <td className="py-2.5 px-3 text-center whitespace-nowrap">
                        <button
                          type="button"
                          disabled={isDeleting}
                          onClick={() => handleDeleteTransaction(tx)}
                          className="p-1.5 rounded-lg text-rose-600 hover:bg-rose-50 border border-transparent hover:border-rose-200 transition disabled:opacity-50"
                          title="ลบรายการนี้"
                        >
                          <Trash2 className="w-4 h-4" />
                        </button>
                      </td>
                    </tr>
                  );
                })
              )}
            </tbody>
          </table>
        </div>
      </section>
    </div>
  );
}
