'use client';

import { useEffect } from 'react';

export default function OrbitThemeSync() {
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

  return null;
}
