'use client';

export interface SpeakPaymentOptions {
  paymentMethod?: string | null;
  senderNote?: string | null;
}

export function playSuccessChime() {
  if (typeof window === 'undefined') return;
  try {
    const AudioCtx =
      window.AudioContext ||
      (window as unknown as { webkitAudioContext: typeof AudioContext }).webkitAudioContext;
    if (!AudioCtx) return;
    const ctx = new AudioCtx();

    const now = ctx.currentTime;
    const osc1 = ctx.createOscillator();
    const osc2 = ctx.createOscillator();
    const gain = ctx.createGain();

    osc1.type = 'sine';
    osc2.type = 'triangle';

    // Pleasant two-tone retail chime (E5 -> B5)
    osc1.frequency.setValueAtTime(659.25, now);
    osc1.frequency.setValueAtTime(987.77, now + 0.12);

    osc2.frequency.setValueAtTime(1318.5, now);
    osc2.frequency.setValueAtTime(1975.5, now + 0.12);

    gain.gain.setValueAtTime(0.24, now);
    gain.gain.exponentialRampToValueAtTime(0.001, now + 0.55);

    osc1.connect(gain);
    osc2.connect(gain);
    gain.connect(ctx.destination);

    osc1.start(now);
    osc2.start(now);
    osc1.stop(now + 0.55);
    osc2.stop(now + 0.55);

    setTimeout(() => {
      ctx.close().catch(() => {});
    }, 700);
  } catch {
    // Ignore audio context errors if blocked by autoplay policy
  }
}

function formatSpokenThaiAmount(amount: number): string {
  const safe = Math.max(0, Number(amount) || 0);
  const baht = Math.floor(safe);
  const satang = Math.round((safe - baht) * 100);

  if (baht === 0 && satang > 0) {
    return `${satang} สตางค์`;
  }
  if (satang > 0) {
    return `${baht} บาท ${satang} สตางค์`;
  }
  return `${baht} บาท`;
}

let phraseCounter = 0;

function buildNaturalThaiPhrase(amount: number, options?: SpeakPaymentOptions): string {
  const spokenAmount = formatSpokenThaiAmount(amount);
  const method = options?.paymentMethod || 'qr_auto';

  if (method === 'cash') {
    const cashPhrases = [
      `รับเงินสด ${spokenAmount} เรียบร้อยค่ะ ขอบคุณมากนะคะ`,
      `ได้รับเงินสด ${spokenAmount} แล้วค่ะ ขอบคุณที่อุดหนุนนะคะ`,
    ];
    return cashPhrases[phraseCounter++ % cashPhrases.length];
  }

  const qrPhrases = [
    `ได้รับเงินโอน ${spokenAmount} เรียบร้อยแล้วค่ะ ขอบคุณที่อุดหนุนนะคะ`,
    `ยอดเงินเข้า ${spokenAmount} แล้วค่ะ ขอบคุณมากนะคะ`,
    `รับชำระ ${spokenAmount} สำเร็จค่ะ ขอบคุณที่อุดหนุนร้านเรานะคะ`,
  ];
  return qrPhrases[phraseCounter++ % qrPhrases.length];
}

let cachedThaiVoice: SpeechSynthesisVoice | undefined;

function pickCuteThaiFemaleVoice(
  voices: SpeechSynthesisVoice[]
): SpeechSynthesisVoice | undefined {
  const thaiVoices = voices.filter(
    (v) => v.lang.toLowerCase().startsWith('th') || v.name.toLowerCase().includes('thai')
  );
  if (thaiVoices.length === 0) return undefined;

  const preferredKeywords = ['premwadee', 'kanya', 'achara', 'female', 'google', 'th-th-x-htm'];
  for (const kw of preferredKeywords) {
    const match = thaiVoices.find(
      (v) => v.name.toLowerCase().includes(kw) || v.voiceURI.toLowerCase().includes(kw)
    );
    if (match) return match;
  }
  return thaiVoices[0];
}

export function warmUpSpeechVoices() {
  if (typeof window === 'undefined' || !('speechSynthesis' in window)) return;
  try {
    const resolve = () => {
      const voices = window.speechSynthesis.getVoices();
      if (voices.length > 0) {
        cachedThaiVoice = pickCuteThaiFemaleVoice(voices);
      }
    };
    resolve();
    if (typeof window.speechSynthesis.onvoiceschanged !== 'undefined') {
      window.speechSynthesis.onvoiceschanged = resolve;
    }
  } catch {
    // Ignore init errors
  }
}

function speakWithBrowserFallback(text: string): Promise<void> {
  return new Promise((resolve) => {
    if (typeof window === 'undefined' || !('speechSynthesis' in window)) {
      resolve();
      return;
    }
    try {
      window.speechSynthesis.cancel();
      const utterance = new SpeechSynthesisUtterance(text);
      utterance.lang = 'th-TH';
      utterance.rate = 1.04;
      utterance.pitch = 1.18;
      utterance.volume = 1.0;

      const femaleVoice =
        cachedThaiVoice || pickCuteThaiFemaleVoice(window.speechSynthesis.getVoices());
      if (femaleVoice) {
        cachedThaiVoice = femaleVoice;
        utterance.voice = femaleVoice;
      }

      utterance.onend = () => resolve();
      utterance.onerror = () => resolve();
      window.speechSynthesis.speak(utterance);
    } catch {
      resolve();
    }
  });
}

function speakWithNaturalApi(text: string): Promise<boolean> {
  return new Promise((resolve) => {
    if (typeof window === 'undefined' || typeof Audio === 'undefined') {
      resolve(false);
      return;
    }

    let settled = false;
    const finish = (ok: boolean) => {
      if (settled) return;
      settled = true;
      clearTimeout(loadTimeout);
      resolve(ok);
    };

    const audio = new Audio(`/api/tts?text=${encodeURIComponent(text)}`);
    audio.playbackRate = 1.06;
    audio.volume = 1.0;

    // If natural TTS takes >1.8s to start playing, fall back immediately so alert stays real-time
    const loadTimeout = setTimeout(() => {
      try {
        audio.pause();
      } catch {
        // ignore
      }
      finish(false);
    }, 1800);

    audio.onplaying = () => {
      clearTimeout(loadTimeout);
    };
    audio.onended = () => finish(true);
    audio.onerror = () => finish(false);

    audio.play().catch(() => finish(false));
  });
}

// FIFO speech queue so back-to-back customer payments never cut each other off
const speechQueue: string[] = [];
let isSpeakingQueue = false;

async function drainSpeechQueue() {
  if (isSpeakingQueue) return;
  isSpeakingQueue = true;

  while (speechQueue.length > 0) {
    const nextText = speechQueue.shift();
    if (!nextText) continue;

    playSuccessChime();
    await new Promise((r) => setTimeout(r, 90));

    const playedNatural = await speakWithNaturalApi(nextText);
    if (!playedNatural) {
      await speakWithBrowserFallback(nextText);
    }
  }

  isSpeakingQueue = false;
}

export function speakPaymentReceived(amount: number, options?: SpeakPaymentOptions) {
  if (typeof window === 'undefined') return;
  const phrase = buildNaturalThaiPhrase(amount, options);
  speechQueue.push(phrase);
  void drainSpeechQueue();
}
