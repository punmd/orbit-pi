'use client';

import React, { useEffect, useState, useRef, useCallback } from 'react';
import { QRCodeSVG } from 'qrcode.react';
import { generatePosQrPayload, formatPromptPayDisplay } from '@/lib/emvco';
import {
  Store,
  Delete,
  RotateCcw,
  Banknote,
  CheckCircle2,
  ScanLine,
  Volume2,
  VolumeX,
  Sparkles,
  Wifi,
  Clock,
  ArrowUpRight,
  Maximize2,
  X,
  Sun,
} from 'lucide-react';
import Link from 'next/link';
import { supabase, ShopSettings, Transaction } from '@/lib/supabase';
import {
  speakPaymentReceived,
  warmUpSpeechVoices,
  unlockAudioPlayback,
  isAudioUnlocked,
} from '@/lib/speech';
import { notifyTelegram } from '@/lib/telegram';
import SlipQrScannerModal from '@/components/SlipQrScannerModal';

export default function PosHomePage() {
  const [shopSettings, setShopSettings] = useState<ShopSettings>({
    id: 1,
    shop_name: 'ร้านค้าครอบครัว (Zero-Token POS)',
    promptpay_id: '0812345678',
    webhook_secret: 'shop1234',
  });
  const [loadingSettings, setLoadingSettings] = useState<boolean>(true);

  // Amount string entered on Numpad ("" means Static Mode / 0)
  const [amountStr, setAmountStr] = useState<string>('');
  const [soundEnabled, setSoundEnabled] = useState<boolean>(true);
  const [isSavingManual, setIsSavingManual] = useState<boolean>(false);
  const [manualError, setManualError] = useState<string>('');
  const [scannerOpen, setScannerOpen] = useState<boolean>(false);
  const [isQrExpanded, setIsQrExpanded] = useState<boolean>(false);
  const [wakeLockActive, setWakeLockActive] = useState<boolean>(false);
  const [audioUnlocked, setAudioUnlocked] = useState<boolean>(false);

  // Realtime incoming payment popup state
  const [incomingAlert, setIncomingAlert] = useState<{
    amount: number;
    payment_method: string;
    sender_or_note?: string | null;
    timestamp: string;
  } | null>(null);

  // Recent transactions ticker at the bottom of POS
  const [recentIncomes, setRecentIncomes] = useState<Transaction[]>([]);
  const [realtimeConnected, setRealtimeConnected] = useState<boolean>(false);

  // Refs to access current dynamic amount and sound setting inside Realtime callback
  const amountNum = parseFloat(amountStr) || 0;
  const isDynamicMode = amountNum > 0;
  const amountNumRef = useRef<number>(0);
  const soundEnabledRef = useRef<boolean>(true);
  const alertTimeoutRef = useRef<NodeJS.Timeout | null>(null);
  const lastAlertedTxIdRef = useRef<string | null>(null);

  useEffect(() => {
    amountNumRef.current = amountNum;
  }, [amountNum]);

  useEffect(() => {
    soundEnabledRef.current = soundEnabled;
  }, [soundEnabled]);

  const getTodayBangkokStartIso = useCallback(() => {
    const todayStr = new Date().toLocaleDateString('sv-SE', { timeZone: 'Asia/Bangkok' });
    return `${todayStr}T00:00:00+07:00`;
  }, []);

  const isTodayBangkok = useCallback((isoStr?: string | null) => {
    if (!isoStr) return false;
    const todayStr = new Date().toLocaleDateString('sv-SE', { timeZone: 'Asia/Bangkok' });
    const txDateStr = new Date(isoStr).toLocaleDateString('sv-SE', { timeZone: 'Asia/Bangkok' });
    return txDateStr === todayStr;
  }, []);

  const triggerIncomeCelebration = useCallback((tx: Transaction) => {
    if (tx.id && lastAlertedTxIdRef.current === tx.id) {
      return; // Prevent duplicate firing for the same transaction ID
    }
    if (tx.id) {
      lastAlertedTxIdRef.current = tx.id;
    }

    const receivedAmount = Number(tx.amount) || 0;
    setIncomingAlert({
      amount: receivedAmount,
      payment_method: tx.payment_method || 'qr_auto',
      sender_or_note: tx.sender_or_note,
      timestamp: new Date(tx.created_at || Date.now()).toLocaleTimeString('th-TH', {
        hour: '2-digit',
        minute: '2-digit',
        second: '2-digit',
      }),
    });

    if (soundEnabledRef.current) {
      speakPaymentReceived(receivedAmount, {
        paymentMethod: tx.payment_method,
        senderNote: tx.sender_or_note,
      });
    }

    // Check if we are in Dynamic Mode and the received amount matches the set amount
    const currentSetAmount = amountNumRef.current;
    const isMatchedDynamic =
      currentSetAmount > 0 && Math.abs(receivedAmount - currentSetAmount) < 0.01;

    if (alertTimeoutRef.current) {
      clearTimeout(alertTimeoutRef.current);
    }

    alertTimeoutRef.current = setTimeout(() => {
      setIncomingAlert(null);
      if (isMatchedDynamic) {
        setAmountStr('');
      }
    }, 5000);
  }, []);

  // Screen Wake Lock API to prevent mobile screen from sleeping during POS operation
  useEffect(() => {
    let sentinel: any = null;

    const requestLock = async () => {
      if (typeof window !== 'undefined' && 'wakeLock' in navigator) {
        try {
          sentinel = await (navigator as any).wakeLock.request('screen');
          setWakeLockActive(true);
          sentinel.addEventListener('release', () => {
            setWakeLockActive(false);
          });
        } catch (err) {
          console.warn('Screen Wake Lock request failed:', err);
          setWakeLockActive(false);
        }
      }
    };

    requestLock();

    const handleVisibilityChange = () => {
      if (document.visibilityState === 'visible') {
        requestLock();
      }
    };

    document.addEventListener('visibilitychange', handleVisibilityChange);

    return () => {
      document.removeEventListener('visibilitychange', handleVisibilityChange);
      if (sentinel) {
        sentinel.release().catch(() => {});
      }
    };
  }, []);

  // Load shop_settings and recent transactions
  useEffect(() => {
    async function initPosData() {
      setLoadingSettings(true);
      try {
        const { data: settings } = await supabase
          .from('shop_settings')
          .select('*')
          .eq('id', 1)
          .maybeSingle();

        if (settings) {
          setShopSettings({
            id: settings.id,
            shop_name: settings.shop_name || 'ร้านค้าครอบครัว',
            promptpay_id: settings.promptpay_id || '0812345678',
            webhook_secret: settings.webhook_secret || 'shop1234',
          });
        } else {
          // Initialize row id=1 if not present
          const defaultRow = {
            id: 1,
            shop_name: 'ร้านค้าครอบครัว',
            promptpay_id: '0812345678',
            webhook_secret: 'shop1234',
          };
          await supabase.from('shop_settings').upsert([defaultRow]);
          setShopSettings(defaultRow);
        }

        const { data: txData } = await supabase
          .from('transactions')
          .select('*')
          .eq('type', 'income')
          .gte('created_at', getTodayBangkokStartIso())
          .order('created_at', { ascending: false })
          .limit(10);

        if (txData) {
          setRecentIncomes(txData as Transaction[]);
        }
      } catch (err) {
        console.error('Error loading POS settings:', err);
      } finally {
        setLoadingSettings(false);
      }
    }

    initPosData();
  }, [getTodayBangkokStartIso]);

  // Preload Thai female TTS voices & auto-unlock audio on first touch/click anywhere on screen
  useEffect(() => {
    warmUpSpeechVoices();
    if (isAudioUnlocked()) {
      setAudioUnlocked(true);
    }

    const handleFirstGesture = () => {
      if (unlockAudioPlayback()) {
        setAudioUnlocked(true);
      }
    };

    window.addEventListener('pointerdown', handleFirstGesture, { passive: true });
    window.addEventListener('touchstart', handleFirstGesture, { passive: true });
    window.addEventListener('keydown', handleFirstGesture, { passive: true });

    return () => {
      window.removeEventListener('pointerdown', handleFirstGesture);
      window.removeEventListener('touchstart', handleFirstGesture);
      window.removeEventListener('keydown', handleFirstGesture);
    };
  }, []);

  // Subscribe to Supabase Realtime INSERT on transactions table (+ fast fallback if WebSocket drops)
  useEffect(() => {
    let isSubscribed = false;
    let fallbackTimer: NodeJS.Timeout | null = null;
    const mountTimeIso = new Date().toISOString();

    const checkMissedIncomes = async () => {
      try {
        const { data } = await supabase
          .from('transactions')
          .select('*')
          .eq('type', 'income')
          .gte('created_at', mountTimeIso)
          .order('created_at', { ascending: false })
          .limit(3);

        if (data && data.length > 0) {
          const newest = data[0] as Transaction;
          setRecentIncomes((prev) => {
            const todayPrev = prev.filter((item) => isTodayBangkok(item.created_at));
            const exists = todayPrev.some((item) => item.id === newest.id);
            if (exists) return todayPrev;
            return [newest, ...todayPrev].slice(0, 10);
          });
          triggerIncomeCelebration(newest);
        } else {
          // Prune yesterday's items if clock crossed midnight
          setRecentIncomes((prev) => prev.filter((item) => isTodayBangkok(item.created_at)));
        }
      } catch {
        // Ignore transient network errors
      }
    };

    const channel = supabase
      .channel('pos-transactions-realtime')
      .on(
        'postgres_changes',
        {
          event: 'INSERT',
          schema: 'public',
          table: 'transactions',
        },
        (payload) => {
          const newTx = payload.new as Transaction;
          if (newTx && newTx.type === 'income') {
            setRecentIncomes((prev) => {
              const todayPrev = prev.filter((item) => isTodayBangkok(item.created_at));
              const exists = todayPrev.some((item) => item.id === newTx.id);
              if (exists) return todayPrev;
              return [newTx, ...todayPrev].slice(0, 10);
            });
            triggerIncomeCelebration(newTx);
          }
        }
      )
      .subscribe((status) => {
        isSubscribed = status === 'SUBSCRIBED';
        setRealtimeConnected(isSubscribed);
      });

    // Only poll every 3s while WebSocket is disconnected/reconnecting
    fallbackTimer = setInterval(() => {
      if (!isSubscribed && document.visibilityState === 'visible') {
        checkMissedIncomes();
      }
    }, 3000);

    const onResume = () => {
      if (document.visibilityState === 'visible') {
        checkMissedIncomes();
      }
    };
    document.addEventListener('visibilitychange', onResume);

    return () => {
      if (fallbackTimer) clearInterval(fallbackTimer);
      document.removeEventListener('visibilitychange', onResume);
      supabase.removeChannel(channel);
      if (alertTimeoutRef.current) {
        clearTimeout(alertTimeoutRef.current);
      }
    };
  }, [triggerIncomeCelebration, isTodayBangkok]);

  // Numpad handlers
  const handleDigitPress = (digit: string) => {
    setManualError('');
    setAmountStr((prev) => {
      if (digit === '.') {
        if (prev.includes('.')) return prev;
        return prev === '' ? '0.' : prev + '.';
      }
      if (prev.includes('.')) {
        const [, dec] = prev.split('.');
        if (dec && dec.length >= 2) return prev;
      }
      const next = prev === '0' && digit !== '.' ? digit : prev + digit;
      if (parseFloat(next) > 999999) return prev;
      return next;
    });
  };

  const handleQuickAdd = (addValue: number) => {
    setManualError('');
    setAmountStr((prev) => {
      const current = parseFloat(prev) || 0;
      const next = current + addValue;
      return next % 1 === 0 ? String(next) : next.toFixed(2);
    });
  };

  const handleBackspace = () => {
    setManualError('');
    setAmountStr((prev) => prev.slice(0, -1));
  };

  const handleClear = () => {
    setManualError('');
    setAmountStr('');
  };

  // Manual Fallback Recording (Cash or Manual Slip Sighted)
  const handleManualPayment = async (method: 'cash' | 'qr_manual') => {
    if (amountNum <= 0) {
      setManualError('กรุณากดตัวเลขระบุยอดเงินบนแป้นพิมพ์ก่อนกดยืนยันรับเงิน');
      return;
    }

    setIsSavingManual(true);
    setManualError('');

    try {
      const noteText =
        method === 'cash' ? 'รับชำระด้วยเงินสดหน้าร้าน' : 'แม่ค้ายืนยันดูสลิปโอนเงินแล้ว';

      const payload = {
        type: 'income' as const,
        payment_method: method,
        amount: amountNum,
        category: 'ขายหน้าร้าน',
        sender_or_note: noteText,
        recorded_by: 'หน้าร้าน (POS)',
      };

      const { data: inserted, error } = await supabase
        .from('transactions')
        .insert([payload])
        .select()
        .single();

      if (error) {
        setManualError(`บันทึกไม่สำเร็จ: ${error.message}`);
        return;
      }

      if (inserted) {
        const tx = inserted as Transaction;
        setRecentIncomes((prev) => {
          const todayPrev = prev.filter((item) => isTodayBangkok(item.created_at));
          if (todayPrev.some((i) => i.id === tx.id)) return todayPrev;
          return [tx, ...todayPrev].slice(0, 10);
        });
        triggerIncomeCelebration(tx);
      }

      // Send Telegram summary notification
      await notifyTelegram({
        ...payload,
        created_at: inserted?.created_at,
      });
    } catch (err: unknown) {
      setManualError(err instanceof Error ? err.message : String(err));
    } finally {
      setIsSavingManual(false);
    }
  };

  // Generate PromptPay EMVCo QR Payload (Supports Bangkok Bank EMVCo Payload & Standard IDs)
  const qrPayload = generatePosQrPayload(
    shopSettings.promptpay_id,
    isDynamicMode ? Number(amountNum) : undefined
  );

  const paymentMethodLabel = (method: string | null) => {
    switch (method) {
      case 'qr_auto':
        return 'สแกนจ่ายอัตโนมัติ';
      case 'qr_manual':
        return 'โอนเงิน (ดูสลิป)';
      case 'slip_qr':
        return 'สแกนสลิป QR';
      case 'cash':
        return 'เงินสด';
      default:
        return method || 'รับเงิน';
    }
  };

  return (
    <div className="space-y-2.5 sm:space-y-4">
      {/* FULL-SCREEN / LARGE GREEN POPUP FOR INCOMING PAYMENT */}
      {incomingAlert && (
        <div
          onClick={() => setIncomingAlert(null)}
          className="fixed inset-0 z-50 bg-emerald-600/95 backdrop-blur-md flex flex-col items-center justify-center p-6 text-white text-center cursor-pointer animate-pop-in"
        >
          <div className="w-24 h-24 rounded-full bg-white text-emerald-600 flex items-center justify-center shadow-2xl mb-5 animate-bounce">
            <CheckCircle2 className="w-16 h-16" strokeWidth={2.5} />
          </div>
          <span className="px-4 py-1.5 rounded-full bg-emerald-700/80 text-emerald-100 text-sm font-semibold mb-3">
            {paymentMethodLabel(incomingAlert.payment_method)} • {incomingAlert.timestamp}
          </span>
          <h2 className="text-3xl sm:text-4xl font-extrabold tracking-tight mb-2">
            ได้รับเงิน{' '}
            {incomingAlert.amount.toLocaleString('th-TH', {
              minimumFractionDigits: incomingAlert.amount % 1 !== 0 ? 2 : 0,
              maximumFractionDigits: 2,
            })}{' '}
            บาท สำเร็จ!
          </h2>
          {incomingAlert.sender_or_note && (
            <p className="text-emerald-100 text-sm max-w-md line-clamp-2 mt-1">
              {incomingAlert.sender_or_note}
            </p>
          )}
          <div className="mt-8 px-6 py-2.5 rounded-2xl bg-white/20 text-white text-xs font-medium">
            แตะหน้าจอเพื่อปิด หรือรอรีเซ็ตอัตโนมัติใน 5 วินาที
          </div>
        </div>
      )}

      {/* FULL-SCREEN EXPANDED QR CODE MODAL FOR CUSTOMER SCANNING */}
      {isQrExpanded && (
        <div
          onClick={() => setIsQrExpanded(false)}
          className="fixed inset-0 z-50 bg-slate-950/90 backdrop-blur-md flex flex-col items-center justify-center p-4 text-center cursor-pointer animate-fadeIn"
        >
          <div
            className="bg-white rounded-3xl p-5 sm:p-6 shadow-2xl max-w-sm w-full mx-auto flex flex-col items-center relative"
            onClick={(e) => e.stopPropagation()}
          >
            <button
              type="button"
              onClick={() => setIsQrExpanded(false)}
              className="absolute top-3 right-3 p-1.5 rounded-full bg-slate-100 hover:bg-slate-200 text-slate-600 transition"
              title="ปิดหน้าต่าง"
            >
              <X className="w-5 h-5" />
            </button>

            <div className="w-full bg-[#113566] text-white py-1.5 px-3 rounded-xl mb-3 text-center font-bold text-xs sm:text-sm">
              THAI QR PAYMENT
            </div>

            <div className="mb-3 text-center">
              <p className="text-[11px] text-slate-500 font-medium">ยอดชำระเงิน</p>
              <p className="text-2xl sm:text-3xl font-extrabold text-emerald-700">
                {isDynamicMode
                  ? `฿ ${amountNum.toLocaleString('th-TH', {
                      minimumFractionDigits: amountStr.includes('.') ? 2 : 0,
                      maximumFractionDigits: 2,
                    })}`
                  : 'ลูกค้ากรอกยอดเอง'}
              </p>
            </div>

            <div className="qr-preserve-white p-3 bg-white rounded-2xl border-2 border-slate-200 shadow-inner">
              <QRCodeSVG
                value={qrPayload}
                size={260}
                level="M"
                includeMargin={false}
                className="w-[230px] h-[230px] sm:w-[260px] sm:h-[260px]"
              />
            </div>

            <p className="mt-3 font-bold text-slate-800 text-xs sm:text-sm truncate max-w-full">
              {shopSettings.shop_name}
            </p>
            <p className="text-[10px] text-slate-500 mt-0.5 truncate max-w-full">
              {shopSettings.promptpay_id?.trim().startsWith('000201')
                ? 'QR ร้านค้า ธ.กรุงเทพ'
                : formatPromptPayDisplay(shopSettings.promptpay_id)}
            </p>

            <button
              type="button"
              onClick={() => setIsQrExpanded(false)}
              className="mt-4 w-full py-2.5 rounded-xl bg-slate-900 text-white font-bold text-xs hover:bg-slate-800 transition active:scale-95"
            >
              แตะที่ใดก็ได้เพื่อปิด
            </button>
          </div>
        </div>
      )}

      {/* ONE-TAP AUDIO UNLOCK BANNER (Disappears immediately after first tap anywhere on screen) */}
      {soundEnabled && !audioUnlocked && (
        <button
          type="button"
          onClick={() => {
            unlockAudioPlayback();
            setAudioUnlocked(true);
          }}
          className="w-full py-2 px-3 rounded-xl bg-amber-50 border border-amber-300 text-amber-800 text-xs font-bold flex items-center justify-center gap-1.5 shadow-xs active:scale-98 transition"
        >
          <Volume2 className="w-4 h-4 shrink-0" />
          <span>แตะหน้าจอ 1 ครั้งเพื่อปลดล็อกเสียงแจ้งเตือนอัตโนมัติ (กันเบราว์เซอร์ปิดเสียง)</span>
        </button>
      )}

      {/* TOP SHOP HEADER */}
      <header className="bg-white rounded-xl sm:rounded-2xl p-2 sm:p-3.5 shadow-sm border border-slate-200/80 flex items-center justify-between">
        <div className="flex items-center gap-2 sm:gap-3 min-w-0">
          <div className="w-8 h-8 sm:w-11 sm:h-11 rounded-lg sm:rounded-2xl bg-emerald-600 text-white flex items-center justify-center shadow-md shadow-emerald-600/20 shrink-0">
            <Store className="w-4 h-4 sm:w-6 sm:h-6" />
          </div>
          <div className="min-w-0">
            <div className="flex items-center gap-1.5 sm:gap-2">
              <h1 className="font-bold text-slate-900 text-xs sm:text-base truncate">
                {loadingSettings ? 'กำลังโหลด...' : shopSettings.shop_name}
              </h1>
              <span
                title={realtimeConnected ? 'เชื่อมต่อ Realtime แล้ว' : 'กำลังเชื่อมต่อ Realtime'}
                className={`inline-flex items-center gap-1 px-1.5 py-0.5 rounded-full text-[9px] sm:text-[10px] font-semibold ${
                  realtimeConnected
                    ? 'bg-emerald-50 text-emerald-700 border border-emerald-200'
                    : 'bg-amber-50 text-amber-700 border border-amber-200'
                }`}
              >
                <Wifi className="w-2.5 h-2.5 sm:w-3 sm:h-3" />
                {realtimeConnected ? 'ออนไลน์' : 'รอเชื่อมต่อ'}
              </span>
              {wakeLockActive && (
                <span
                  title="หน้าจอมือถือเปิดสว่างค้างไว้เสมอ (Wake Lock Active)"
                  className="hidden xs:inline-flex items-center gap-0.5 px-1.5 py-0.5 rounded-full text-[9px] font-semibold bg-amber-50 text-amber-700 border border-amber-200"
                >
                  <Sun className="w-2.5 h-2.5 text-amber-500" /> จอสว่าง
                </span>
              )}
            </div>
            <p className="text-[10px] sm:text-xs text-slate-500 flex items-center gap-1.5 truncate">
              <span className="truncate">
                {shopSettings.promptpay_id?.trim().startsWith('000201')
                  ? 'QR ร้านค้า ธ.กรุงเทพ'
                  : `พร้อมเพย์: ${formatPromptPayDisplay(shopSettings.promptpay_id)}`}
              </span>
            </p>
          </div>
        </div>

        <button
          type="button"
          onClick={() => {
            const next = !soundEnabled;
            setSoundEnabled(next);
            if (next) {
              speakPaymentReceived(amountNum > 0 ? amountNum : 100);
            }
          }}
          className={`px-2 py-1.5 sm:px-3 sm:py-2 rounded-lg sm:rounded-xl text-xs font-semibold flex items-center gap-1.5 transition shrink-0 ${
            soundEnabled
              ? 'bg-emerald-50 text-emerald-700 border border-emerald-200'
              : 'bg-slate-100 text-slate-500 border border-slate-200'
          }`}
          title="เปิด/ปิดเสียงพูดแจ้งเตือนเงินเข้า"
        >
          {soundEnabled ? (
            <>
              <Volume2 className="w-3.5 h-3.5 sm:w-4 sm:h-4 text-emerald-600" />
              <span className="hidden sm:inline">เสียงพูดเปิด</span>
            </>
          ) : (
            <>
              <VolumeX className="w-3.5 h-3.5 sm:w-4 sm:h-4" />
              <span className="hidden sm:inline">ปิดเสียง</span>
            </>
          )}
        </button>
      </header>

      {/* MAIN POS GRID (Mobile stacked, Tablet/Desktop side-by-side) */}
      <div className="grid grid-cols-1 md:grid-cols-12 gap-2 sm:gap-4 items-start">
        {/* LEFT COLUMN: PROMPTPAY QR CODE CARD */}
        <div className="md:col-span-5 bg-white rounded-xl sm:rounded-3xl shadow-sm border border-slate-200/80 overflow-hidden">
          {/* Thai QR Payment Banner */}
          <div className="bg-[#113566] text-white px-2.5 py-1 sm:px-4 sm:py-3 flex items-center justify-between">
            <div className="flex items-center gap-1.5 sm:block">
              <p className="text-[9px] sm:text-xs font-semibold tracking-wider uppercase text-sky-200">
                THAI QR PAYMENT
              </p>
              <h2 className="font-bold text-[11px] sm:text-sm hidden sm:block">สแกนจ่ายได้ทุกธนาคาร</h2>
            </div>
            <span
              className={`px-2 py-0.5 rounded-full text-[9px] sm:text-[11px] font-bold ${
                isDynamicMode
                  ? 'bg-amber-400 text-slate-900'
                  : 'bg-emerald-400/20 text-emerald-200 border border-emerald-400/40'
              }`}
            >
              {isDynamicMode ? 'โหมดระบุยอด' : 'โหมดพิมพ์ยอดเอง'}
            </span>
          </div>

          <div className="p-2 sm:p-5 flex flex-col items-center text-center">
            {/* Dynamic Amount Display Banner */}
            <div
              className={`w-full rounded-lg sm:rounded-2xl p-1.5 sm:p-3 mb-1.5 sm:mb-4 border transition-all ${
                isDynamicMode
                  ? 'bg-emerald-50/90 border-emerald-300'
                  : 'bg-slate-50 border-slate-200/80'
              }`}
            >
              <p className="text-[10px] sm:text-xs font-medium text-slate-500">
                {isDynamicMode ? 'ยอดชำระที่ฝังใน QR Code' : 'ลูกค้าสแกนและระบุยอดเงินเอง'}
              </p>
              <div className="flex items-baseline justify-center gap-1 mt-0.5">
                <span
                  className={`text-xl sm:text-4xl font-extrabold tracking-tight ${
                    isDynamicMode ? 'text-emerald-700' : 'text-slate-400'
                  }`}
                >
                  {isDynamicMode
                    ? amountNum.toLocaleString('th-TH', {
                        minimumFractionDigits: amountStr.includes('.') ? 2 : 0,
                        maximumFractionDigits: 2,
                      })
                    : 'ไม่ระบุยอด'}
                </span>
                {isDynamicMode && (
                  <span className="text-xs sm:text-base font-bold text-emerald-700">บาท</span>
                )}
              </div>
            </div>

            {/* QR Code Box (Clickable to Expand Fullscreen) */}
            <div
              onClick={() => setIsQrExpanded(true)}
              className="qr-preserve-white p-1.5 sm:p-4 bg-white rounded-xl sm:rounded-3xl border-2 border-slate-200 shadow-inner relative cursor-pointer group active:scale-95 transition"
              title="แตะเพื่อขยาย QR Code เต็มจอให้ลูกค้าสแกน"
            >
              <QRCodeSVG
                value={qrPayload}
                size={160}
                level="M"
                includeMargin={false}
                className="mx-auto w-[120px] h-[120px] sm:w-[190px] sm:h-[190px]"
              />
              <div className="absolute inset-x-0 bottom-1 flex justify-center opacity-80 group-hover:opacity-100 transition">
                <span className="bg-slate-900/80 text-white text-[9px] px-1.5 py-0.5 rounded-full flex items-center gap-0.5 shadow">
                  <Maximize2 className="w-2.5 h-2.5" /> แตะขยาย
                </span>
              </div>
            </div>

            <p className="mt-1 sm:mt-3 text-[11px] sm:text-xs font-semibold text-slate-700 truncate max-w-full">
              {shopSettings.shop_name} (
              {shopSettings.promptpay_id?.trim().startsWith('000201')
                ? 'QR ร้านค้า ธ.กรุงเทพ'
                : formatPromptPayDisplay(shopSettings.promptpay_id)}
              )
            </p>
            <p className="text-[9px] sm:text-[11px] text-slate-400 mt-0.5 hidden sm:block">
              {isDynamicMode
                ? 'เมื่อลูกค้าสแกน ยอดเงินจะขึ้นในแอปธนาคารอัตโนมัติ'
                : 'กดตัวเลขด้านล่างเพื่อสร้าง QR ระบุยอดเงินแบบ Real-time'}
            </p>
          </div>
        </div>

        {/* RIGHT COLUMN: NUMPAD + MANUAL FALLBACK + SLIP SCANNER */}
        <div className="md:col-span-7 bg-white rounded-xl sm:rounded-3xl p-2.5 sm:p-5 shadow-sm border border-slate-200/80 space-y-1.5 sm:space-y-3">
          {/* Active Input Display & Clear Button */}
          <div className="flex items-center justify-between bg-slate-900 text-white rounded-xl sm:rounded-2xl px-3 py-1.5 sm:py-3">
            <div className="min-w-0">
              <span className="text-[9px] sm:text-[11px] text-slate-400 block leading-tight">
                จำนวนเงินที่ต้องการเรียกเก็บ (บาท)
              </span>
              <div className="text-lg sm:text-3xl font-extrabold tracking-tight text-emerald-400 truncate">
                {amountStr ? `฿ ${amountStr}` : '฿ 0.00 (Static QR)'}
              </div>
            </div>
            {amountStr && (
              <button
                type="button"
                onClick={handleClear}
                className="px-2 py-1 sm:px-3.5 sm:py-2 rounded-lg sm:rounded-xl bg-rose-500/20 hover:bg-rose-500/30 text-rose-300 border border-rose-500/30 text-[11px] sm:text-xs font-bold flex items-center gap-1 active:scale-95 transition shrink-0"
              >
                <RotateCcw className="w-3 h-3 sm:w-3.5 sm:h-3.5" />
                ล้างค่า
              </button>
            )}
          </div>

          {/* Quick Add Chips */}
          <div className="grid grid-cols-4 gap-1 sm:gap-2">
            {[20, 50, 100, 500].map((val) => (
              <button
                key={val}
                type="button"
                onClick={() => handleQuickAdd(val)}
                className="py-1 sm:py-2 rounded-lg sm:rounded-xl bg-emerald-50 hover:bg-emerald-100 text-emerald-700 border border-emerald-200 font-bold text-[11px] sm:text-xs active:scale-95 transition"
              >
                +{val} ฿
              </button>
            ))}
          </div>

          {/* Touch-Friendly Numpad (Rows 1-3: 1 to 9, Row 4: C, 0, ., ⌫) */}
          <div className="space-y-1 sm:space-y-2">
            <div className="grid grid-cols-3 gap-1 sm:gap-2.5">
              {['1', '2', '3', '4', '5', '6', '7', '8', '9'].map((digit) => (
                <button
                  key={digit}
                  type="button"
                  onClick={() => handleDigitPress(digit)}
                  className="h-9 sm:h-14 rounded-lg sm:rounded-2xl bg-slate-100 hover:bg-slate-200/80 active:bg-slate-300 text-slate-900 font-bold text-lg sm:text-2xl shadow-sm active:scale-95 transition"
                >
                  {digit}
                </button>
              ))}
            </div>

            <div className="grid grid-cols-4 gap-1 sm:gap-2.5">
              <button
                type="button"
                onClick={handleClear}
                className="h-9 sm:h-14 rounded-lg sm:rounded-2xl bg-rose-50 hover:bg-rose-100 active:bg-rose-200 text-rose-700 border border-rose-200 font-extrabold text-base sm:text-xl active:scale-95 transition"
                title="ล้างค่าเป็น 0"
              >
                C
              </button>
              <button
                type="button"
                onClick={() => handleDigitPress('0')}
                className="h-9 sm:h-14 rounded-lg sm:rounded-2xl bg-slate-100 hover:bg-slate-200/80 text-slate-900 font-bold text-lg sm:text-2xl active:scale-95 transition"
              >
                0
              </button>
              <button
                type="button"
                onClick={() => handleDigitPress('.')}
                className="h-9 sm:h-14 rounded-lg sm:rounded-2xl bg-slate-100 hover:bg-slate-200/80 text-slate-900 font-bold text-lg sm:text-2xl active:scale-95 transition"
              >
                .
              </button>
              <button
                type="button"
                onClick={handleBackspace}
                className="h-9 sm:h-14 rounded-lg sm:rounded-2xl bg-amber-50 hover:bg-amber-100 text-amber-800 border border-amber-200 font-bold flex items-center justify-center active:scale-95 transition"
                title="ลบตัวเลขย้อนหลัง"
              >
                <Delete className="w-4 h-4 sm:w-6 sm:h-6" />
              </button>
            </div>
          </div>

          {manualError && (
            <div className="bg-rose-50 border border-rose-200 text-rose-700 px-2.5 py-1.5 rounded-lg text-xs font-medium">
              {manualError}
            </div>
          )}

          {/* MANUAL FALLBACK & SLIP QR VERIFICATION BUTTONS */}
          <div className="pt-0.5 space-y-1 sm:space-y-2">
            <div className="grid grid-cols-2 gap-1.5 sm:gap-2.5">
              <button
                type="button"
                disabled={isSavingManual}
                onClick={() => handleManualPayment('cash')}
                className="py-2 sm:py-3.5 px-2 sm:px-4 rounded-xl sm:rounded-2xl bg-amber-500 hover:bg-amber-600 disabled:opacity-50 text-white font-bold text-xs sm:text-sm flex items-center justify-center gap-1.5 shadow-sm active:scale-95 transition"
              >
                <Banknote className="w-3.5 h-3.5 sm:w-5 sm:h-5 shrink-0" />
                <span className="truncate">รับเงินสด {amountNum > 0 ? `(${amountNum.toLocaleString()}฿)` : ''}</span>
              </button>

              <button
                type="button"
                disabled={isSavingManual}
                onClick={() => handleManualPayment('qr_manual')}
                className="py-2 sm:py-3.5 px-2 sm:px-4 rounded-xl sm:rounded-2xl bg-emerald-600 hover:bg-emerald-700 disabled:opacity-50 text-white font-bold text-xs sm:text-sm flex items-center justify-center gap-1.5 shadow-sm active:scale-95 transition"
              >
                <CheckCircle2 className="w-3.5 h-3.5 sm:w-5 sm:h-5 shrink-0" />
                <span className="truncate">ยืนยันรับเงินโอน</span>
              </button>
            </div>

            <button
              type="button"
              onClick={() => setScannerOpen(true)}
              className="w-full py-2 sm:py-3 px-3 sm:px-4 rounded-xl sm:rounded-2xl bg-indigo-600 hover:bg-indigo-700 text-white font-bold text-xs sm:text-sm flex items-center justify-center gap-1.5 shadow-sm active:scale-95 transition"
            >
              <ScanLine className="w-3.5 h-3.5 sm:w-5 sm:h-5 shrink-0" />
              <span>สแกน Mini QR บนสลิป (เช็กสลิปซ้ำ)</span>
            </button>
          </div>
        </div>
      </div>

      {/* RECENT INCOME FEED (TODAY ONLY) */}
      <section className="bg-white rounded-2xl p-4 shadow-sm border border-slate-200/80">
        <div className="flex items-center justify-between mb-3">
          <div className="flex items-center gap-2">
            <Clock className="w-4 h-4 text-emerald-600" />
            <h3 className="font-bold text-sm text-slate-800">
              รายการเงินเข้าวันนี้ (
              {new Date().toLocaleDateString('th-TH', {
                timeZone: 'Asia/Bangkok',
                day: 'numeric',
                month: 'short',
              })}
              )
            </h3>
          </div>
          <Link
            href="/dashboard"
            className="text-xs font-semibold text-emerald-600 hover:text-emerald-700 inline-flex items-center gap-0.5"
          >
            ดูสรุปทั้งหมด <ArrowUpRight className="w-3.5 h-3.5" />
          </Link>
        </div>

        {recentIncomes.length === 0 ? (
          <p className="text-xs text-slate-400 py-4 text-center">
            ยังไม่มีรายการเงินเข้าวันนี้ เมื่อมีเงินเข้าจะแสดงที่นี่ทันทีแบบ Real-time
          </p>
        ) : (
          <div className="divide-y divide-slate-100">
            {recentIncomes.map((tx) => (
              <div key={tx.id} className="py-2.5 flex items-center justify-between gap-2">
                <div className="min-w-0">
                  <div className="flex items-center gap-2">
                    <span className="inline-block w-2 h-2 rounded-full bg-emerald-500" />
                    <span className="font-semibold text-xs text-slate-800">
                      {paymentMethodLabel(tx.payment_method)}
                    </span>
                    <span className="text-[11px] text-slate-400">
                      {new Date(tx.created_at).toLocaleTimeString('th-TH', {
                        hour: '2-digit',
                        minute: '2-digit',
                      })}{' '}
                      น.
                    </span>
                  </div>
                  {tx.sender_or_note && (
                    <p className="text-[11px] text-slate-500 truncate pl-4">{tx.sender_or_note}</p>
                  )}
                </div>
                <span className="font-bold text-sm text-emerald-600 shrink-0">
                  +{Number(tx.amount).toLocaleString('th-TH', { minimumFractionDigits: 2 })} ฿
                </span>
              </div>
            ))}
          </div>
        )}
      </section>

      {/* SLIP QR SCANNER MODAL */}
      <SlipQrScannerModal
        isOpen={scannerOpen}
        onClose={() => setScannerOpen(false)}
        defaultAmount={amountNum}
        onVerifiedSuccess={(tx) => {
          setRecentIncomes((prev) => {
            if (prev.some((i) => i.id === tx.id)) return prev;
            return [tx, ...prev].slice(0, 5);
          });
          triggerIncomeCelebration(tx);
        }}
      />
    </div>
  );
}
