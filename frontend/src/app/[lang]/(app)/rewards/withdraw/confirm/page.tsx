"use client";

import { useEffect } from "react";

import { useLocalizedRouter } from "@/components/ui/localized-link";

/** Legacy confirm route — confirmation now lives in ActionSheet on /rewards/withdraw. */
export default function WithdrawConfirmRedirectPage() {
  const router = useLocalizedRouter();

  useEffect(() => {
    router.replace("/rewards/withdraw");
  }, [router]);

  return null;
}
