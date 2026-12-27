'use client';

import { useEffect, useState } from 'react';

const POS_SKINS = [
  { id: 'emerald', label: '🌿 Emerald' },
  { id: 'cafe', label: '☕ Cafe' },
  { id: 'mono', label: '◻ Mono' },
] as const;

export default function OrbitThemeSync() {
  const [skinIdx, setSkinIdx] = useState(0);

  useEffect(() => {
    const apply = (theme: string | null) => {
      const resolved = theme === 'light' ? 'light' : 'dark';
      document.documentElement.setAttribute('data-theme', resolved);
      document.documentElement.classList.toggle('dark', resolved === 'dark');
      try {
        localStorage.setItem('orbitpi-theme', resolved);
      } catch {
        // ignore storage errors
      }
    };

    try {
      apply(localStorage.getItem('orbitpi-theme'));
      const savedSkin = localStorage.getItem('orbitpi-pos-skin') || 'emerald';
      const idx = POS_SKINS.findIndex((s) => s.id === savedSkin);
      const validIdx = idx >= 0 ? idx : 0;
      setSkinIdx(validIdx);
      document.documentElement.setAttribute('data-skin', POS_SKINS[validIdx].id);
    } catch {
      apply('dark');
    }

    const onMessage = (e: MessageEvent) => {
      if (e.data && e.data.type === 'orbitpi-theme') {
        apply(e.data.theme);
      }
    };
    window.addEventListener('message', onMessage);
    return () => window.removeEventListener('message', onMessage);
  }, []);

  const cycleSkin = () => {
    const next = (skinIdx + 1) % POS_SKINS.length;
    setSkinIdx(next);
    const skinId = POS_SKINS[next].id;
    document.documentElement.setAttribute('data-skin', skinId);
    try {
      localStorage.setItem('orbitpi-pos-skin', skinId);
    } catch {
      // ignore storage errors
    }
  };

  return (
    <div className="max-w-3xl mx-auto px-3 sm:px-6 pt-2 flex justify-end">
      <button
        type="button"
        onClick={cycleSkin}
        title="สลับโทนสีร้าน POS"
        className="text-[11px] font-medium px-2.5 py-1 rounded-full border transition cursor-pointer"
        style={{
          background: 'var(--orbit-chip)',
          borderColor: 'var(--orbit-border)',
          color: 'var(--orbit-fg2)',
        }}
      >
        {POS_SKINS[skinIdx].label}
      </button>
    </div>
  );
}
