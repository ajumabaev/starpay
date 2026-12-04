"use client";

import { useEffect, useId, type CSSProperties, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { AnimatePresence, motion } from "framer-motion";
import { CaretLeft, X } from "@phosphor-icons/react";

import { useAuth } from "@/components/auth-provider";
import { cn } from "@/lib/cn";
import { useBodyScrollLock } from "@/lib/hooks/use-body-scroll-lock";
import { useBrowserDesktopShell } from "@/lib/hooks/use-browser-desktop-shell";
import { useDismissWhenOverlayDisplaced } from "@/lib/hooks/use-dismiss-when-overlay-displaced";
import { OVERLAY_Z } from "@/lib/overlay-z-index";
import { claimOverlay, releaseOverlay } from "@/lib/overlay-store";
import { dictionaries } from "@/lib/i18n";

type ActionSheetProps = {
  open: boolean;
  onClose: () => void;
  title?: string;
  children: ReactNode;
  className?: string;
  /**
   * Panel max-height. Prefer % of the viewport so the sheet never fully covers
   * the device (e.g. "72%"). Falls back to the default capped height.
   */
  maxHeight?: string;
  /**
   * Stretch the panel to `maxHeight` (or `height`) even when content is short,
   * so the scroll viewport stays stable.
   */
  fill?: boolean;
  /** Explicit height when `fill` is true. Defaults to `maxHeight`. */
  height?: string;
  /**
   * When false, the body wrapper does not scroll — children own scrolling
   * (useful for sticky footers inside the sheet). Default true.
   */
  bodyScroll?: boolean;
  bodyClassName?: string;
  /** Hide the title bar; keep a floating close button (title still used for aria-label). */
  headerless?: boolean;
  /** Title alignment in the standard header. Default center. */
  titleAlign?: "center" | "left";
  /** Optional back control on the left of the header (confirm / multi-step sheets). */
  onBack?: () => void;
  /** Panel slide-in duration (seconds). Default 0.24. */
  panelDuration?: number;
  /** Backdrop fade duration (seconds). Default 0.2. */
  backdropDuration?: number;
  /** When false, backdrop tap, Escape, and close button are disabled. */
  dismissible?: boolean;
};

export function ActionSheet({
  open,
  onClose,
  title,
  children,
  className,
  maxHeight,
  fill = false,
  height,
  bodyScroll = true,
  bodyClassName,
  headerless = false,
  titleAlign = "center",
  onBack,
  panelDuration = 0.24,
  backdropDuration = 0.2,
  dismissible = true,
}: ActionSheetProps) {
  const { locale } = useAuth();
  const t = dictionaries[locale];
  const overlayId = useId();
  const desktopModal = useBrowserDesktopShell();
  useBodyScrollLock(open);
  useDismissWhenOverlayDisplaced(open, overlayId, onClose);

  useEffect(() => {
    if (!open) {
      releaseOverlay(overlayId);
      return;
    }
    claimOverlay(overlayId);
    return () => releaseOverlay(overlayId);
  }, [open, overlayId]);

  useEffect(() => {
    if (!open || !dismissible) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [dismissible, open, onClose]);

  if (typeof document === "undefined") return null;

  const panelStyle: CSSProperties = {};
  if (maxHeight) panelStyle.maxHeight = maxHeight;
  if (fill) panelStyle.height = height || maxHeight || (desktopModal ? "min(82dvh, 40rem)" : "78%");
  else if (height) panelStyle.height = height;

  if (desktopModal && !maxHeight && !fill) {
    panelStyle.maxHeight = "min(82dvh, 40rem)";
  }

  const leftControl = onBack ? (
    <button
      type="button"
      onClick={onBack}
      className="flex h-10 w-10 shrink-0 items-center justify-center rounded-full text-muted-foreground transition hover:text-foreground"
      aria-label={t.back}
    >
      <CaretLeft className="h-5 w-5" weight="bold" />
    </button>
  ) : titleAlign === "center" ? (
    <div className="w-10 shrink-0" aria-hidden />
  ) : null;

  const header = headerless ? (
    dismissible ? (
      <button
        type="button"
        onClick={onClose}
        className={cn(
          "absolute right-4 z-10 flex h-10 w-10 items-center justify-center rounded-full text-muted-foreground transition hover:text-foreground",
          desktopModal ? "top-4" : "top-5",
        )}
        aria-label={t.close}
      >
        <X className="h-5 w-5" weight="bold" />
      </button>
    ) : null
  ) : (
    <div
      className={cn(
        "mb-3 flex shrink-0 items-center justify-between gap-3 border-b border-border-subtle pb-2.5",
        titleAlign === "left" && !onBack && "px-1",
      )}
    >
      {leftControl}
      <div
        className={cn(
          "flex min-w-0 flex-1 flex-col gap-1 pt-1",
          titleAlign === "center" || onBack ? "items-center" : "items-start",
        )}
      >
        {title ? (
          <h3
            className={cn(
              "text-base font-semibold text-foreground",
              titleAlign === "center" || onBack ? "px-1.5 text-center" : "text-left",
            )}
          >
            {title}
          </h3>
        ) : null}
      </div>
      {dismissible ? (
        <button
          type="button"
          onClick={onClose}
          className="flex h-10 w-10 shrink-0 items-center justify-center rounded-full text-muted-foreground transition hover:text-foreground"
          aria-label={t.close}
        >
          <X className="h-5 w-5" weight="bold" />
        </button>
      ) : (
        <div className="w-10 shrink-0" aria-hidden />
      )}
    </div>
  );

  const body = (
    <div
      className={cn(
        "min-h-0 flex-1",
        bodyScroll &&
          "overflow-y-auto overscroll-contain [-webkit-overflow-scrolling:touch]",
        !bodyScroll && "flex flex-col overflow-hidden",
        bodyClassName,
      )}
    >
      {children}
    </div>
  );

  const modalDuration = 0.28;

  return createPortal(
    <AnimatePresence>
      {open ? (
        <div
          className="starpay-overlay-root fixed inset-0"
          style={{ zIndex: OVERLAY_Z.sheet }}
        >
          <motion.button
            type="button"
            aria-label={t.close}
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            exit={{ opacity: 0 }}
            transition={{
              duration: desktopModal ? modalDuration : backdropDuration,
              ease: "easeOut",
            }}
            className="absolute inset-0 cursor-default bg-background/70 backdrop-blur-[2px]"
            onClick={dismissible ? onClose : undefined}
          />

          <div
            className={cn(
              "pointer-events-none absolute inset-0 flex justify-center",
              desktopModal ? "items-center p-6 lg:p-8" : "items-end",
            )}
          >
            <motion.div
              initial={
                desktopModal
                  ? { opacity: 0, scale: 0.96, y: 10 }
                  : { y: "100%" }
              }
              animate={desktopModal ? { opacity: 1, scale: 1, y: 0 } : { y: 0 }}
              exit={
                desktopModal
                  ? { opacity: 0, scale: 0.98, y: 8 }
                  : { y: "100%" }
              }
              transition={{
                duration: desktopModal ? modalDuration : panelDuration,
                ease: desktopModal ? [0.16, 1, 0.3, 1] : [0.32, 0.72, 0, 1],
              }}
              style={panelStyle}
              className={cn(
                "pointer-events-auto relative flex transform-gpu flex-col will-change-transform",
                desktopModal
                  ? "w-full max-w-lg rounded-[18px] border border-border-subtle bg-surface px-4 pb-6 shadow-[var(--float-panel-shadow)]"
                  : cn(
                      "w-full max-w-[var(--app-shell-max-width)]",
                      !maxHeight && !fill && "max-h-[min(88dvh,720px)]",
                      "rounded-t-[12px] bg-surface px-4 pb-8",
                    ),
                headerless ? (desktopModal ? "pt-7" : "pt-7") : "pt-3",
                className,
              )}
              role="dialog"
              aria-modal="true"
              aria-label={title}
              data-overlay-scroll
            >
              {header}
              {body}
            </motion.div>
          </div>
        </div>
      ) : null}
    </AnimatePresence>,
    document.body,
  );
}