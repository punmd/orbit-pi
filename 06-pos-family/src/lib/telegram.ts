import { supabase, Transaction } from './supabase';

const PAYMENT_METHOD_LABELS: Record<string, string> = {
  qr_auto: 'สแกนจ่ายอัตโนมัติ',
  qr_manual: 'เงินโอน (ดูสลิปแล้ว)',
  slip_qr: 'สแกนสลิป QR ยืนยันแล้ว',
  cash: 'เงินสด',
};

function formatCurrency(num: number, decimals = 2): string {
  return num.toLocaleString('th-TH', {
    minimumFractionDigits: decimals,
    maximumFractionDigits: decimals,
  });
}

function formatShortCurrency(num: number): string {
  const hasFraction = Math.abs(num % 1) > 0.001;
  return num.toLocaleString('th-TH', {
    minimumFractionDigits: hasFraction ? 2 : 0,
    maximumFractionDigits: 2,
  });
}

export async function getTodaySummary() {
  // Get start and end of today in Bangkok time (UTC+7)
  const now = new Date();
  const bangkokNow = new Date(now.toLocaleString('en-US', { timeZone: 'Asia/Bangkok' }));
  const startOfDay = new Date(bangkokNow);
  startOfDay.setHours(0, 0, 0, 0);
  // Convert back to UTC offset difference
  const offsetDiff = now.getTime() - bangkokNow.getTime();
  const startUtcIso = new Date(startOfDay.getTime() + offsetDiff).toISOString();

  const { data, error } = await supabase
    .from('transactions')
    .select('type, amount')
    .gte('created_at', startUtcIso);

  if (error || !data) {
    return { totalIncome: 0, totalExpense: 0, netBalance: 0 };
  }

  let totalIncome = 0;
  let totalExpense = 0;

  for (const row of data) {
    const amt = Number(row.amount) || 0;
    if (row.type === 'income') {
      totalIncome += amt;
    } else if (row.type === 'expense') {
      totalExpense += amt;
    }
  }

  return {
    totalIncome,
    totalExpense,
    netBalance: totalIncome - totalExpense,
  };
}

export async function sendTelegramNotificationServer(
  tx: Partial<Transaction> & { type: 'income' | 'expense'; amount: number }
): Promise<{ ok: boolean; error?: string }> {
  const botToken = process.env.TELEGRAM_BOT_TOKEN;
  const chatId = process.env.TELEGRAM_CHAT_ID;

  if (!botToken || !chatId) {
    return { ok: false, error: 'Missing TELEGRAM_BOT_TOKEN or TELEGRAM_CHAT_ID' };
  }

  try {
    const summary = await getTodaySummary();
    const createdDate = tx.created_at ? new Date(tx.created_at) : new Date();
    const timeStr = createdDate.toLocaleTimeString('th-TH', {
      timeZone: 'Asia/Bangkok',
      hour: '2-digit',
      minute: '2-digit',
      hour12: false,
    });

    const isIncome = tx.type === 'income';
    const methodLabel = tx.payment_method
      ? PAYMENT_METHOD_LABELS[tx.payment_method] || tx.payment_method
      : '';
    const detailLabel =
      tx.category && tx.category !== 'ขายหน้าร้าน'
        ? tx.category
        : methodLabel || tx.category || 'รายการทั่วไป';

    const headerLine = isIncome
      ? `🟢 เงินเข้า +${formatCurrency(Number(tx.amount))} บาท (${detailLabel})`
      : `🔴 รายจ่าย -${formatCurrency(Number(tx.amount))} บาท (${tx.category || 'ไม่ระบุหมวดหมู่'})`;

    const extraLines: string[] = [];
    if (tx.sender_or_note) {
      extraLines.push(`📝 หมายเหตุ: ${tx.sender_or_note}`);
    }
    if (tx.recorded_by) {
      extraLines.push(`👤 ผู้บันทึก: ${tx.recorded_by}`);
    }

    const messageLines = [
      headerLine,
      ...extraLines,
      `🕒 เวลา: ${timeStr} น.`,
      `📊 สรุปวันนี้: รับ ${formatShortCurrency(summary.totalIncome)} บ. | จ่าย ${formatShortCurrency(summary.totalExpense)} บ. | คงเหลือ ${formatShortCurrency(summary.netBalance)} บ.`,
    ];

    const text = messageLines.join('\n');

    const response = await fetch(`https://api.telegram.org/bot${botToken}/sendMessage`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        chat_id: chatId,
        text,
      }),
    });

    const resData = await response.json();
    if (!response.ok || !resData.ok) {
      console.error('Telegram API error:', resData);
      return { ok: false, error: resData.description || 'Failed to send Telegram message' };
    }

    return { ok: true };
  } catch (err: unknown) {
    const message = err instanceof Error ? err.message : String(err);
    console.error('sendTelegramNotificationServer error:', message);
    return { ok: false, error: message };
  }
}

export interface DailyClosingStats {
  totalIncome: number;
  qrIncome: number;
  cashIncome: number;
  totalExpense: number;
  netProfit: number;
  billCount: number;
  dateStr?: string;
  shopName?: string;
}

export async function sendDailySummaryTelegramServer(
  stats: DailyClosingStats
): Promise<{ ok: boolean; error?: string }> {
  const botToken = process.env.TELEGRAM_BOT_TOKEN;
  const chatId = process.env.TELEGRAM_CHAT_ID;

  if (!botToken || !chatId) {
    return { ok: false, error: 'Missing TELEGRAM_BOT_TOKEN or TELEGRAM_CHAT_ID' };
  }

  try {
    const now = new Date();
    const timeStr = now.toLocaleTimeString('th-TH', {
      timeZone: 'Asia/Bangkok',
      hour: '2-digit',
      minute: '2-digit',
      hour12: false,
    });
    const dateFormatted = now.toLocaleDateString('th-TH', {
      timeZone: 'Asia/Bangkok',
      year: 'numeric',
      month: 'long',
      day: 'numeric',
    });

    const shop = stats.shopName || 'ร้านค้าครอบครัวมีเดช';

    const messageLines = [
      `🏪 สรุปยอดขายปิดร้านประจำวัน (${shop})`,
      `📅 วันที่: ${dateFormatted} (เวลา ${timeStr} น.)`,
      `━━━━━━━━━━━━━━━━━━━━━`,
      `💰 ยอดขายรวมวันนี้: +${formatCurrency(stats.totalIncome)} บาท`,
      `   📱 สแกน QR: ${formatCurrency(stats.qrIncome)} บาท`,
      `   💵 เงินสด: ${formatCurrency(stats.cashIncome)} บาท`,
      `🧾 จำนวนบิลทั้งหมด: ${stats.billCount} บิล`,
      `📉 รายจ่ายรวมวันนี้: -${formatCurrency(stats.totalExpense)} บาท`,
      `━━━━━━━━━━━━━━━━━━━━━`,
      `🟢 กำไรสุทธิวันนี้: ${stats.netProfit >= 0 ? '+' : ''}${formatCurrency(stats.netProfit)} บาท`,
      `━━━━━━━━━━━━━━━━━━━━━`,
      `✨ ปิดยอดประจำวันสำเร็จ ขอบคุณสำหรับการทำงานวันนี้ครับ! 🙏`,
    ];

    const text = messageLines.join('\n');

    const response = await fetch(`https://api.telegram.org/bot${botToken}/sendMessage`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        chat_id: chatId,
        text,
      }),
    });

    const resData = await response.json();
    if (!response.ok || !resData.ok) {
      console.error('Telegram API error:', resData);
      return { ok: false, error: resData.description || 'Failed to send Telegram message' };
    }

    return { ok: true };
  } catch (err: unknown) {
    const message = err instanceof Error ? err.message : String(err);
    console.error('sendDailySummaryTelegramServer error:', message);
    return { ok: false, error: message };
  }
}

/**
 * Universal helper that can be called from either client components or server routes
 */
export async function notifyTelegram(
  tx: Partial<Transaction> & { type: 'income' | 'expense'; amount: number }
): Promise<{ ok: boolean; error?: string }> {
  if (typeof window === 'undefined') {
    return sendTelegramNotificationServer(tx);
  }

  try {
    const res = await fetch('/api/notify-telegram', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(tx),
    });
    return await res.json();
  } catch (err: unknown) {
    const message = err instanceof Error ? err.message : String(err);
    return { ok: false, error: message };
  }
}
