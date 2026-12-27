'use client';

import Link from 'next/link';
import { usePathname } from 'next/navigation';
import { QrCode, Wallet, BarChart3 } from 'lucide-react';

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
];

export default function BottomNav() {
  const pathname = usePathname();

  // Keep Admin Settings (/settings, /macrodroid) separated from daily storefront navigation
  if (pathname?.startsWith('/settings') || pathname?.startsWith('/macrodroid')) {
    return null;
  }

  return (
    <nav className="fixed bottom-0 left-0 right-0 z-40 orbit-pos-nav">
      <div className="max-w-lg mx-auto grid grid-cols-3 h-16 px-2">
        {NAV_ITEMS.map((item) => {
          const Icon = item.icon;
          const isActive = pathname === item.href;

          return (
            <Link
              key={item.href}
              href={item.href}
              className="flex flex-col items-center justify-center gap-1 rounded-xl transition-all active:scale-95"
              style={{
                color: isActive ? 'var(--orbit-accent)' : 'var(--orbit-muted)',
                fontWeight: isActive ? 600 : 500,
              }}
            >
              <div
                className="p-1.5 rounded-xl transition-colors"
                style={{
                  background: isActive ? 'var(--orbit-accent-soft)' : 'transparent',
                  color: isActive ? 'var(--orbit-accent)' : 'inherit',
                }}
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
