"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { usePathname } from "next/navigation";
import { Broadcast } from "@phosphor-icons/react";

import { useAuth } from "@/components/auth-provider";
import { ActionSheet } from "@/components/ui/action-sheet";
import { Button } from "@/components/ui/button";
import { useChannelSubscription } from "@/lib/hooks/use-channel-subscription";
import { useOnboardingSessionActive } from "@/lib/hooks/use-onboarding-session-active";
import { dictionaries } from "@/lib/i18n";
import { stripLocale } from "@/lib/i18n/locale";
import { isPageOnboardingComplete } from "@/lib/onboarding/registry";
import {
  requestOnboardingFlow,
  subscribeOnboardingPageComplete,
  cancelOnboardingFlow,
} from "@/lib/onboarding/deferred";
import { getOnboardingSessionActive } from "@/lib/onboarding/session";
import { normalizeExternalUrl } from "@/lib/navigation/external-links";
import {
  normalizeTelegramChannelUrl,
  openTelegramContactLink,
} from "@/lib/telegram-channel";

/** Wait after home tour before showing the sheet — avoids stacking with spotlight exit. */
const SHEET_OPEN_DELAY_MS = 880;
/** Wait for sheet animation to settle before the in-sheet onboarding step. */
const SHEET_ONBOARDING_DELAY_MS = 1_120;

/**
 * News-channel sheet: after home onboarding, when membership is checkable
 * and the user is not subscribed.
 */
export function ChannelSubscribeSheet() {
  const pathname = stripLocale(usePathname() || "/");
  const onboardingActive = useOnboardingSessionActive();
  const { user, locale, publicConfig } = useAuth();
  const t = dictionaries[locale];
  const enabled = Boolean(user);
  const { data: membership, loading, error, reload } = useChannelSubscription(enabled);

  const configUrl = normalizeTelegramChannelUrl(publicConfig?.community_url);
  const apiUrl = normalizeTelegramChannelUrl(membership?.channel_url);
  const channelUrl = apiUrl || (membership && !membership.subscribed ? configUrl : null);
  const hasChannel = Boolean(channelUrl);
  const channelTitle = (membership?.channel_title || "").trim() || t.channelTitle;
  const photoUrl = (membership?.channel_photo_url || "").trim();
  const isSubscribed = Boolean(membership?.subscribed);
  const checkable = Boolean(membership?.checkable);
  const fetched = enabled && !loading;
  const failed = Boolean(error);

  const homeOnboardingDone = isPageOnboardingComplete(
    "/shop",
    new Set(user?.onboarding_pages_visited ?? []),
  );

  const [open, setOpen] = useState(false);
  const [photoFailed, setPhotoFailed] = useState(false);
  const [homeDone, setHomeDone] = useState(homeOnboardingDone);
  const armedRef = useRef(false);
  const wasSubscribedRef = useRef(false);
  const channelTourPendingRef = useRef(false);
  const channelSheetWasOpenRef = useRef(false);
  const openTimerRef = useRef<number | null>(null);

  useEffect(() => {
    setHomeDone(homeOnboardingDone);
  }, [homeOnboardingDone]);

  useEffect(() => {
    return subscribeOnboardingPageComplete((page) => {
      if (page === "/") setHomeDone(true);
    });
  }, []);

  // Fresh membership when landing on home — leave channel must re-prompt.
  const reloadRef = useRef(reload);
  reloadRef.current = reload;
  useEffect(() => {
    if (pathname !== "/" || !enabled) return;
    void reloadRef.current().catch(() => {
      /* keep last known membership */
    });
  }, [pathname, enabled]);

  // If user was subscribed and then left, allow the sheet to arm again.
  useEffect(() => {
    if (isSubscribed) {
      wasSubscribedRef.current = true;
      armedRef.current = false;
      setOpen(false);
      return;
    }
    if (wasSubscribedRef.current && !isSubscribed) {
      armedRef.current = false;
      wasSubscribedRef.current = false;
    }
  }, [isSubscribed]);

  const canPrompt =
    pathname === "/shop" &&
    homeDone &&
    fetched &&
    !failed &&
    checkable &&
    hasChannel &&
    !isSubscribed &&
    Boolean(normalizeExternalUrl(channelUrl));

  useEffect(() => {
    if (!open) {
      channelTourPendingRef.current = false;
      return;
    }
    if (onboardingActive && !channelTourPendingRef.current) {
      setOpen(false);
      armedRef.current = false;
    }
  }, [onboardingActive, open]);

  useEffect(() => {
    if (pathname !== "/shop" && open) {
      setOpen(false);
    }
  }, [open, pathname]);

  useEffect(() => {
    setPhotoFailed(false);
  }, [photoUrl]);

  useEffect(() => {
    if (!user?.id) {
      armedRef.current = false;
      setOpen(false);
      if (openTimerRef.current != null) {
        window.clearTimeout(openTimerRef.current);
        openTimerRef.current = null;
      }
      return;
    }

    if (!canPrompt || armedRef.current || onboardingActive) return;

    openTimerRef.current = window.setTimeout(() => {
      openTimerRef.current = null;
      if (!canPrompt || armedRef.current) return;
      if (pathname !== "/shop") return;
      if (getOnboardingSessionActive()) return;
      armedRef.current = true;
      setOpen(true);
    }, SHEET_OPEN_DELAY_MS);

    return () => {
      if (openTimerRef.current != null) {
        window.clearTimeout(openTimerRef.current);
        openTimerRef.current = null;
      }
    };
  }, [canPrompt, onboardingActive, pathname, user?.id]);

  useEffect(() => {
    if (!open) {
      if (channelSheetWasOpenRef.current) cancelOnboardingFlow("channel-subscribe");
      channelSheetWasOpenRef.current = false;
      channelTourPendingRef.current = false;
      return;
    }
    channelSheetWasOpenRef.current = true;
    const timer = window.setTimeout(() => {
      channelTourPendingRef.current = true;
      requestOnboardingFlow("channel-subscribe");
    }, SHEET_ONBOARDING_DELAY_MS);
    return () => window.clearTimeout(timer);
  }, [open]);

  const handleClose = useCallback(() => {
    setOpen(false);
  }, []);

  const handleSubscribe = useCallback(() => {
    if (!channelUrl) return;
    openTelegramContactLink(channelUrl);
    setOpen(false);
  }, [channelUrl]);

  if (!canPrompt && !open) return null;

  const showPhoto = Boolean(photoUrl) && !photoFailed;

  return (
    <ActionSheet
      open={open}
      onClose={handleClose}
      title={t.channelSheetTitle}
      panelDuration={0.38}
      backdropDuration={0.32}
    >
      <div className="flex flex-col items-center gap-4 pb-2 pt-1" data-onboard="channel-body">
        <div className="flex h-20 w-20 items-center justify-center overflow-hidden rounded-full bg-surface-elevated">
          {showPhoto ? (
            // eslint-disable-next-line @next/next/no-img-element
            <img
              src={photoUrl}
              alt=""
              className="h-full w-full object-cover"
              onError={() => setPhotoFailed(true)}
            />
          ) : (
            <Broadcast className="h-9 w-9 text-primary" weight="regular" />
          )}
        </div>

        <p className="max-w-[20rem] text-center text-base font-semibold text-foreground">
          {channelTitle}
        </p>

        <p className="max-w-[20rem] text-center text-[13px] leading-relaxed text-muted-foreground">
          {t.channelSubtitle}
        </p>

        <Button type="button" className="mt-1 w-full" onClick={handleSubscribe}>
          {t.channelSubscribe}
        </Button>
      </div>
    </ActionSheet>
  );
}
