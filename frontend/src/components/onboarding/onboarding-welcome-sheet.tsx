"use client";

import { X } from "@phosphor-icons/react";
import { AnimatePresence, motion } from "framer-motion";
import { useEffect } from "react";
import { createPortal } from "react-dom";

import { useAuth } from "@/components/auth-provider";
import { Button } from "@/components/ui/button";
import { useBodyScrollLock } from "@/lib/hooks/use-body-scroll-lock";
import { dictionaries } from "@/lib/i18n";
import { claimOverlay, releaseOverlay } from "@/lib/overlay-store";
import { OVERLAY_Z } from "@/lib/overlay-z-index";

const OVERLAY_ID = "onboarding-welcome";

type OnboardingWelcomeSheetProps = {
  open: boolean;
  onBegin: () => void;
  onSkip: () => void;
};

export function OnboardingWelcomeSheet({ open, onBegin, onSkip }: OnboardingWelcomeSheetProps) {
  const { locale } = useAuth();
  const t = dictionaries[locale];

  useBodyScrollLock(open);

  useEffect(() => {
    if (!open) {
      releaseOverlay(OVERLAY_ID);
      return;
    }
    claimOverlay(OVERLAY_ID, { hideNav: false });
    return () => releaseOverlay(OVERLAY_ID);
  }, [open]);

  if (typeof document === "undefined") return null;

  return createPortal(
    <AnimatePresence>
      {open ? (
        <div
          className="starpay-overlay-root fixed inset-0 flex items-center justify-center px-6"
          style={{ zIndex: OVERLAY_Z.onboardingWelcome }}
        >
          <motion.button
            type="button"
            aria-label={t.close}
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            exit={{ opacity: 0 }}
            transition={{ duration: 0.35, ease: "easeOut" }}
            className="absolute inset-0 cursor-default bg-background/75 backdrop-blur-[2px]"
            onClick={onSkip}
          />
          <motion.div
            initial={{ opacity: 0, y: 16, scale: 0.97 }}
            animate={{ opacity: 1, y: 0, scale: 1 }}
            exit={{ opacity: 0, y: 12, scale: 0.98 }}
            transition={{ duration: 0.42, ease: [0.32, 0.72, 0, 1] }}
            className="relative w-full max-w-[20rem] rounded-[16px] border border-border-subtle bg-surface px-6 pb-7 pt-8 shadow-lg"
            role="dialog"
            aria-modal="true"
            aria-label={t.onboardingWelcomeTitle}
          >
            <button
              type="button"
              onClick={onSkip}
              className="absolute right-3 top-3 flex h-10 w-10 items-center justify-center rounded-full text-muted-foreground transition hover:text-foreground"
              aria-label={t.close}
            >
              <X className="h-5 w-5" weight="bold" />
            </button>

            <div className="flex flex-col items-stretch">
              <p className="px-1 text-center text-lg font-semibold leading-snug text-foreground">
                {t.onboardingWelcomeTitle}
              </p>
              <p className="mt-4 px-1 text-center text-[13px] leading-relaxed text-muted-foreground">
                {t.onboardingWelcomeBody}
              </p>
              <Button type="button" className="mt-7 w-full" onClick={onBegin}>
                {t.onboardingWelcomeBegin}
              </Button>
              <button
                type="button"
                onClick={onSkip}
                className="mt-4 w-full py-1 text-center text-[13px] font-medium text-muted-foreground transition hover:text-foreground"
              >
                {t.onboardingSkip}
              </button>
            </div>
          </motion.div>
        </div>
      ) : null}
    </AnimatePresence>,
    document.body,
  );
}
