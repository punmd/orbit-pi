'use client';

import { useEffect, useState } from 'react';

const POS_SKINS = [
  { id: 'emerald', label: '🌿 Emerald' },
  { id: 'cafe', label: '☕ Cafe' },
  { id: 'mono', label: '◻ Mono' },
] as const;

export default function OrbitThemeSync() {
  const [skinIdx, setSkinIdx] = useState(2); // default: mono
  const [theme, setTheme] = useState<'light' | 'dark'>('light');

  useEffect(() => {
    const apply = (nextTheme: string | null) => {
      const resolved: 'light' | 'dark' = nextTheme === 'dark' ? 'dark' : 'light';
      setTheme(resolved);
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
      const savedSkin = localStorage.getItem('orbitpi-pos-skin') || 'mono';
      const idx = POS_SKINS.findIndex((s) => s.id === savedSkin);
      const validIdx = idx >= 0 ? idx : 2;
      setSkinIdx(validIdx);
      document.documentElement.setAttribute('data-skin', POS_SKINS[validIdx].id);
    } catch {
      apply('light');
    }

    const onMessage = (e: MessageEvent) => {
      if (e.data && e.data.type === 'orbitpi-theme') {
        apply(e.data.theme);
      }
    };
    window.addEventListener('message', onMessage);
    return () => window.removeEventListener('message', onMessage);
  }, []);

  const toggleTheme = () => {
    const next: 'light' | 'dark' = theme === 'dark' ? 'light' : 'dark';
    setTheme(next);
    document.documentElement.setAttribute('data-theme', next);
    document.documentElement.classList.toggle('dark', next === 'dark');
    try {
      localStorage.setItem('orbitpi-theme', next);
    } catch {
      // ignore storage errors
    }
  };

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
    <div className="max-w-3xl mx-auto px-3 sm:px-6 pt-2 flex justify-end gap-1.5">
      <button
        type="button"
        onClick={toggleTheme}
        title={theme === 'dark' ? 'สลับเป็นโหมดสว่าง (White Mode)' : 'สลับเป็นโหมดมืด (Dark Mode)'}
        className="text-[11px] font-medium px-2.5 py-1 rounded-full border transition cursor-pointer"
        style={{
          background: 'var(--orbit-chip)',
          borderColor: 'var(--orbit-border)',
          color: 'var(--orbit-fg2)',
        }}
      >
        {theme === 'dark' ? '☀️ โหมดสว่าง' : '🌙 โหมดมืด'}
      </button>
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
