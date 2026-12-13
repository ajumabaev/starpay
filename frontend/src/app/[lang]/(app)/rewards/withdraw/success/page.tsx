"use client";

import { useEffect } from "react";

import { useLocalizedRouter } from "@/components/ui/localized-link";

/** Legacy success URL — withdraw returns to balance; outcome is toasted via SSE. */
export default function WithdrawSuccessRedirectPage() {
  const router = useLocalizedRouter();

  useEffect(() => {
    router.replace("/balance");
  }, [router]);

  return null;
}
