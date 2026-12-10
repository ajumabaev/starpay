"use client";

/**
 * Toast UI — framer-motion stack.
 * Mobile / Mini App: drop from top, older below, exit up.
 * Desktop browser: rise from bottom, older above, exit down.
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
import { cn } from "@/lib/cn";
import { useBrowserDesktopShell } from "@/lib/hooks/use-browser-desktop-shell";
const TOAST_ICON = {
  success: { Icon: CheckCircle, tint: "var(--ping-good)" },
  error: { Icon: XCircle, tint: "var(--destructive)" },
  warning: { Icon: Warning, tint: "var(--ping-warn)" },
  info: { Icon: Info, tint: "var(--primary)" },
} as const;

const SWIPE_OFFSET = 72;
const SWIPE_VELOCITY = 620;

function ToastItemUI({
  toast,
  index,
  anchorBottom,
}: {
  toast: ToastItem;
  index: number;
  anchorBottom: boolean;
}) {
  const enterY = anchorBottom ? 48 : -48;
  const stackY = anchorBottom ? -index * 12 : index * 12;
  useEffect(() => {
    const timer = window.setTimeout(() => dismissToast(toast.id), toast.duration);
    return () => window.clearTimeout(timer);
  }, [toast.id, toast.duration]);

  const { Icon, tint } = TOAST_ICON[toast.type];

  return (
    <motion.div
      layout="position"
      drag
      dragListener={index === 0}
      dragDirectionLock
      dragConstraints={{ left: 0, right: 0, top: 0, bottom: 0 }}
      dragElastic={
        anchorBottom
          ? { left: 0.28, right: 0.28, top: 0.04, bottom: 0.28 }
          : { left: 0.28, right: 0.28, top: 0.24, bottom: 0.04 }
      }
      dragMomentum={false}
      dragSnapToOrigin
      dragTransition={{
        bounceStiffness: 720,
        bounceDamping: 42,
      }}
      whileDrag={{
        scale: 0.985,
        cursor: "grabbing",
      }}
      onDragEnd={(_event, info) => {
        const { offset, velocity } = info;
        const swipeLeft = offset.x < -SWIPE_OFFSET || velocity.x < -SWIPE_VELOCITY;
        const swipeRight = offset.x > SWIPE_OFFSET || velocity.x > SWIPE_VELOCITY;
        const swipeUp = offset.y < -SWIPE_OFFSET || velocity.y < -SWIPE_VELOCITY;
        const swipeDown = offset.y > SWIPE_OFFSET || velocity.y > SWIPE_VELOCITY;
        if (swipeLeft || swipeRight || (anchorBottom ? swipeDown : swipeUp)) {
          dismissToast(toast.id);
        }
      }}
      initial={{ opacity: 0, y: enterY, scale: 0.9 }}
      animate={{
        opacity: index === 2 ? 0 : 1,
        y: stackY,
        scale: 1 - index * 0.05,
        zIndex: 100 - index,
      }}
      exit={{ opacity: 0, scale: 0.8, y: enterY }}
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
      className={cn(
        "absolute left-0 right-0 touch-pan-x pointer-events-auto",
        anchorBottom ? "bottom-0 top-auto" : "top-0",
      )}
      style={{ cursor: index === 0 ? "grab" : undefined }}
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
        <span className="starpay-toast__message">
          {toast.content ?? toast.message}
        </span>
      </div>
    </motion.div>
  );
}

export function AppToaster() {
  const [toasts, setToasts] = useState<ToastItem[]>([]);
  const [mounted, setMounted] = useState(false);
  const desktopBrowser = useBrowserDesktopShell();

  useEffect(() => {
    setMounted(true);
    setToasts(getActiveToasts());
    return subscribeToast(() => setToasts(getActiveToasts()));
  }, []);

  if (!mounted) return null;

  const portalRoot =
    typeof document !== "undefined"
      ? document.getElementById("starpay-toast-root") ?? document.body
      : null;
  if (!portalRoot) return null;

  return createPortal(
    <div
      className={cn(
        "starpay-toast-viewport",
        desktopBrowser && "starpay-toast-viewport--desktop-browser",
      )}
      aria-live="polite"
      aria-atomic="true"
    >
      <div className="starpay-toast-stack">
        <AnimatePresence mode="popLayout">
          {toasts.slice(0, 3).map((toast, index) => (
            <ToastItemUI
              key={toast.id}
              toast={toast}
              index={index}
              anchorBottom={desktopBrowser}
            />
          ))}
        </AnimatePresence>
      </div>
    </div>,
    portalRoot,
  );
}
