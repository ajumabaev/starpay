import type { TelegramGift } from "@/lib/gifts";

export type SpendGiftTierProgress = {
  id: string;
  threshold_usd: string;
  /** Exact UZS mirror when admin entered UZS (optional for older payloads). */
  threshold_uzs?: string;
  spent_usd: string;
  progress: number;
  unlocked: boolean;
  claimed_today: boolean;
  sort_order: number;
  gift: TelegramGift;
  resets_at?: string;
};

export type SpendGiftsResponse = {
  enabled: boolean;
  spent_usd: string;
  resets_at: string;
  items: SpendGiftTierProgress[];
};

export type SpendGiftClaim = {
  id: string;
  number: number;
  status: string;
  claim_date: string;
  recipient: string;
  anonymous: boolean;
  message: string;
  spent_usd: string;
  threshold_usd: string;
  tier_id: string;
  gift: TelegramGift;
  completed_at: string | null;
  created_at: string | null;
};
