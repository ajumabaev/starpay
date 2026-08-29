export type ReferralInviteeBonus = {
  is_invitee: boolean;
  stages_total: number;
  stages_completed: number;
  /** Percent for stages 1–3. */
  percents: [string, string, string] | string[];
  earned_stars: string;
};

export type ReferralSummary = {
  code: string;
  deep_link: string | null;
  referral_enabled: boolean;
  /** Referrer reward % of invitee purchased Stars. */
  referrer_percent?: string;
  invitee_count: number;
  lifetime_referrer_earned_stars: string;
  reward_stars_available: string;
  /** Present when user joined via invite; stages for first N purchases. */
  invitee_bonus?: ReferralInviteeBonus;
};

export type ReferralInvitee = {
  first_name?: string;
  last_name?: string;
  display_name: string;
  completed_orders: number;
  earned_stars: string;
};

export type ReferralInviteesPage = {
  page: number;
  page_size: number;
  total: number;
  items: ReferralInvitee[];
};

import type { BalanceTopupOperation } from "@/lib/balance";

export type RewardsBalance = {
  asset_symbol: string;
  available: string;
  lifetime_earned: string;
  lifetime_withdrawn: string;
  withdraw_enabled: boolean;
  withdraw_min: string;
  /** Max Stars per single withdraw; "0" means no cap. */
  withdraw_max?: string;
  pending_topup?: BalanceTopupOperation | null;
};

export type CryptoOperation = {
  id: string;
  number: number;
  op_type: string;
  status: string;
  asset_symbol: string;
  amount: string;
  destination_address: string;
  failure_code?: string | null;
  created_at: string;
  completed_at?: string | null;
};

export type ChannelSubscription = {
  subscribed: boolean;
  /** True only when Bot API confirmed membership check succeeded. */
  checkable: boolean;
  channel_url: string | null;
  channel_title?: string;
  /** Same-origin proxy URL for the Telegram channel avatar (no bot token). */
  channel_photo_url?: string | null;
};
