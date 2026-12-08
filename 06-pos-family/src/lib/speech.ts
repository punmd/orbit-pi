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
  } catch {
    // Ignore audio context errors if blocked by browser autoplay policy
  }
}

export function speakPaymentReceived(amount: number) {
  if (typeof window === 'undefined' || !('speechSynthesis' in window)) return;

  try {
    playSuccessChime();

    window.speechSynthesis.cancel();

    const cleanAmount =
      Math.abs(amount % 1) > 0.001 ? amount.toFixed(2) : Math.round(amount).toString();
    const text = `เงินเข้า ${cleanAmount} บาท ขอบคุณค่ะ`;

    const utterance = new SpeechSynthesisUtterance(text);
    utterance.lang = 'th-TH';
    utterance.rate = 1.0;
    utterance.pitch = 1.05;
    utterance.volume = 1.0;

    const voices = window.speechSynthesis.getVoices();
    const thaiVoice = voices.find(
      (v) => v.lang.toLowerCase().includes('th') || v.name.toLowerCase().includes('thai')
    );
    if (thaiVoice) {
      utterance.voice = thaiVoice;
    }

    window.speechSynthesis.speak(utterance);
  } catch (err) {
    console.error('Speech synthesis error:', err);
  }
}
