"use client";

import { useEffect, useId } from "react";
import { createPortal } from "react-dom";

import { Button } from "@/components/ui/button";
import { useAuth } from "@/components/auth-provider";
import { cn } from "@/lib/cn";
import { useBodyScrollLock } from "@/lib/hooks/use-body-scroll-lock";
import { useDismissWhenOverlayDisplaced } from "@/lib/hooks/use-dismiss-when-overlay-displaced";
import { useOverlayPresence } from "@/lib/hooks/use-overlay-presence";
import { claimOverlay, releaseOverlay } from "@/lib/overlay-store";
import { OVERLAY_Z } from "@/lib/overlay-z-index";
import { dictionaries } from "@/lib/i18n";

interface ConfirmModalProps {
  open: boolean;
  onClose: () => void;
  /** Only the body copy changes per use-case. */
  description: string;
  onConfirm: () => void;
  loading?: boolean;
  confirmVariant?: "primary" | "ghost";
}

export function ConfirmModal({
  open,
  onClose,
  description,
  onConfirm,
  loading = false,
  confirmVariant = "primary",
}: ConfirmModalProps) {
  const { locale } = useAuth();
  const t = dictionaries[locale];
  const overlayId = useId();
  const { mounted, visible, durationMs } = useOverlayPresence(open);
  useBodyScrollLock(mounted);
  useDismissWhenOverlayDisplaced(open, overlayId, onClose);

  // Register as the exclusive overlay so other sheets/modals step aside.
  useEffect(() => {
    if (!open) {
      releaseOverlay(overlayId);
      return;
    }
    claimOverlay(overlayId);
    return () => releaseOverlay(overlayId);
  }, [open, overlayId]);

  useEffect(() => {
    if (!open) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, onClose]);

  if (!mounted || typeof document === "undefined") return null;

  return createPortal(
    <div
      className="starpay-overlay-root fixed inset-0 flex items-center justify-center p-4"
      style={{ zIndex: OVERLAY_Z.sheet }}
      role="dialog"
      aria-modal
      aria-labelledby="confirm-modal-title"
    >
      <button
        type="button"
        className={cn(
          "absolute inset-0 cursor-default bg-background/70 backdrop-blur-[2px] transition-opacity ease-out",
          visible ? "opacity-100" : "opacity-0",
        )}
        style={{ transitionDuration: `${durationMs}ms` }}
        aria-label={t.close}
        onClick={onClose}
      />
      <div
        data-overlay-scroll
        className={cn(
          "relative z-10 w-full max-w-[22rem] overflow-hidden rounded-[18px] bg-surface",
          "border border-border-subtle",
          "transition-[opacity,transform] ease-out",
          visible ? "translate-y-0 scale-100 opacity-100" : "translate-y-3 scale-[0.98] opacity-0",
        )}
        style={{ transitionDuration: `${durationMs}ms` }}
      >
        <div className="flex items-center justify-center gap-3 bg-surface-elevated p-4 pt-5">
          <h2
            id="confirm-modal-title"
            className="text-sm font-bold tracking-tight text-foreground"
          >
            {t.confirmTitle}
          </h2>
        </div>

        <div className="px-4 pb-4 pt-5">
          <p className="text-center text-xs leading-relaxed text-muted-foreground">{description}</p>
        </div>

        <div className="flex gap-2 px-3 py-3">
          <Button className="flex-1" variant="ghost" disabled={loading} onClick={onClose}>
            {t.close}
          </Button>
          <Button
            className="flex-1"
            variant={confirmVariant}
            loading={loading}
            onClick={() => void onConfirm()}
          >
            {t.confirm}
          </Button>
        </div>
      </div>
    </div>,
    document.body,
  );
}
