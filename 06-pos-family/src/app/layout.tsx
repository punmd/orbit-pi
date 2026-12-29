import type { Metadata, Viewport } from 'next';
import { Prompt } from 'next/font/google';
import './globals.css';
import BottomNav from '@/components/BottomNav';
import OrbitThemeSync from '@/components/OrbitThemeSync';

const prompt = Prompt({
  subsets: ['thai', 'latin'],
  weight: ['300', '400', '500', '600', '700'],
  variable: '--font-prompt',
});

export const metadata: Metadata = {
  title: 'Zero-Token POS & บัญชีครอบครัว',
  description: 'ระบบรับเงินหน้าร้านพร้อมเพย์อัตโนมัติ และบัญชีรายรับ-รายจ่ายครอบครัว',
  manifest: '/manifest.json',
  appleWebApp: {
    capable: true,
    statusBarStyle: 'default',
    title: 'POS ครอบครัว',
  },
};

export const viewport: Viewport = {
  themeColor: '#090B10',
  width: 'device-width',
  initialScale: 1,
  maximumScale: 1,
  userScalable: false,
  viewportFit: 'cover',
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="th" data-theme="light" data-skin="mono" suppressHydrationWarning>
      <head>
        <link rel="preconnect" href="https://fonts.googleapis.com" />
        <link rel="preconnect" href="https://fonts.gstatic.com" crossOrigin="anonymous" />
        <link
          href="https://fonts.googleapis.com/css2?family=IBM+Plex+Sans+Thai:wght@400;500;600;700&family=JetBrains+Mono:wght@400;500;600&display=swap"
          rel="stylesheet"
        />
        <script
          dangerouslySetInnerHTML={{
            __html: `(function(){try{if(window.self!==window.top)document.documentElement.classList.add('in-frame');var q=new URLSearchParams(window.location.search);var t=q.get('orbit_theme')||localStorage.getItem('orbitpi-theme');var r=(t==='dark')?'dark':'light';document.documentElement.setAttribute('data-theme',r);document.documentElement.classList.toggle('dark',r==='dark');var os=q.get('orbit_skin')||localStorage.getItem('orbitpi-skin');if(os&&['obsidian','glass','nordic'].indexOf(os)>=0)document.documentElement.setAttribute('data-orbit-skin',os);var s=localStorage.getItem('orbitpi-pos-skin')||'mono';document.documentElement.setAttribute('data-skin',s);}catch(e){}})();`,
          }}
        />
      </head>
      <body
        suppressHydrationWarning
        className={`${prompt.variable} font-sans orbit-pos-body min-h-screen pb-20`}
      >
        <OrbitThemeSync />
        <main className="max-w-3xl mx-auto px-3 sm:px-6 pt-3 pb-8">{children}</main>
        <BottomNav />
      </body>
    </html>
  );
}
