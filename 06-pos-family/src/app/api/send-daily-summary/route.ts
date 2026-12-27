import { NextRequest, NextResponse } from 'next/server';
import { sendDailySummaryTelegramServer, DailyClosingStats } from '@/lib/telegram';

export async function POST(req: NextRequest) {
  try {
    const body = (await req.json()) as DailyClosingStats;
    if (
      !body ||
      !Number.isFinite(Number(body.totalIncome)) ||
      !Number.isFinite(Number(body.totalExpense))
    ) {
      return NextResponse.json(
        { ok: false, error: 'Invalid summary statistics payload' },
        { status: 400 }
      );
    }

    const result = await sendDailySummaryTelegramServer(body);
    return NextResponse.json(result);
  } catch (err: unknown) {
    const message = err instanceof Error ? err.message : String(err);
    return NextResponse.json({ ok: false, error: message }, { status: 500 });
  }
}
