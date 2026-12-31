'use client';

export interface SpeakPaymentOptions {
  paymentMethod?: string | null;
  senderNote?: string | null;
}

// Tiny silent WAV used once on first user tap to unlock HTMLAudioElement on Android Chrome / iOS Safari
const SILENT_WAV_DATA_URI =
  'data:audio/wav;base64,UklGRigAAABXQVZFZm10IBIAAAABAAEARKwAAIhYAQACABAAAABkYXRhAgAAAAEA';

let sharedAudio: HTMLAudioElement | null = null;
let sharedAudioCtx: AudioContext | null = null;
let audioUnlockedFlag = false;

function getSharedAudio(): HTMLAudioElement | null {
  if (typeof window === 'undefined' || typeof Audio === 'undefined') return null;
  if (!sharedAudio) {
    sharedAudio = new Audio();
    sharedAudio.preload = 'auto';
  }
  return sharedAudio;
}

function getSharedAudioContext(): AudioContext | null {
  if (typeof window === 'undefined') return null;
  const AudioCtx =
    window.AudioContext ||
    (window as unknown as { webkitAudioContext: typeof AudioContext }).webkitAudioContext;
  if (!AudioCtx) return null;
  if (!sharedAudioCtx || sharedAudioCtx.state === 'closed') {
    sharedAudioCtx = new AudioCtx();
  }
  return sharedAudioCtx;
}

export function isAudioUnlocked(): boolean {
  return audioUnlockedFlag;
}

/**
 * Call once from any user gesture (pointerdown/touchstart/click) to unlock
 * both Web Audio API (chime) and shared HTMLAudioElement (/api/tts) for 24/7 playback.
 */
export function unlockAudioPlayback(): boolean {
  if (typeof window === 'undefined') return false;
  if (audioUnlockedFlag) return true;

  try {
    const ctx = getSharedAudioContext();
    if (ctx && ctx.state === 'suspended') {
      ctx.resume().catch(() => {});
    }

    const audio = getSharedAudio();
    if (audio) {
      audio.src = SILENT_WAV_DATA_URI;
      audio.muted = true;
      const playPromise = audio.play();
      if (playPromise && typeof playPromise.then === 'function') {
        playPromise
          .then(() => {
            audio.pause();
            audio.currentTime = 0;
            audio.muted = false;
            audioUnlockedFlag = true;
          })
          .catch(() => {
            audio.muted = false;
          });
      } else {
        audio.muted = false;
        audioUnlockedFlag = true;
      }
    }

    warmUpSpeechVoices();
    audioUnlockedFlag = true;
    return true;
  } catch {
    return false;
  }
}

export function playSuccessChime() {
  if (typeof window === 'undefined') return;
  try {
    const ctx = getSharedAudioContext();
    if (!ctx) return;
    if (ctx.state === 'suspended') {
      ctx.resume().catch(() => {});
    }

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
      `รับเงินสด ${spokenAmount} แล้วค่ะ ขอบคุณมากนะคะ`,
      `ได้รับเงินสด ${spokenAmount} แล้วค่ะ ขอบคุณที่อุดหนุนนะคะ`,
    ];
    return cashPhrases[phraseCounter++ % cashPhrases.length];
  }

  const qrPhrases = [
    `ได้รับเงินโอน ${spokenAmount} แล้วค่ะ ขอบคุณที่อุดหนุนนะคะ`,
    `ยอดเงินเข้า ${spokenAmount} แล้วค่ะ ขอบคุณมากนะคะ`,
    `รับชำระ ${spokenAmount} แล้วค่ะ ขอบคุณที่อุดหนุนนะคะ`,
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

    let settled = false;
    const done = () => {
      if (settled) return;
      settled = true;
      clearTimeout(safetyTimer);
      resolve();
    };

    // Safety timeout prevents Android Chrome speechSynthesis onend bug from hanging the queue
    const safetyTimer = setTimeout(done, 7000);

    try {
      window.speechSynthesis.cancel();
      if (typeof window.speechSynthesis.resume === 'function') {
        window.speechSynthesis.resume();
      }

      const utterance = new SpeechSynthesisUtterance(text);
      utterance.lang = 'th-TH';
      utterance.rate = 1.22;
      utterance.pitch = 1.16;
      utterance.volume = 1.0;

      const femaleVoice =
        cachedThaiVoice || pickCuteThaiFemaleVoice(window.speechSynthesis.getVoices());
      if (femaleVoice) {
        cachedThaiVoice = femaleVoice;
        utterance.voice = femaleVoice;
      }

      utterance.onend = done;
      utterance.onerror = done;
      window.speechSynthesis.speak(utterance);
    } catch {
      done();
    }
  });
}

function speakWithNaturalApi(text: string): Promise<boolean> {
  return new Promise((resolve) => {
    const audio = getSharedAudio();
    if (!audio) {
      resolve(false);
      return;
    }

    let settled = false;
    const finish = (ok: boolean) => {
      if (settled) return;
      settled = true;
      clearTimeout(loadTimeout);
      clearTimeout(maxPlayTimeout);
      audio.onplaying = null;
      audio.onended = null;
      audio.onerror = null;
      resolve(ok);
    };

    // If natural TTS takes >2s to start playing, fall back immediately so alert stays real-time
    const loadTimeout = setTimeout(() => {
      try {
        audio.pause();
      } catch {
        // ignore
      }
      finish(false);
    }, 2000);

    // Hard cap so audio element can never hang the speech queue
    const maxPlayTimeout = setTimeout(() => finish(true), 12000);

    audio.onplaying = () => {
      clearTimeout(loadTimeout);
      audioUnlockedFlag = true;
    };
    audio.onended = () => finish(true);
    audio.onerror = () => finish(false);

    try {
      audio.pause();
      audio.muted = false;
      audio.volume = 1.0;
      audio.src = `/api/tts?text=${encodeURIComponent(text)}`;
      audio.playbackRate = 1.24;
      const playPromise = audio.play();
      if (playPromise && typeof playPromise.catch === 'function') {
        playPromise.catch(() => finish(false));
      }
    } catch {
      finish(false);
    }
  });
}

// FIFO speech queue with try/finally guarantee so back-to-back payments never hang or cut off
const speechQueue: string[] = [];
let isSpeakingQueue = false;

async function drainSpeechQueue() {
  if (isSpeakingQueue) return;
  isSpeakingQueue = true;

  try {
    while (speechQueue.length > 0) {
      const nextText = speechQueue.shift();
      if (!nextText) continue;

      playSuccessChime();
      await new Promise((r) => setTimeout(r, 50));

      const playedNatural = await speakWithNaturalApi(nextText);
      if (!playedNatural) {
        await speakWithBrowserFallback(nextText);
      }
    }
  } finally {
    isSpeakingQueue = false;
    if (speechQueue.length > 0) {
      void drainSpeechQueue();
    }
  }
}

export function speakPaymentReceived(amount: number, options?: SpeakPaymentOptions) {
  if (typeof window === 'undefined') return;
  const phrase = buildNaturalThaiPhrase(amount, options);
  speechQueue.push(phrase);
  void drainSpeechQueue();
}
