"use client";

import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState, useSyncExternalStore } from "react";
import { usePathname } from "next/navigation";

import { useAuth } from "@/components/auth-provider";
import { OnboardingSpotlight } from "@/components/onboarding/onboarding-spotlight";
import { OnboardingWelcomeSheet } from "@/components/onboarding/onboarding-welcome-sheet";
import {
  notifyOnboardingPageComplete,
  subscribeOnboardingFlowCancel,
  subscribeOnboardingFlowRequest,
} from "@/lib/onboarding/deferred";
import {
  flowPlannedElementIds,
  isOnboardingFlowComplete,
  isPageOnboardingComplete,
  ONBOARDING_FLOWS,
  resolveFlowSteps,
} from "@/lib/onboarding/registry";
import { flowMatchesPath, isDeferredOnboardingFlow, resolveOnboardingRouteBinding } from "@/lib/onboarding/routes";
import {
  getPageOnboardingReady,
  subscribePageOnboardingReady,
} from "@/lib/onboarding/page-ready";
import { writeOnboardingCache } from "@/lib/onboarding/cache";
import { queueOnboardingSync } from "@/lib/onboarding/sync";
import { setOnboardingSessionActive } from "@/lib/onboarding/session";
import type { OnboardingStepDef } from "@/lib/onboarding/types";
import { stripLocale } from "@/lib/i18n/locale";
import { isOnboardingOverlayId } from "@/lib/onboarding/overlay-ids";
import { getActiveOverlayId, releaseOverlay } from "@/lib/overlay-store";

const HOME_FLOW_ID = "/";
const WELCOME_OPEN_DELAY_MS = 520;
const TOUR_START_DELAY_MS = 460;
const OTHER_PAGE_TOUR_DELAY_MS = 680;

type ActiveFlow = {
  flowId: string;
  steps: OnboardingStepDef[];
};

function usePageReady() {
  return useSyncExternalStore(subscribePageOnboardingReady, getPageOnboardingReady, () => null);
}

function isOnboardingOverlay(id: string | null) {
  return isOnboardingOverlayId(id);
}

export function OnboardingProvider() {
  const pathname = stripLocale(usePathname() || "/");
  const { user, updateMe } = useAuth();
  const pageReady = usePageReady();

  const pagesVisited = useMemo(
    () => new Set(user?.onboarding_pages_visited ?? []),
    [user?.onboarding_pages_visited],
  );
  const seenElements = useMemo(
    () => new Set(user?.onboarding_elements_seen ?? []),
    [user?.onboarding_elements_seen],
  );

  const [active, setActive] = useState<ActiveFlow | null>(null);
  const [stepIndex, setStepIndex] = useState(0);
  const [welcomeOpen, setWelcomeOpen] = useState(false);
  const [gentleEnter, setGentleEnter] = useState(false);
  const [pendingFlowId, setPendingFlowId] = useState<string | null>(null);
  const [deferredRequestTick, setDeferredRequestTick] = useState(0);
  const startedFlowRef = useRef<string | null>(null);
  const pendingStartFlowRef = useRef<string | null>(null);
  const pendingDeferredRef = useRef<string | null>(null);
  const startTimerRef = useRef<number | null>(null);

  const clearStartTimer = useCallback(() => {
    if (startTimerRef.current != null) {
      window.clearTimeout(startTimerRef.current);
      startTimerRef.current = null;
    }
    pendingStartFlowRef.current = null;
    setPendingFlowId(null);
  }, []);

  const abortFlow = useCallback(() => {
    setActive(null);
    setStepIndex(0);
    setGentleEnter(false);
    clearStartTimer();
    releaseOverlay("onboarding-spotlight");
  }, [clearStartTimer]);

  const mergeProgress = useCallback(
    (partial: { pages?: string[]; elements?: string[] }) => {
      if (!user) return;
      const nextPages = [...(user.onboarding_pages_visited ?? [])];
      const nextElements = [...(user.onboarding_elements_seen ?? [])];
      let changed = false;
      for (const p of partial.pages ?? []) {
        if (p && !nextPages.includes(p)) {
          nextPages.push(p);
          changed = true;
        }
      }
      for (const e of partial.elements ?? []) {
        if (e && !nextElements.includes(e)) {
          nextElements.push(e);
          changed = true;
        }
      }
      writeOnboardingCache(user.id, nextPages, nextElements);
      if (changed) {
        updateMe({
          ...user,
          onboarding_pages_visited: nextPages,
          onboarding_elements_seen: nextElements,
        });
      }
      queueOnboardingSync(partial);
    },
    [updateMe, user],
  );

  const skipFlow = useCallback(
    (flowId: string) => {
      const flow = ONBOARDING_FLOWS[flowId];
      if (!flow) return;
      const planned = flowPlannedElementIds(flowId);
      mergeProgress({
        elements: planned.filter((id) => !seenElements.has(id)),
        pages:
          flow.pageMark && !pagesVisited.has(flow.pageMark) ? [flow.pageMark] : [],
      });
      if (flow.pageMark) {
        notifyOnboardingPageComplete(flow.pageMark);
      }
      startedFlowRef.current = flowId;
      setActive(null);
      setStepIndex(0);
    },
    [mergeProgress, pagesVisited, seenElements],
  );

  const finishFlow = useCallback(
    (flowId: string, opts?: { skipped?: boolean }) => {
      const flow = ONBOARDING_FLOWS[flowId];
      const planned = flowPlannedElementIds(flowId);
      const elementsToMark = opts?.skipped
        ? planned.filter((id) => !seenElements.has(id))
        : active?.flowId === flowId
          ? active.steps.slice(stepIndex).map((s) => s.id).filter((id) => !seenElements.has(id))
          : [];

      mergeProgress({
        elements: elementsToMark,
        pages:
          flow?.pageMark && !pagesVisited.has(flow.pageMark) ? [flow.pageMark] : [],
      });

      if (flow?.pageMark) {
        notifyOnboardingPageComplete(flow.pageMark);
      }

      setActive(null);
      setStepIndex(0);
      setGentleEnter(false);
      startedFlowRef.current = flowId;
    },
    [active, mergeProgress, pagesVisited, seenElements, stepIndex],
  );

  const startFlow = useCallback(
    (flowId: string, opts?: { gentle?: boolean }) => {
      if (!user || active) return;
      const steps = resolveFlowSteps(flowId, seenElements);
      if (steps.length === 0) {
        const flow = ONBOARDING_FLOWS[flowId];
        if (flow?.pageMark && !pagesVisited.has(flow.pageMark)) {
          mergeProgress({ pages: [flow.pageMark] });
          notifyOnboardingPageComplete(flow.pageMark);
        }
        startedFlowRef.current = flowId;
        return;
      }
      setGentleEnter(opts?.gentle ?? false);
      startedFlowRef.current = flowId;
      setActive({ flowId, steps });
      setStepIndex(0);
    },
    [active, mergeProgress, pagesVisited, seenElements, user],
  );

  const scheduleFlowStart = useCallback(
    (flowId: string, opts?: { gentle?: boolean; delayMs?: number }) => {
      if (startedFlowRef.current === flowId) return;
      if (pendingStartFlowRef.current === flowId) return;
      clearStartTimer();
      pendingStartFlowRef.current = flowId;
      setPendingFlowId(flowId);
      startTimerRef.current = window.setTimeout(() => {
        startTimerRef.current = null;
        pendingStartFlowRef.current = null;
        setPendingFlowId(null);
        startFlow(flowId, { gentle: opts?.gentle });
      }, opts?.delayMs ?? 0);
    },
    [clearStartTimer, startFlow],
  );

  useEffect(() => {
    setOnboardingSessionActive(
      welcomeOpen || active !== null || pendingFlowId !== null,
    );
    return () => setOnboardingSessionActive(false);
  }, [active, pendingFlowId, welcomeOpen]);

  useLayoutEffect(() => {
    startedFlowRef.current = null;
    setWelcomeOpen(false);
    abortFlow();
  }, [pathname, abortFlow]);

  useEffect(() => () => clearStartTimer(), [clearStartTimer]);

  // Home: welcome sheet first — not an instant spotlight.
  useEffect(() => {
    if (!user || active || welcomeOpen) return;
    if (pathname !== HOME_FLOW_ID) return;
    if (isPageOnboardingComplete(HOME_FLOW_ID, pagesVisited)) return;
    if (pageReady?.page !== HOME_FLOW_ID || !pageReady.ready) return;
    if (startedFlowRef.current === HOME_FLOW_ID) return;
    const overlay = getActiveOverlayId();
    if (overlay && !isOnboardingOverlay(overlay)) return;

    const timer = window.setTimeout(() => {
      if (startedFlowRef.current === HOME_FLOW_ID) return;
      if (getActiveOverlayId() && !isOnboardingOverlay(getActiveOverlayId())) return;
      setWelcomeOpen(true);
    }, WELCOME_OPEN_DELAY_MS);

    return () => window.clearTimeout(timer);
  }, [active, pageReady, pagesVisited, pathname, user, welcomeOpen]);

  // Other pages: no welcome — gentle delayed tour start (after home tour).
  useEffect(() => {
    if (!user || active || welcomeOpen) return;
    if (pathname === HOME_FLOW_ID) return;
    if (!isPageOnboardingComplete(HOME_FLOW_ID, pagesVisited)) return;
    const overlay = getActiveOverlayId();
    if (overlay && !isOnboardingOverlay(overlay)) return;

    const binding = resolveOnboardingRouteBinding(pathname);
    if (!binding) return;
    const flow = ONBOARDING_FLOWS[binding.flowId];
    if (!flow) return;
    if (isOnboardingFlowComplete(binding.flowId, pagesVisited)) return;
    if (pageReady?.page !== binding.readyPage || !pageReady.ready) return;
    if (startedFlowRef.current === binding.flowId) return;

    scheduleFlowStart(binding.flowId, { gentle: true, delayMs: OTHER_PAGE_TOUR_DELAY_MS });
  }, [
    active,
    pageReady,
    pagesVisited,
    pathname,
    scheduleFlowStart,
    user,
    welcomeOpen,
  ]);

  useEffect(() => {
    return subscribeOnboardingFlowRequest((flowId) => {
      pendingDeferredRef.current = flowId;
      setDeferredRequestTick((tick) => tick + 1);
    });
  }, []);

  useEffect(() => {
    return subscribeOnboardingFlowCancel((flowId) => {
      if (flowId && pendingStartFlowRef.current === flowId) {
        clearStartTimer();
      }
      if (flowId && isDeferredOnboardingFlow(flowId) && startedFlowRef.current === flowId) {
        startedFlowRef.current = null;
      }
      if (!active) return;
      if (flowId && active.flowId !== flowId) return;
      abortFlow();
      if (flowId && isDeferredOnboardingFlow(flowId)) {
        startedFlowRef.current = null;
      }
    });
  }, [abortFlow, active, clearStartTimer]);

  useEffect(() => {
    if (!user || active || welcomeOpen) return;
    if (!isPageOnboardingComplete(HOME_FLOW_ID, pagesVisited)) return;
    const flowId = pendingDeferredRef.current;
    if (!flowId) return;
    if (resolveFlowSteps(flowId, seenElements).length === 0) {
      pendingDeferredRef.current = null;
      return;
    }
    pendingDeferredRef.current = null;
    scheduleFlowStart(flowId, { gentle: true, delayMs: OTHER_PAGE_TOUR_DELAY_MS });
  }, [
    active,
    deferredRequestTick,
    pagesVisited,
    scheduleFlowStart,
    seenElements,
    user,
    welcomeOpen,
  ]);

  // Drop orphaned tours (navigated to detail route, sheet closed, etc.).
  useLayoutEffect(() => {
    if (!active) return;
    if (isDeferredOnboardingFlow(active.flowId)) return;
    if (flowMatchesPath(active.flowId, pathname)) return;
    abortFlow();
  }, [abortFlow, active, pathname]);

  const handleWelcomeBegin = useCallback(() => {
    setWelcomeOpen(false);
    scheduleFlowStart(HOME_FLOW_ID, { gentle: true, delayMs: TOUR_START_DELAY_MS });
  }, [scheduleFlowStart]);

  const handleWelcomeSkip = useCallback(() => {
    setWelcomeOpen(false);
    skipFlow(HOME_FLOW_ID);
  }, [skipFlow]);

  const currentStep = active?.steps[stepIndex] ?? null;

  const spotlightOpen = useMemo(() => {
    if (!active || !currentStep || active.steps.length === 0) return false;
    return flowMatchesPath(active.flowId, pathname);
  }, [active, currentStep, pathname]);

  useEffect(() => {
    if (!active) return;
    if (stepIndex < active.steps.length) return;
    finishFlow(active.flowId);
  }, [active, finishFlow, stepIndex]);

  const markStepSeen = useCallback(
    (step: OnboardingStepDef) => {
      if (seenElements.has(step.id)) return;
      mergeProgress({ elements: [step.id] });
    },
    [mergeProgress, seenElements],
  );

  const onNext = useCallback(() => {
    if (!active || !currentStep) return;
    markStepSeen(currentStep);
    if (stepIndex >= active.steps.length - 1) {
      finishFlow(active.flowId);
      return;
    }
    setStepIndex((i) => i + 1);
  }, [active, currentStep, finishFlow, markStepSeen, stepIndex]);

  const onBack = useCallback(() => {
    setStepIndex((i) => Math.max(0, i - 1));
  }, []);

  const onSkip = useCallback(() => {
    if (!active) return;
    finishFlow(active.flowId, { skipped: true });
  }, [active, finishFlow]);

  const onClose = useCallback(() => {
    if (!active || !currentStep) return;
    markStepSeen(currentStep);
    finishFlow(active.flowId);
  }, [active, currentStep, finishFlow, markStepSeen]);

  const onTargetSkip = useCallback(() => {
    if (!active || !currentStep) return;
    markStepSeen(currentStep);
    if (stepIndex >= active.steps.length - 1) {
      finishFlow(active.flowId);
      return;
    }
    setStepIndex((i) => i + 1);
  }, [active, currentStep, finishFlow, markStepSeen, stepIndex]);

  if (!user) return null;

  return (
    <>
      <OnboardingWelcomeSheet
        open={welcomeOpen}
        onBegin={handleWelcomeBegin}
        onSkip={handleWelcomeSkip}
      />
      <OnboardingSpotlight
        key={active?.flowId ?? "idle"}
        open={spotlightOpen}
        gentleEnter={gentleEnter}
        step={currentStep}
        stepIndex={stepIndex}
        stepCount={active?.steps.length ?? 0}
        onNext={onNext}
        onBack={onBack}
        onSkip={onSkip}
        onClose={onClose}
        onTargetSkip={onTargetSkip}
      />
    </>
  );
}
