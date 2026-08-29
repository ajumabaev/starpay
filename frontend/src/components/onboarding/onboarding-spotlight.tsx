"use client";

import { CaretLeft, CaretRight, X } from "@phosphor-icons/react";
import { AnimatePresence, motion } from "framer-motion";
import { useCallback, useEffect, useId, useLayoutEffect, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";

import { useAuth } from "@/components/auth-provider";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/cn";
import { dictionaries } from "@/lib/i18n";
import { useBodyScrollLock } from "@/lib/hooks/use-body-scroll-lock";
import type { OnboardingRect, OnboardingStepDef } from "@/lib/onboarding/types";
import { ONBOARDING_DEFAULT_FOCUS_SCALE } from "@/lib/onboarding/types";
import { fitTooltipInViewport, estimateTooltipLayout, VIEWPORT_MARGIN, type TooltipLayout } from "@/lib/onboarding/tooltip-layout";
import {
  boostFocusedOpacityChain,
  boostFocusedStacking,
  boostOnboardingSheetHost,
  applyOnboardingSheetHostBoost,
  clampRectToViewport,
  ONBOARDING_VIEWPORT_INSET,
  ONBOARDING_FOCUS_Z,
  resolveSafeFocusTransform,
  restoreFocusedOpacityChain,
  restoreFocusedStacking,
} from "@/lib/onboarding/focus-layout";
import { getPageOnboardingReady } from "@/lib/onboarding/page-ready";
import { isOnboardingTargetReady } from "@/lib/onboarding/target-ready";
import { resolveWaitTimeoutMs, waitForTarget } from "@/lib/onboarding/wait-for-target";
import { OVERLAY_Z } from "@/lib/overlay-z-index";
import { claimOverlay, releaseOverlay } from "@/lib/overlay-store";

const OVERLAY_ID = "onboarding-spotlight";
const SCRIM_Z = OVERLAY_Z.onboardingScrim;
const TOOLTIP_Z = OVERLAY_Z.onboardingTooltip;

function readRadius(el: Element, width: number, height: number, fallback: number): number {
  const style = window.getComputedStyle(el);
  const raw = style.borderRadius.trim();
  const cap = Math.min(width, height) / 2;
  if (!raw || cap <= 0) return fallback;

  if (raw.includes("%")) {
    const pct = parseFloat(raw);
    if (Number.isFinite(pct)) return Math.min(cap, (Math.min(width, height) * pct) / 100);
  }

  const values = raw
    .split(/\s+/)
    .map((v) => parseFloat(v))
    .filter((n) => Number.isFinite(n) && n >= 0);
  if (!values.length) return Math.min(fallback, cap);

  const max = Math.max(...values);
  if (max >= 9999) return cap;
  return Math.min(max, cap);
}

function resolveCutoutRadius(width: number, height: number, radiusOverride?: number, el?: Element): number {
  const cap = Math.min(width, height) / 2;
  if (cap <= 0) return 0;
  if (radiusOverride != null && radiusOverride >= 999) return cap;
  if (radiusOverride != null && radiusOverride > 0) return Math.min(radiusOverride, cap);
  if (el) return readRadius(el, width, height, Math.min(12, cap));
  return Math.min(12, cap);
}

function measureTarget(el: Element, padding: number, radiusOverride?: number): OnboardingRect {
  const box = el.getBoundingClientRect();
  const pad = Math.max(0, padding);
  const width = box.width + pad * 2;
  const height = box.height + pad * 2;
  return clampRectToViewport({
    top: box.top - pad,
    left: box.left - pad,
    width,
    height,
    radius: resolveCutoutRadius(width, height, radiusOverride, el),
  });
}

function SpotlightBackdrop({ rect, maskId }: { rect: OnboardingRect; maskId: string }) {
  const vw = typeof window !== "undefined" ? window.innerWidth : 0;
  const vh = typeof window !== "undefined" ? window.innerHeight : 0;
  const r = Math.min(rect.radius, rect.width / 2, rect.height / 2);

  return (
    <>
      <svg
        className="pointer-events-none fixed inset-0 h-full w-full"
        style={{ zIndex: SCRIM_Z }}
        aria-hidden
      >
        <defs>
          <mask
            id={maskId}
            maskUnits="userSpaceOnUse"
            x="0"
            y="0"
            width={vw}
            height={vh}
          >
            <rect x="0" y="0" width={vw} height={vh} fill="white" />
            <rect
              x={rect.left}
              y={rect.top}
              width={rect.width}
              height={rect.height}
              rx={r}
              ry={r}
              fill="black"
            />
          </mask>
        </defs>
      </svg>

      {/* Dim + blur only outside the rounded cutout (ActionSheet-like). */}
      <div
        className="pointer-events-none fixed inset-0 bg-background/75 backdrop-blur-[2px]"
        style={{
          zIndex: SCRIM_Z,
          mask: `url(#${maskId})`,
          WebkitMask: `url(#${maskId})`,
        }}
      />

      {/* Primary ring — follows exact cutout shape */}
      <motion.div
        className="pointer-events-none fixed"
        style={{
          zIndex: SCRIM_Z + 1,
          top: rect.top,
          left: rect.left,
          width: rect.width,
          height: rect.height,
          borderRadius: r,
          boxShadow:
            "0 0 0 2px hsl(var(--primary)), 0 0 0 5px hsl(var(--primary) / 0.22), 0 12px 36px rgba(0, 0, 0, 0.4)",
        }}
        animate={{ opacity: [0.88, 1, 0.88] }}
        transition={{ duration: 2, repeat: Infinity, ease: "easeInOut" }}
        aria-hidden
      />
    </>
  );
}

type OnboardingSpotlightProps = {
  open: boolean;
  gentleEnter?: boolean;
  step: OnboardingStepDef | null;
  stepIndex: number;
  stepCount: number;
  onNext: () => void;
  onBack: () => void;
  onSkip: () => void;
  onClose: () => void;
  onTargetSkip: () => void;
};

export function OnboardingSpotlight({
  open,
  gentleEnter = false,
  step,
  stepIndex,
  stepCount,
  onNext,
  onBack,
  onSkip,
  onClose,
  onTargetSkip,
}: OnboardingSpotlightProps) {
  const { locale } = useAuth();
  const t = dictionaries[locale];
  const maskId = useId();
  const [rect, setRect] = useState<OnboardingRect | null>(null);
  const [targetState, setTargetState] = useState<"waiting" | "found" | "missing">("waiting");
  const [tooltipLayout, setTooltipLayout] = useState<TooltipLayout | null>(null);
  const [focusReady, setFocusReady] = useState(false);
  const tooltipRef = useRef<HTMLDivElement | null>(null);
  const focusedElRef = useRef<HTMLElement | null>(null);
  const stackBoostRef = useRef<ReturnType<typeof boostFocusedStacking>>([]);
  const sheetHostBoostRef = useRef<ReturnType<typeof boostOnboardingSheetHost>>([]);
  const opacityBoostRef = useRef<ReturnType<typeof boostFocusedOpacityChain>>([]);

  const missingTarget = targetState === "missing";
  const targetFound = targetState === "found";
  /** No orphan scrim — show layer only when the step UI (cutout or fallback) is ready. */
  const overlayShown =
    open && Boolean(step) && focusReady && (targetFound || missingTarget);

  useBodyScrollLock(overlayShown);

  useEffect(() => {
    if (!overlayShown) {
      releaseOverlay(OVERLAY_ID);
      return;
    }
    claimOverlay(OVERLAY_ID, { hideNav: false });
    return () => releaseOverlay(OVERLAY_ID);
  }, [overlayShown]);

  useEffect(() => () => releaseOverlay(OVERLAY_ID), []);

  const remeasure = useCallback(() => {
    if (!step) return;
    const el = document.querySelector(step.target);
    if (!el) {
      setRect(null);
      return;
    }
    setRect(measureTarget(el, step.padding ?? 8, step.radius));
  }, [step]);

  useEffect(() => {
    if (!open || !step || !focusReady) {
      setTargetState("waiting");
      setRect(null);
      return;
    }

    setTargetState("waiting");
    setRect(null);

    const pageState = getPageOnboardingReady();
    const timeoutMs =
      step.optional && pageState?.ready && pageState.emptyList
        ? 400
        : resolveWaitTimeoutMs(step);

    const cancelWait = waitForTarget(
      step.target,
      timeoutMs,
      () => setTargetState("found"),
      () => {
        if (step.optional) onTargetSkip();
        else setTargetState("missing");
      },
      (el) =>
        isOnboardingTargetReady(el, { requireInteractive: step.requireInteractive }),
    );

    return cancelWait;
  }, [focusReady, onTargetSkip, open, step]);

  useEffect(() => {
    if (!open) {
      setFocusReady(false);
      return;
    }
    if (!gentleEnter) {
      setFocusReady(true);
      return;
    }
    setFocusReady(false);
    const timer = window.setTimeout(() => setFocusReady(true), 360);
    return () => window.clearTimeout(timer);
  }, [gentleEnter, open]);

  useLayoutEffect(() => {
    const restoreStack = () => {
      restoreFocusedStacking(stackBoostRef.current);
      stackBoostRef.current = [];
      restoreFocusedStacking(sheetHostBoostRef.current);
      sheetHostBoostRef.current = [];
      restoreFocusedOpacityChain(opacityBoostRef.current);
      opacityBoostRef.current = [];
    };

    if (!open || !step || !targetFound || !focusReady) {
      if (focusedElRef.current) {
        const el = focusedElRef.current;
        el.style.transform = el.dataset.onboardingPrevTransform ?? "";
        el.style.transition = el.dataset.onboardingPrevTransition ?? "";
        el.style.transformOrigin = el.dataset.onboardingPrevTransformOrigin ?? "";
        el.style.willChange = el.dataset.onboardingPrevWillChange ?? "";
        el.style.zIndex = el.dataset.onboardingPrevZIndex ?? "";
        delete el.dataset.onboardingFocused;
        delete el.dataset.onboardingPrevTransform;
        delete el.dataset.onboardingPrevTransition;
        delete el.dataset.onboardingPrevTransformOrigin;
        delete el.dataset.onboardingPrevWillChange;
        delete el.dataset.onboardingPrevZIndex;
        focusedElRef.current = null;
      }
      restoreStack();
      if (!targetFound) setRect(null);
      return;
    }

    const el = document.querySelector(step.target) as HTMLElement | null;
    if (!el) return;

    focusedElRef.current = el;
    sheetHostBoostRef.current = boostOnboardingSheetHost(el);
    applyOnboardingSheetHostBoost(sheetHostBoostRef.current);
    stackBoostRef.current = boostFocusedStacking(el);
    opacityBoostRef.current = boostFocusedOpacityChain(el);
    el.dataset.onboardingPrevTransform = el.style.transform;
    el.dataset.onboardingPrevTransition = el.style.transition;
    el.dataset.onboardingPrevTransformOrigin = el.style.transformOrigin;
    el.dataset.onboardingPrevWillChange = el.style.willChange;
    el.dataset.onboardingPrevZIndex = el.style.zIndex;

    const desiredScale = step.focusScale ?? ONBOARDING_DEFAULT_FOCUS_SCALE;
    const focus = resolveSafeFocusTransform(el, desiredScale, ONBOARDING_VIEWPORT_INSET);

    el.dataset.onboardingFocused = "true";
    el.style.transition = "transform 0.32s cubic-bezier(0.32, 0.72, 0, 1)";
    el.style.transformOrigin = `${focus.originX} ${focus.originY}`;
    el.style.willChange = "transform";
    el.style.zIndex = String(ONBOARDING_FOCUS_Z);
    el.style.transform = focus.scale <= 1 ? "" : `scale(${focus.scale})`;

    remeasure();
    const raf = window.requestAnimationFrame(() => remeasure());

    const ro = new ResizeObserver(() => remeasure());
    ro.observe(el);
    window.addEventListener("resize", remeasure);
    window.addEventListener("scroll", remeasure, true);

    return () => {
      window.cancelAnimationFrame(raf);
      ro.disconnect();
      window.removeEventListener("resize", remeasure);
      window.removeEventListener("scroll", remeasure, true);
      restoreStack();
      if (focusedElRef.current === el) {
        el.style.transform = el.dataset.onboardingPrevTransform ?? "";
        el.style.transition = el.dataset.onboardingPrevTransition ?? "";
        el.style.transformOrigin = el.dataset.onboardingPrevTransformOrigin ?? "";
        el.style.willChange = el.dataset.onboardingPrevWillChange ?? "";
        el.style.zIndex = el.dataset.onboardingPrevZIndex ?? "";
        delete el.dataset.onboardingFocused;
        delete el.dataset.onboardingPrevTransform;
        delete el.dataset.onboardingPrevTransition;
        delete el.dataset.onboardingPrevTransformOrigin;
        delete el.dataset.onboardingPrevWillChange;
        delete el.dataset.onboardingPrevZIndex;
        focusedElRef.current = null;
      }
    };
  }, [focusReady, open, remeasure, step, targetFound]);

  useEffect(() => {
    if (!open || !step) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") onSkip();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, onSkip, step]);

  /** Safety net if target polling stalls — never leave the tour hanging silently. */
  useEffect(() => {
    if (!open || !step || !focusReady || targetState !== "waiting") return;
    const maxMs = resolveWaitTimeoutMs(step) + 1_500;
    const timer = window.setTimeout(() => {
      if (step.optional) onTargetSkip();
      else setTargetState("missing");
    }, maxMs);
    return () => window.clearTimeout(timer);
  }, [focusReady, onTargetSkip, open, step, targetState]);

  const title = step ? (t[step.titleKey] ?? step.titleKey) : "";
  const body = step ? (t[step.bodyKey] ?? step.bodyKey) : "";
  const isFirst = stepIndex <= 0;
  const isLast = stepIndex >= stepCount - 1;

  const resolvedTooltipLayout = useMemo(() => {
    if (tooltipLayout) return tooltipLayout;
    if (!rect) return null;
    return estimateTooltipLayout(rect, step?.placement);
  }, [rect, step?.placement, tooltipLayout]);

  useLayoutEffect(() => {
    if (!open || !rect || !tooltipRef.current) {
      setTooltipLayout(null);
      return;
    }
    const measure = () => {
      const el = tooltipRef.current;
      if (!el || !rect) return;
      const box = el.getBoundingClientRect();
      setTooltipLayout(
        fitTooltipInViewport(rect, box.width, box.height, step?.placement),
      );
    };
    measure();
    const ro = new ResizeObserver(measure);
    ro.observe(tooltipRef.current);
    window.addEventListener("resize", measure);
    return () => {
      ro.disconnect();
      window.removeEventListener("resize", measure);
    };
  }, [open, rect, step?.placement, title, body, stepIndex, stepCount]);

  if (typeof document === "undefined" || !open || !step || !overlayShown) return null;

  const scrimLayer =
    rect && focusReady && targetFound ? (
      <SpotlightBackdrop rect={rect} maskId={maskId} />
    ) : (
      <div
        className="pointer-events-none fixed inset-0 bg-background/75 backdrop-blur-[2px]"
        style={{ zIndex: SCRIM_Z }}
      />
    );

  const tooltipLayer =
    rect && focusReady && targetFound ? (
      <motion.div
        ref={tooltipRef}
        initial={{ opacity: 0, y: 8 }}
        animate={{ opacity: resolvedTooltipLayout ? 1 : 0, y: resolvedTooltipLayout ? 0 : 8 }}
        exit={{ opacity: 0, y: 8 }}
        transition={{ duration: gentleEnter ? 0.38 : 0.22, ease: "easeOut" }}
        style={{
          position: "fixed",
          top: resolvedTooltipLayout?.top ?? VIEWPORT_MARGIN,
          left: resolvedTooltipLayout?.left ?? VIEWPORT_MARGIN,
          width: resolvedTooltipLayout?.width ?? "min(20rem, calc(100vw - 2rem))",
          zIndex: TOOLTIP_Z,
        }}
        className={cn(
          "pointer-events-auto rounded-[14px] border border-border-subtle bg-surface p-4 shadow-lg",
        )}
      >
        <div className="mb-3 flex items-start justify-between gap-2">
          <div className="min-w-0 flex-1">
            <p className="text-sm font-semibold text-foreground">{title}</p>
            <p className="mt-1 text-[13px] leading-relaxed text-muted-foreground">{body}</p>
          </div>
          <button
            type="button"
            onClick={onSkip}
            className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full text-muted-foreground transition hover:text-foreground"
            aria-label={t.onboardingSkip}
          >
            <X className="h-4 w-4" weight="bold" />
          </button>
        </div>
        <div className="flex items-center justify-between gap-2">
          <span className="text-[11px] tabular-nums text-muted-foreground">
            {stepIndex + 1} / {stepCount}
          </span>
          <div className="flex shrink-0 items-center gap-2">
            {!isFirst ? (
              <Button type="button" variant="ghost" size="sm" onClick={onBack}>
                <CaretLeft className="h-4 w-4" weight="bold" aria-hidden />
                {t.back}
              </Button>
            ) : null}
            <Button type="button" size="sm" onClick={isLast ? onClose : onNext}>
              {isLast ? t.onboardingDone : t.onboardingNext}
              {!isLast ? (
                <CaretRight className="h-4 w-4" weight="bold" aria-hidden />
              ) : null}
            </Button>
          </div>
        </div>
      </motion.div>
    ) : missingTarget ? (
      <div
        className="pointer-events-auto fixed inset-x-4 bottom-8 rounded-[14px] border border-border-subtle bg-surface p-4 shadow-lg"
        style={{ zIndex: TOOLTIP_Z }}
      >
        <p className="text-sm text-muted-foreground">{t.onboardingTargetMissing}</p>
        <Button type="button" className="mt-3 w-full" onClick={onNext}>
          {t.onboardingNext}
        </Button>
      </div>
    ) : null;

  return (
    <>
      {createPortal(
        <AnimatePresence mode="wait">
          {overlayShown ? (
            <motion.div
              key="onboarding-scrim"
              initial={{ opacity: 0 }}
              animate={{ opacity: 1 }}
              exit={{ opacity: 0 }}
              transition={{
                duration: gentleEnter ? 0.48 : 0.22,
                ease: "easeOut",
              }}
              className="starpay-onboarding-scrim pointer-events-none fixed inset-0"
              style={{ zIndex: SCRIM_Z }}
            >
              {scrimLayer}
            </motion.div>
          ) : null}
        </AnimatePresence>,
        document.body,
      )}
      {createPortal(
        <AnimatePresence mode="wait">
          {overlayShown && tooltipLayer ? (
            <motion.div
              key="onboarding-tooltip"
              initial={{ opacity: 0 }}
              animate={{ opacity: 1 }}
              exit={{ opacity: 0 }}
              className="starpay-onboarding-tooltip pointer-events-none fixed inset-0"
              style={{ zIndex: TOOLTIP_Z }}
            >
              {tooltipLayer}
            </motion.div>
          ) : null}
        </AnimatePresence>,
        document.body,
      )}
    </>
  );
}
