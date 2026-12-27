import { NextRequest, NextResponse } from 'next/server';
import { sendTelegramNotificationServer } from '@/lib/telegram';

export async function POST(req: NextRequest) {
  try {
    const body = await req.json();
    const amount = Number(body?.amount);
    if (
      !body ||
      (body.type !== 'income' && body.type !== 'expense') ||
      !Number.isFinite(amount) ||
      amount <= 0
    ) {
      return NextResponse.json(
        { ok: false, error: 'Invalid transaction payload (type must be income/expense and amount > 0)' },
        { status: 400 }
      );
    }

    const result = await sendTelegramNotificationServer({
      type: body.type,
      amount,
      payment_method: typeof body.payment_method === 'string' ? body.payment_method.slice(0, 40) : undefined,
      category: typeof body.category === 'string' ? body.category.slice(0, 80) : undefined,
      sender_or_note: typeof body.sender_or_note === 'string' ? body.sender_or_note.slice(0, 255) : undefined,
      recorded_by: typeof body.recorded_by === 'string' ? body.recorded_by.slice(0, 80) : undefined,
      created_at: body.created_at,
    });

    return NextResponse.json(result);
  } catch (err: unknown) {
    const message = err instanceof Error ? err.message : String(err);
    return NextResponse.json({ ok: false, error: message }, { status: 500 });
  }
}
