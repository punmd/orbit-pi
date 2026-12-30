import { NextRequest, NextResponse } from 'next/server';

/**
 * Lightweight Natural Thai Female TTS Proxy (/api/tts?text=...)
 * Returns audio/mpeg with aggressive caching so common POS amounts play near-instantly
 * with consistent, natural Thai female voice across all Android/iOS/Desktop browsers.
 */
export async function GET(req: NextRequest) {
  try {
    const rawText = (req.nextUrl.searchParams.get('text') || '').trim();
    if (!rawText || rawText.length > 180) {
      return NextResponse.json(
        { ok: false, error: 'Text must be between 1 and 180 characters' },
        { status: 400 }
      );
    }

    const ttsUrl = `https://translate.google.com/translate_tts?ie=UTF-8&tl=th&client=tw-ob&q=${encodeURIComponent(rawText)}`;

    const controller = new AbortController();
    const timeoutId = setTimeout(() => controller.abort(), 3500);

    try {
      const upstream = await fetch(ttsUrl, {
        headers: {
          'User-Agent': 'Mozilla/5.0 (Linux; Android 11) AppleWebKit/537.36 Chrome/120.0.0.0 Mobile Safari/537.36',
          Referer: 'https://translate.google.com/',
        },
        signal: controller.signal,
      });

      if (!upstream.ok) {
        return NextResponse.json(
          { ok: false, error: `Upstream TTS status ${upstream.status}` },
          { status: 502 }
        );
      }

      const audioBuffer = await upstream.arrayBuffer();
      return new NextResponse(audioBuffer, {
        status: 200,
        headers: {
          'Content-Type': 'audio/mpeg',
          'Cache-Control': 'public, max-age=86400, immutable',
        },
      });
    } finally {
      clearTimeout(timeoutId);
    }
  } catch {
    return NextResponse.json({ ok: false, error: 'TTS fetch timeout or error' }, { status: 504 });
  }
}
