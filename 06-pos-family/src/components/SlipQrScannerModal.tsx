'use client';

import React, { useEffect, useRef, useState } from 'react';
import { Html5Qrcode } from 'html5-qrcode';
import {
  Camera,
  X,
  AlertTriangle,
  CheckCircle2,
  Loader2,
  QrCode,
  Sparkles,
} from 'lucide-react';
import { supabase, Transaction } from '@/lib/supabase';
import { notifyTelegram } from '@/lib/telegram';

interface SlipQrScannerModalProps {
  isOpen: boolean;
  onClose: () => void;
  defaultAmount: number;
  onVerifiedSuccess: (tx: Transaction) => void;
}

/**
 * Extract transaction reference ID from Thai Bank Slip Mini QR string
 */
export function extractRefIdFromSlipQr(rawQr: string): string {
  const trimmed = rawQr.trim();
  // Try extracting BOT Mini QR Tag 00 -> Subtag 02 (Transaction Ref ID)
  // Format typically starts with 0046000600000101030040220<20-char-ref>...
  const botMatch = trimmed.match(/0103\d{3}02(\d{2})([A-Za-z0-9]+)/);
  if (botMatch) {
    const len = parseInt(botMatch[1], 10);
    if (!isNaN(len) && len > 5 && botMatch[2].length >= len) {
      return botMatch[2].substring(0, len);
    }
  }

  // Fallback: extract alphanumeric sequence >= 10 chars or use full trimmed payload
  const alphaNum = trimmed.replace(/[^A-Za-z0-9_-]/g, '');
  return alphaNum.slice(0, 64) || trimmed;
}

export default function SlipQrScannerModal({
  isOpen,
  onClose,
  defaultAmount,
  onVerifiedSuccess,
}: SlipQrScannerModalProps) {
  const [amountInput, setAmountInput] = useState<string>(
    defaultAmount > 0 ? String(defaultAmount) : ''
  );
  const [scannedRaw, setScannedRaw] = useState<string>('');
  const [extractedRefId, setExtractedRefId] = useState<string>('');
  const [cameraError, setCameraError] = useState<string>('');
  const [isScanning, setIsScanning] = useState<boolean>(false);
  const [isChecking, setIsChecking] = useState<boolean>(false);
  const [duplicateAlert, setDuplicateAlert] = useState<Transaction | null>(null);
  const [statusError, setStatusError] = useState<string>('');

  const scannerRef = useRef<Html5Qrcode | null>(null);
  const readerElementId = 'slip-qr-reader-container';

  useEffect(() => {
    if (isOpen) {
      setAmountInput(defaultAmount > 0 ? String(defaultAmount) : '');
      setScannedRaw('');
      setExtractedRefId('');
      setDuplicateAlert(null);
      setStatusError('');
      setCameraError('');
      startCamera();
    } else {
      stopCamera();
    }

    return () => {
      stopCamera();
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [isOpen, defaultAmount]);

  const startCamera = async () => {
    try {
      setCameraError('');
      setIsScanning(true);

      // Delay slightly to ensure DOM container exists
      await new Promise((r) => setTimeout(r, 150));
      const el = document.getElementById(readerElementId);
      if (!el) return;

      if (scannerRef.current) {
        await stopCamera();
      }

      const html5QrCode = new Html5Qrcode(readerElementId);
      scannerRef.current = html5QrCode;

      await html5QrCode.start(
        { facingMode: 'environment' },
        {
          fps: 10,
          qrbox: { width: 230, height: 230 },
        },
        (decodedText) => {
          handleQrDetected(decodedText);
        },
        () => {
          // Ignore frame scan errors
        }
      );
    } catch (err: unknown) {
      setIsScanning(false);
      const msg = err instanceof Error ? err.message : String(err);
      setCameraError(
        `ไม่สามารถเปิดกล้องหลังได้ (${msg}) สามารถอัปโหลดรูปสลิป หรือวางรหัส QR ด้านล่างแทนได้`
      );
    }
  };

  const stopCamera = async () => {
    if (scannerRef.current) {
      try {
        if (scannerRef.current.isScanning) {
          await scannerRef.current.stop();
        }
        scannerRef.current.clear();
      } catch {
        // Ignore stop errors
      }
      scannerRef.current = null;
    }
    setIsScanning(false);
  };

  const handleQrDetected = async (rawText: string) => {
    await stopCamera();
    const refId = extractRefIdFromSlipQr(rawText);
    setScannedRaw(rawText);
    setExtractedRefId(refId);
    await checkDuplicateOnly(refId);
  };

  const checkDuplicateOnly = async (refId: string) => {
    if (!refId) return;
    setIsChecking(true);
    setDuplicateAlert(null);
    setStatusError('');

    try {
      const { data, error } = await supabase
        .from('transactions')
        .select('*')
        .eq('ref_id', refId)
        .maybeSingle();

      if (error) {
        setStatusError(error.message);
      } else if (data) {
        setDuplicateAlert(data as Transaction);
      }
    } catch (err: unknown) {
      setStatusError(err instanceof Error ? err.message : String(err));
    } finally {
      setIsChecking(false);
    }
  };

  const handleConfirmRecordSlip = async () => {
    const finalAmount = parseFloat(amountInput);
    if (isNaN(finalAmount) || finalAmount <= 0) {
      setStatusError('กรุณาระบุจำนวนเงินบนสลิปให้ถูกต้อง (มากกว่า 0 บาท)');
      return;
    }

    if (!extractedRefId) {
      setStatusError('กรุณาสแกน QR บนสลิป หรือระบุรหัสอ้างอิง (Ref ID)');
      return;
    }

    setIsChecking(true);
    setStatusError('');

    try {
      // Check duplicate again before insert
      const { data: existing } = await supabase
        .from('transactions')
        .select('*')
        .eq('ref_id', extractedRefId)
        .maybeSingle();

      if (existing) {
        setDuplicateAlert(existing as Transaction);
        setIsChecking(false);
        return;
      }

      const payload = {
        type: 'income' as const,
        payment_method: 'slip_qr' as const,
        amount: finalAmount,
        category: 'ขายหน้าร้าน',
        sender_or_note: `ตรวจสลิป QR (Ref: ${extractedRefId.slice(0, 18)})`,
        ref_id: extractedRefId,
        raw_notification: scannedRaw || extractedRefId,
        recorded_by: 'หน้าร้าน (สแกนสลิป)',
      };

      const { data: inserted, error } = await supabase
        .from('transactions')
        .insert([payload])
        .select()
        .single();

      if (error) {
        if (error.code === '23505') {
          setStatusError('สลิปนี้ถูกบันทึกไปแล้ว! (รหัสอ้างอิงซ้ำในระบบ)');
        } else {
          setStatusError(`บันทึกไม่สำเร็จ: ${error.message}`);
        }
        setIsChecking(false);
        return;
      }

      // Notify Telegram
      await notifyTelegram({
        ...payload,
        created_at: inserted?.created_at,
      });

      onVerifiedSuccess(inserted as Transaction);
      onClose();
    } catch (err: unknown) {
      setStatusError(err instanceof Error ? err.message : String(err));
    } finally {
      setIsChecking(false);
    }
  };

  const handleSimulateSampleSlip = () => {
    const randomRef = `20261104KBANK${Math.floor(100000 + Math.random() * 900000)}`;
    const mockPayload = `0046000600000101030040220${randomRef}5102TH9104ABCD`;
    handleQrDetected(mockPayload);
    if (!amountInput || parseFloat(amountInput) <= 0) {
      setAmountInput('150');
    }
  };

  if (!isOpen) return null;

  return (
    <div className="fixed inset-0 z-50 bg-slate-900/75 backdrop-blur-sm flex items-center justify-center p-3 overflow-y-auto">
      <div className="bg-white w-full max-w-md rounded-3xl shadow-2xl overflow-hidden border border-slate-100 animate-pop-in my-auto">
        {/* Header */}
        <div className="bg-indigo-600 text-white px-5 py-4 flex items-center justify-between">
          <div className="flex items-center gap-2.5">
            <QrCode className="w-6 h-6" />
            <div>
              <h3 className="font-bold text-base leading-tight">
                สแกน Mini QR ตรวจสลิปธนาคาร
              </h3>
              <p className="text-xs text-indigo-100">
                ป้องกันสลิปปลอม / สลิปซ้ำด้วยรหัสอ้างอิง (ref_id)
              </p>
            </div>
          </div>
          <button
            onClick={onClose}
            className="p-1.5 rounded-full bg-indigo-500/50 hover:bg-indigo-500 text-white transition"
          >
            <X className="w-5 h-5" />
          </button>
        </div>

        <div className="p-5 space-y-4 max-h-[82vh] overflow-y-auto">
          {/* Camera Container */}
          {!extractedRefId && (
            <div className="space-y-2">
              <div
                id={readerElementId}
                className="w-full min-h-[250px] bg-slate-900 rounded-2xl overflow-hidden flex items-center justify-center text-slate-400 text-xs"
              />
              {cameraError && (
                <div className="bg-amber-50 border border-amber-200 text-amber-800 rounded-xl p-3 text-xs">
                  {cameraError}
                </div>
              )}
              <div className="flex gap-2">
                <button
                  type="button"
                  onClick={handleSimulateSampleSlip}
                  className="w-full py-2.5 px-3 rounded-xl bg-indigo-50 hover:bg-indigo-100 text-indigo-700 font-medium text-xs flex items-center justify-center gap-1.5 transition"
                >
                  <Sparkles className="w-4 h-4" />
                  จำลองสแกนสลิปตัวอย่าง (สำหรับทดสอบ)
                </button>
              </div>
            </div>
          )}

          {/* Manual or Extracted Ref ID */}
          <div className="space-y-1.5">
            <label className="block text-xs font-semibold text-slate-600">
              รหัสอ้างอิงสลิป (Ref ID ที่สกัดได้จาก QR)
            </label>
            <div className="flex gap-2">
              <input
                type="text"
                value={extractedRefId}
                onChange={(e) => {
                  setExtractedRefId(e.target.value);
                  setDuplicateAlert(null);
                }}
                placeholder="สแกนจากกล้อง หรือวางรหัส Ref ID..."
                className="flex-1 px-3.5 py-2.5 rounded-xl border border-slate-300 text-sm font-mono focus:outline-none focus:ring-2 focus:ring-indigo-500"
              />
              {extractedRefId && (
                <button
                  type="button"
                  onClick={() => {
                    setExtractedRefId('');
                    setScannedRaw('');
                    setDuplicateAlert(null);
                    startCamera();
                  }}
                  className="px-3 py-2 rounded-xl bg-slate-100 hover:bg-slate-200 text-slate-700 text-xs font-medium flex items-center gap-1"
                >
                  <Camera className="w-4 h-4" />
                  สแกนใหม่
                </button>
              )}
            </div>
          </div>

          {/* Duplicate Check Result */}
          {duplicateAlert ? (
            <div className="bg-rose-50 border-2 border-rose-500 rounded-2xl p-4 text-rose-900 space-y-1.5">
              <div className="flex items-center gap-2 text-rose-600 font-bold text-base">
                <AlertTriangle className="w-6 h-6 shrink-0" />
                <span>⚠️ พบสลิปซ้ำในระบบ! ห้ามรับสินค้า</span>
              </div>
              <p className="text-xs text-rose-700">
                รหัสอ้างอิง <span className="font-mono font-bold">{duplicateAlert.ref_id}</span>{' '}
                เคยถูกบันทึกไปแล้วเมื่อ{' '}
                {new Date(duplicateAlert.created_at).toLocaleString('th-TH')} ยอดเงิน{' '}
                <strong>{Number(duplicateAlert.amount).toLocaleString('th-TH')} บาท</strong>
              </p>
            </div>
          ) : (
            extractedRefId &&
            !isChecking && (
              <div className="bg-emerald-50 border border-emerald-300 rounded-2xl p-3.5 flex items-center gap-2.5 text-emerald-800 text-xs font-medium">
                <CheckCircle2 className="w-5 h-5 text-emerald-600 shrink-0" />
                <span>
                  ไม่พบประวัติสลิปซ้ำในระบบ รหัสอ้างอิงนี้สามารถใช้บันทึกรับเงินได้
                </span>
              </div>
            )
          )}

          {/* Amount Input */}
          <div className="space-y-1.5">
            <label className="block text-xs font-semibold text-slate-600">
              จำนวนเงินที่ระบุบนสลิป (บาท)
            </label>
            <input
              type="number"
              inputMode="decimal"
              step="0.01"
              value={amountInput}
              onChange={(e) => setAmountInput(e.target.value)}
              placeholder="เช่น 150.00"
              className="w-full px-4 py-3 rounded-xl border border-slate-300 text-xl font-bold text-slate-900 focus:outline-none focus:ring-2 focus:ring-indigo-500"
            />
          </div>

          {statusError && (
            <div className="bg-rose-50 border border-rose-200 text-rose-700 px-3.5 py-2.5 rounded-xl text-xs font-medium">
              {statusError}
            </div>
          )}

          {/* Action Buttons */}
          <div className="grid grid-cols-2 gap-2.5 pt-2">
            <button
              type="button"
              onClick={onClose}
              className="py-3 rounded-xl border border-slate-300 text-slate-700 font-semibold text-sm hover:bg-slate-100 transition"
            >
              ยกเลิก
            </button>
            <button
              type="button"
              disabled={isChecking || !!duplicateAlert || !extractedRefId}
              onClick={handleConfirmRecordSlip}
              className="py-3 rounded-xl bg-emerald-600 hover:bg-emerald-700 disabled:bg-slate-300 text-white font-bold text-sm flex items-center justify-center gap-2 shadow-lg shadow-emerald-600/20 transition"
            >
              {isChecking ? (
                <>
                  <Loader2 className="w-4 h-4 animate-spin" />
                  กำลังบันทึก...
                </>
              ) : (
                <>
                  <CheckCircle2 className="w-4 h-4" />
                  ยืนยันบันทึกสลิป
                </>
              )}
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
