import { createClient } from '@supabase/supabase-js';

const supabaseUrl = process.env.NEXT_PUBLIC_SUPABASE_URL || 'https://jqdldczsdyinounsxzlb.supabase.co';
const supabaseAnonKey =
  process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY || 'sb_publishable_xmV6SV4bjchALG8Ou7igbg_UXOSQvHy';

export const supabase = createClient(supabaseUrl, supabaseAnonKey, {
  realtime: {
    params: {
      eventsPerSecond: 10,
    },
  },
});

export type TransactionType = 'income' | 'expense';
export type PaymentMethod = 'qr_auto' | 'qr_manual' | 'cash' | 'slip_qr';

export interface Transaction {
  id: string;
  created_at: string;
  type: TransactionType;
  payment_method: PaymentMethod | string | null;
  amount: number;
  category: string | null;
  sender_or_note: string | null;
  ref_id: string | null;
  raw_notification: string | null;
  recorded_by: string | null;
}

export interface ShopSettings {
  id: number;
  shop_name: string;
  promptpay_id: string;
  webhook_secret: string;
  updated_at?: string;
}
