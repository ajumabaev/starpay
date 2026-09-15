"use client";

import { useCallback } from "react";

import { apiFetch } from "@/lib/api";
import { useCachedQuery } from "@/lib/hooks/use-cached-query";
import type { ChannelSubscription } from "@/lib/rewards";

export function useChannelSubscription(enabled = true) {
  const fetcher = useCallback(() => apiFetch<ChannelSubscription>("/me/channel-subscription"), []);
  return useCachedQuery<ChannelSubscription>("me:channel-subscription", fetcher, {
    enabled,
    staleMs: 15_000,
  });
}
