"use client";

/**
 * Lightweight toast shell — keeps framer-motion out of the initial cold-start bundle.
 * The animated stack chunk is loaded on demand the first time a toast appears.
 */

import dynamic from "next/dynamic";
import { useEffect, useState } from "react";

import { getActiveToasts, subscribeToast, type ToastItem } from "@/lib/toast-store";

const ToasterStack = dynamic(() => import("@/components/toaster-stack"), {
  ssr: false,
});

export function AppToaster() {
  const [toasts, setToasts] = useState<ToastItem[]>([]);
  const [activated, setActivated] = useState(false);

  useEffect(() => {
    const sync = () => {
      const next = getActiveToasts();
      setToasts(next);
      if (next.length > 0) setActivated(true);
    };
    sync();
    return subscribeToast(sync);
  }, []);

  if (!activated) return null;
  return <ToasterStack toasts={toasts} />;
}
