"use client";

/**
 * Toast UI — motion copied from premium-service (framer-motion spring stack).
 * Newest on top; previous slides down/scales; exit flies up.
 */

import { CheckCircle, Info, Warning, XCircle } from "@phosphor-icons/react";
import { AnimatePresence, motion } from "framer-motion";
import { useEffect, useState } from "react";
import { createPortal } from "react-dom";

import {
  dismissToast,
  getActiveToasts,
  subscribeToast,
  type ToastItem,
} from "@/lib/toast-store";
const TOAST_ICON = {
  success: { Icon: CheckCircle, tint: "var(--ping-good)" },
  error: { Icon: XCircle, tint: "var(--destructive)" },
  warning: { Icon: Warning, tint: "var(--ping-warn)" },
  info: { Icon: Info, tint: "var(--primary)" },
} as const;

function ToastItemUI({
  toast,
  index,
}: {
  toast: ToastItem;
  index: number;
}) {
  useEffect(() => {
    const timer = window.setTimeout(() => dismissToast(toast.id), toast.duration);
    return () => window.clearTimeout(timer);
  }, [toast.id, toast.duration]);

  const { Icon, tint } = TOAST_ICON[toast.type];

  return (
    <motion.div
      layout="position"
      initial={{ opacity: 0, y: -48, scale: 0.9 }}
      animate={{
        opacity: index === 2 ? 0 : 1,
        y: index * 12,
        scale: 1 - index * 0.05,
        zIndex: 100 - index,
      }}
      exit={{ opacity: 0, scale: 0.8, y: -48 }}
      transition={{
        layout: {
          type: "spring",
          stiffness: 500,
          damping: 40,
        },
        type: "spring",
        stiffness: 400,
        damping: 25,
        mass: 1,
      }}
      className="absolute left-0 right-0 pointer-events-auto"
    >
      <div className="starpay-toast">
        <span
          className="starpay-toast__icon"
          style={{
            backgroundColor: `color-mix(in srgb, ${tint} 16%, var(--surface-elevated))`,
            color: tint,
          }}
          aria-hidden
        >
          <Icon size={18} weight="bold" />
        </span>
        <span className="starpay-toast__message">{toast.message}</span>
      </div>
    </motion.div>
  );
}

export function AppToaster() {
  const [toasts, setToasts] = useState<ToastItem[]>([]);
  const [mounted, setMounted] = useState(false);

  useEffect(() => {
    setMounted(true);
    setToasts(getActiveToasts());
    return subscribeToast(() => setToasts(getActiveToasts()));
  }, []);

  if (!mounted) return null;

  return createPortal(
    <div className="starpay-toast-viewport" aria-live="polite" aria-atomic="true">
      <div className="starpay-toast-stack">
        <AnimatePresence mode="popLayout">
          {toasts.slice(0, 3).map((toast, index) => (
            <ToastItemUI key={toast.id} toast={toast} index={index} />
          ))}
        </AnimatePresence>
      </div>
    </div>,
    document.body,
  );
}
