import { after, NextRequest, NextResponse } from 'next/server';
import { supabase } from '@/lib/supabase';
import { sendTelegramNotificationServer } from '@/lib/telegram';

const BANK_PACKAGE_NAMES: Record<string, string> = {
  'com.bangkokbank.mcpro': 'Bangkok Bank Merchant Pro (ธนาคารกรุงเทพ)',
  'com.bangkokbank.merchantpro': 'Bangkok Bank Merchant Pro (ธนาคารกรุงเทพ)',
  'com.bangkokbank.mobilebanking': 'Bangkok Bank (ธนาคารกรุงเทพ)',
  'com.bbl.mobilebanking': 'Bangkok Bank (ธนาคารกรุงเทพ)',
  'com.kasikorn.retail.mbanking.wap': 'K PLUS (กสิกรไทย)',
  'com.scb.phone': 'SCB EASY (ไทยพาณิชย์)',
  'ktbcs.netbank': 'Krungthai NEXT (กรุงไทย)',
  'com.krungsri.kma': 'KMA (กรุงศรี)',
  'com.ttbbank.ttb.touch': 'ttb touch (ทีทีบี)',
  'com.gsb.mymo': 'MyMo (ออมสิน)',
  'com.linebk.app': 'LINE BK',
};

/**
 * Intelligent parser for Thai & English Bank Notifications
 * Detects whether the transaction is INCOMING (Income) or OUTGOING (Expense),
 * and extracts the exact numeric amount.
 */
function parseBankNotification(combinedText: string): {
  type: 'income' | 'expense' | null;
  amount: number | null;
} {
  const rawText = (combinedText || '').trim();
  if (!rawText) return { type: null, amount: null };

  // Strip phone numbers (e.g. +66 2645 5555, Call Center 1333) so "+66" is never mistaken for "+amount" or income
  const text = rawText
    .replace(/if\s+you\s+did\s+not\s+make[\s\S]*/i, '')
    .replace(/\+\d{1,3}[\s-]?\d[\d\s-]{6,}/g, '')
    .replace(/(?:call\s*center|โทร|ติดต่อ)\s*[\d\s+-]+/gi, '')
    .trim();

  // 1. Detect Intent: Incoming vs Outgoing
  const isIncoming =
    /(?:เงินเข้า|รับเงิน|รับโอน|รับชำระ|ได้รับชำระ|โอนเข้า|เงินฝาก|credit|deposit|received|payment\s*received|transfer\s*in|(?:^|\s)\+(?=\s*(?:THB|฿)?\s*[0-9]))/i.test(
      text
    );
  const isOutgoing =
    /(?:เงินออก|ถอนเงิน|โอนออก|โอนไป|โอนเงิน|ชำระเงิน|จ่ายเงิน|หักบัญชี|จ่ายบิล|debit|withdraw|payment|paid|transfer\s*out|a\s+transaction\s+of\s+.*?\s+was\s+made|(?:^|\s)-(?=\s*(?:THB|฿)?\s*[0-9]))/i.test(
      text
    );

  let type: 'income' | 'expense' | null = null;
  if (isIncoming && !isOutgoing) {
    type = 'income';
  } else if (isOutgoing && !isIncoming) {
    type = 'expense';
  } else if (isIncoming && isOutgoing) {
    // Conflict resolution: e.g. "รับเงินโอน" contains "โอน" and "ได้รับชำระเงิน" contains "ชำระเงิน"
    if (/(?:รับเงินโอน|เงินโอนเข้า|รับโอนเงิน|มีเงินโอนเข้า|เงินเข้า|รับชำระ|ได้รับชำระ|ได้รับเงิน|payment\s*received)/i.test(text)) {
      type = 'income';
    } else {
      type = 'expense';
    }
  }

  // 2. Extract numeric amount (prioritize explicit currency markers like 5.00฿, ฿5.00, 5.00 บาท, THB 5.00)
  const patterns = [
    /(?:THB|฿)\s*([0-9]{1,3}(?:,[0-9]{3})+|[0-9]+)(?:\.([0-9]{1,2}))?/i,
    /([0-9]{1,3}(?:,[0-9]{3})*(?:\.[0-9]{1,2})?)\s*(?:บาท|บ\.|THB|฿)/i,
    /(?:รายการเงินเข้า|เงินเข้า|รับเงิน|โอนเข้า|โอนเงิน|เงินออก|ถอนเงิน|ชำระเงิน|ยอดเงิน|จำนวนเงิน|transaction\s+of|credit|debit|payment|\+|\-)\s*:?\s*(?:THB|฿)?\s*([0-9]{1,3}(?:,[0-9]{3})+|[0-9]+)(?:\.([0-9]{1,2}))?\s*(?:บาท|บ\.|THB|฿)?/i,
    /([0-9]{1,3}(?:,[0-9]{3})*\.[0-9]{2})/,
  ];

  let amount: number | null = null;
  for (const regex of patterns) {
    const match = text.match(regex);
    if (match) {
      const fullNumStr =
        match[2] !== undefined
          ? `${match[1].replace(/,/g, '')}.${match[2]}`
          : match[1].replace(/,/g, '');
      const parsed = parseFloat(fullNumStr);
      if (!isNaN(parsed) && parsed > 0) {
        amount = parsed;
        break;
      }
    }
  }

  return { type, amount };
}

export async function POST(req: NextRequest) {
  try {
    const body = await req.json();
    const { secret, title = '', text = '', package: pkg = '' } = body || {};

    const envSecret = process.env.WEBHOOK_SECRET || 'shop1234';

    // Fast-path secret check (avoids an extra Supabase round-trip on every webhook)
    let authorized = Boolean(secret && secret === envSecret);
    if (!authorized && secret) {
      const { data: settingsData } = await supabase
        .from('shop_settings')
        .select('webhook_secret')
        .eq('id', 1)
        .maybeSingle();

      if (settingsData?.webhook_secret && secret === settingsData.webhook_secret) {
        authorized = true;
      }
    }

    if (!authorized) {
      return NextResponse.json(
        { ok: false, error: 'Unauthorized: Invalid webhook secret' },
        { status: 401 }
      );
    }

    const combinedText = `${title} ${text}`.trim();
    const parsed = parseBankNotification(combinedText);

    if (!parsed.amount || parsed.amount <= 0) {
      return NextResponse.json(
        {
          ok: false,
          error: 'ไม่พบตัวเลขยอดเงินในข้อความแจ้งเตือนของธนาคาร',
          raw_text: text,
        },
        { status: 422 }
      );
    }

    const bankLabel = BANK_PACKAGE_NAMES[pkg] || title || pkg || 'แจ้งเตือนธนาคาร';
    const isMerchantApp = pkg === 'com.bangkokbank.mcpro' || pkg === 'com.bangkokbank.merchantpro';
    const isIncome = parsed.type === 'income' || (isMerchantApp && parsed.type !== 'expense');

    // Prepare transaction payload based on detected type
    const insertPayload = isIncome
      ? {
          type: 'income' as const,
          payment_method: 'qr_auto' as const,
          amount: parsed.amount,
          category: 'ขายหน้าร้าน',
          sender_or_note: `${bankLabel}: ${text}`.slice(0, 255),
          raw_notification: JSON.stringify({ title, text, package: pkg }),
          recorded_by: 'ระบบอัตโนมัติ (Webhook เงินเข้า)',
        }
      : {
          type: 'expense' as const,
          payment_method: 'qr_auto' as const,
          amount: parsed.amount,
          category: 'ซื้อของ/โอนจ่ายผ่านบัญชี',
          sender_or_note: `${bankLabel}: ${text}`.slice(0, 255),
          raw_notification: JSON.stringify({ title, text, package: pkg }),
          recorded_by: 'ระบบอัตโนมัติ (Webhook เงินออก)',
        };

    // Deduplication guard: ignore identical webhook delivered twice within 90 seconds
    const dedupSinceIso = new Date(Date.now() - 90 * 1000).toISOString();
    const { data: existingDup } = await supabase
      .from('transactions')
      .select('id, created_at')
      .eq('type', insertPayload.type)
      .eq('amount', insertPayload.amount)
      .eq('sender_or_note', insertPayload.sender_or_note)
      .gte('created_at', dedupSinceIso)
      .limit(1)
      .maybeSingle();

    if (existingDup) {
      return NextResponse.json({
        ok: true,
        duplicate: true,
        transaction_type: insertPayload.type,
        amount: parsed.amount,
        bank: bankLabel,
        transaction: existingDup,
      });
    }

    const { data: inserted, error: insertError } = await supabase
      .from('transactions')
      .insert([insertPayload])
      .select()
      .single();

    if (insertError) {
      console.error('Supabase insert error in webhook:', insertError);
      return NextResponse.json(
        { ok: false, error: insertError.message },
        { status: 500 }
      );
    }

    // Dispatch Telegram alert in background after returning HTTP 200 so MacroDroid never blocks back-to-back bills
    after(async () => {
      try {
        await sendTelegramNotificationServer({
          ...insertPayload,
          created_at: inserted?.created_at,
        });
      } catch (tgErr) {
        console.error('Background Telegram error:', tgErr);
      }
    });

    return NextResponse.json({
      ok: true,
      transaction_type: insertPayload.type,
      amount: parsed.amount,
      bank: bankLabel,
      transaction: inserted,
      telegram: { ok: true, queued: true },
    });
  } catch (err: unknown) {
    const message = err instanceof Error ? err.message : String(err);
    console.error('Webhook POST error:', message);
    return NextResponse.json({ ok: false, error: message }, { status: 500 });
  }
}
