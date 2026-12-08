'use client';

import Link from 'next/link';
import { usePathname } from 'next/navigation';
import { QrCode, Wallet, BarChart3, Settings } from 'lucide-react';

const NAV_ITEMS = [
  {
    href: '/',
    label: 'รับเงิน POS',
    icon: QrCode,
  },
  {
    href: '/expenses',
    label: 'จดรับ-จ่าย',
    icon: Wallet,
  },
  {
    href: '/dashboard',
    label: 'สรุปบัญชี',
    icon: BarChart3,
  },
  {
    href: '/settings',
    label: 'ตั้งค่าร้าน',
    icon: Settings,
  },
];

export default function BottomNav() {
  const pathname = usePathname();

  return (
    <nav className="fixed bottom-0 left-0 right-0 z-40 bg-white/95 backdrop-blur-md border-t border-slate-200 shadow-[0_-4px_20px_rgba(0,0,0,0.05)]">
      <div className="max-w-lg mx-auto grid grid-cols-4 h-16 px-2">
        {NAV_ITEMS.map((item) => {
          const Icon = item.icon;
          const isActive = pathname === item.href;

          return (
            <Link
              key={item.href}
              href={item.href}
              className={`flex flex-col items-center justify-center gap-1 rounded-xl transition-all active:scale-95 ${
                isActive
                  ? 'text-emerald-600 font-semibold'
                  : 'text-slate-500 hover:text-slate-800'
              }`}
            >
              <div
                className={`p-1.5 rounded-xl transition-colors ${
                  isActive ? 'bg-emerald-50 text-emerald-600' : ''
                }`}
              >
                <Icon className="w-5 h-5" strokeWidth={isActive ? 2.5 : 2} />
              </div>
              <span className="text-[11px] leading-none">{item.label}</span>
            </Link>
          );
        })}
      </div>
    </nav>
  );
}
