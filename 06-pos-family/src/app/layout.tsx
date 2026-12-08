import type { Metadata, Viewport } from 'next';
import { Prompt } from 'next/font/google';
import './globals.css';
import BottomNav from '@/components/BottomNav';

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
  themeColor: '#059669',
  width: 'device-width',
  initialScale: 1,
  maximumScale: 1,
  userScalable: false,
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="th" suppressHydrationWarning>
      <body
        suppressHydrationWarning
        className={`${prompt.variable} font-sans bg-slate-50 text-slate-900 min-h-screen pb-20`}
      >
        <main className="max-w-3xl mx-auto px-3 sm:px-6 pt-3 pb-8">{children}</main>
        <BottomNav />
      </body>
    </html>
  );
}
