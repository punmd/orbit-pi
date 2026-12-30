'use client';

export function playSuccessChime() {
  if (typeof window === 'undefined') return;
  try {
    const AudioCtx = window.AudioContext || (window as unknown as { webkitAudioContext: typeof AudioContext }).webkitAudioContext;
    if (!AudioCtx) return;
    const ctx = new AudioCtx();

    const now = ctx.currentTime;
    const osc1 = ctx.createOscillator();
    const osc2 = ctx.createOscillator();
    const gain = ctx.createGain();

    osc1.type = 'sine';
    osc2.type = 'triangle';

    // Two-tone pleasant POS chime (E5 -> B5)
    osc1.frequency.setValueAtTime(659.25, now);
    osc1.frequency.setValueAtTime(987.77, now + 0.14);

    osc2.frequency.setValueAtTime(1318.5, now);
    osc2.frequency.setValueAtTime(1975.5, now + 0.14);

    gain.gain.setValueAtTime(0.25, now);
    gain.gain.exponentialRampToValueAtTime(0.001, now + 0.65);

    osc1.connect(gain);
    osc2.connect(gain);
    gain.connect(ctx.destination);

    osc1.start(now);
    osc2.start(now);
    osc1.stop(now + 0.65);
    osc2.stop(now + 0.65);

    // Close AudioContext after chime finishes to prevent leaks on 24/7 POS screens
    setTimeout(() => {
      ctx.close().catch(() => {});
    }, 800);
  } catch {
    // Ignore audio context errors if blocked by browser autoplay policy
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

let cachedThaiVoice: SpeechSynthesisVoice | undefined;

function pickCuteThaiFemaleVoice(voices: SpeechSynthesisVoice[]): SpeechSynthesisVoice | undefined {
  const thaiVoices = voices.filter(
    (v) => v.lang.toLowerCase().startsWith('th') || v.name.toLowerCase().includes('thai')
  );
  if (thaiVoices.length === 0) return undefined;

  // Prefer natural Thai female voices across Edge/Windows, Apple/iOS, and Android/Chrome
  const preferredKeywords = ['premwadee', 'kanya', 'achara', 'female', 'google', 'th-th-x-htm'];
  for (const kw of preferredKeywords) {
    const match = thaiVoices.find(
      (v) => v.name.toLowerCase().includes(kw) || v.voiceURI.toLowerCase().includes(kw)
    );
    if (match) return match;
  }
  return thaiVoices[0];
}

/**
 * Preload Thai TTS voices on page load so the very first payment alert speaks with zero voice-lookup delay.
 */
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
    // Ignore speech synthesis init errors
  }
}

export function speakPaymentReceived(amount: number) {
  if (typeof window === 'undefined' || !('speechSynthesis' in window)) return;

  try {
    playSuccessChime();

    window.speechSynthesis.cancel();

    const spokenAmount = formatSpokenThaiAmount(amount);
    const text = `ได้รับเงิน ${spokenAmount} แล้วค่ะ ขอบคุณที่อุดหนุนนะคะ`;

    const speakNow = () => {
      const utterance = new SpeechSynthesisUtterance(text);
      utterance.lang = 'th-TH';
      utterance.rate = 1.05;
      utterance.pitch = 1.18;
      utterance.volume = 1.0;

      const femaleVoice =
        cachedThaiVoice || pickCuteThaiFemaleVoice(window.speechSynthesis.getVoices());
      if (femaleVoice) {
        cachedThaiVoice = femaleVoice;
        utterance.voice = femaleVoice;
      }

      window.speechSynthesis.speak(utterance);
    };

    // Minimal 60ms offset so chime attacks cleanly and voice starts near-instantly
    setTimeout(speakNow, 60);
  } catch (err) {
    console.error('Speech synthesis error:', err);
  }
}
