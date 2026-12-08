import { NextRequest, NextResponse } from 'next/server';
import { sendTelegramNotificationServer } from '@/lib/telegram';

export async function POST(req: NextRequest) {
  try {
    const body = await req.json();
    if (!body || typeof body.amount === 'undefined' || !body.type) {
      return NextResponse.json(
        { ok: false, error: 'Missing required transaction fields (type, amount)' },
        { status: 400 }
      );
    }

    const result = await sendTelegramNotificationServer({
      type: body.type,
      amount: Number(body.amount),
      payment_method: body.payment_method,
      category: body.category,
      sender_or_note: body.sender_or_note,
      recorded_by: body.recorded_by,
      created_at: body.created_at,
    });

    return NextResponse.json(result);
  } catch (err: unknown) {
    const message = err instanceof Error ? err.message : String(err);
    return NextResponse.json({ ok: false, error: message }, { status: 500 });
  }
}
