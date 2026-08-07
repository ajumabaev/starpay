"use client";

import { useSyncExternalStore } from "react";

import {
  getRewardWithdrawDraft,
  subscribeRewardWithdrawDraft,
  type RewardWithdrawDraft,
} from "@/lib/reward-withdraw-draft-store";

export function useRewardWithdrawDraft(): RewardWithdrawDraft {
  return useSyncExternalStore(
    subscribeRewardWithdrawDraft,
    getRewardWithdrawDraft,
    getRewardWithdrawDraft,
  );
}
