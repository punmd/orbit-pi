'use client';

import { useEffect, useState } from 'react';

const POS_SKINS = [
  { id: 'emerald', label: '🌿 Emerald' },
  { id: 'cafe', label: '☕ Cafe' },
  { id: 'mono', label: '◻ Mono' },
] as const;

function isTrustedOrbitOrigin(origin: string): boolean {
  if (!origin) return false;
  try {
    const h = new URL(origin).hostname;
    return (
      h === window.location.hostname ||
      h === '127.0.0.1' ||
      h === 'localhost' ||
      h.endsWith('.ts.net')
    );
  } catch {
    return false;
  }
}

export default function OrbitThemeSync() {
  const [skinIdx, setSkinIdx] = useState(2);
  const [theme, setTheme] = useState<'light' | 'dark'>('light');
  const [inFrame, setInFrame] = useState(false);

  useEffect(() => {
    const framed = window.self !== window.top;
    setInFrame(framed);
    if (framed) {
      document.documentElement.classList.add('in-frame');
    }

    const apply = (nextTheme: string | null, nextOrbitSkin?: string | null) => {
      const resolved: 'light' | 'dark' = nextTheme === 'dark' ? 'dark' : 'light';
      setTheme(resolved);
      document.documentElement.setAttribute('data-theme', resolved);
      document.documentElement.classList.toggle('dark', resolved === 'dark');
      if (nextOrbitSkin && ['obsidian', 'glass', 'nordic'].includes(nextOrbitSkin)) {
        document.documentElement.setAttribute('data-orbit-skin', nextOrbitSkin);
      }
      try {
        localStorage.setItem('orbitpi-theme', resolved);
        if (nextOrbitSkin) localStorage.setItem('orbitpi-skin', nextOrbitSkin);
      } catch {
        // ignore storage errors
      }
    };

    try {
      const q = new URLSearchParams(window.location.search);
      const qTheme = q.get('orbit_theme') || localStorage.getItem('orbitpi-theme');
      const qOrbitSkin = q.get('orbit_skin') || localStorage.getItem('orbitpi-skin');
      apply(qTheme, framed ? qOrbitSkin || 'obsidian' : null);

      const savedSkin = localStorage.getItem('orbitpi-pos-skin') || 'mono';
      const idx = POS_SKINS.findIndex((s) => s.id === savedSkin);
      const validIdx = idx >= 0 ? idx : 2;
      setSkinIdx(validIdx);
      document.documentElement.setAttribute('data-skin', POS_SKINS[validIdx].id);
    } catch {
      apply('light');
    }

    const onMessage = (e: MessageEvent) => {
      if (e.data && e.data.type === 'orbitpi-theme' && isTrustedOrbitOrigin(e.origin)) {
        apply(e.data.theme, e.data.skin);
      }
    };
    window.addEventListener('message', onMessage);
    return () => window.removeEventListener('message', onMessage);
  }, []);

  if (inFrame) {
    return null;
  }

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
