"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { Broadcast } from "@phosphor-icons/react";

import { useAuth } from "@/components/auth-provider";
import { ActionSheet } from "@/components/ui/action-sheet";
import { Button } from "@/components/ui/button";
import { useChannelSubscription } from "@/lib/hooks/use-channel-subscription";
import { dictionaries } from "@/lib/i18n";
import { normalizeExternalUrl } from "@/lib/navigation/external-links";
import {
  normalizeTelegramChannelUrl,
  openTelegramContactLink,
} from "@/lib/telegram-channel";

/** Once per auth session — do not re-prompt on resume / visibility. */
const promptedUserIds = new Set<number>();

/**
 * News-channel sheet: show once after auth only when membership is checkable
 * and the user is not subscribed. Never prompt when the bot cannot verify.
 */
export function ChannelSubscribeSheet() {
  const { user, locale, publicConfig } = useAuth();
  const t = dictionaries[locale];
  const enabled = Boolean(user);
  const { data: membership, loading, error } = useChannelSubscription(enabled);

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

  const [open, setOpen] = useState(false);
  const [photoFailed, setPhotoFailed] = useState(false);
  const shownRef = useRef(false);

  const canPrompt =
    fetched &&
    !failed &&
    checkable &&
    hasChannel &&
    !isSubscribed &&
    Boolean(normalizeExternalUrl(channelUrl));

  useEffect(() => {
    setPhotoFailed(false);
  }, [photoUrl]);

  useEffect(() => {
    if (!user?.id) {
      shownRef.current = false;
      setOpen(false);
      return;
    }
    if (!canPrompt) {
      setOpen(false);
      return;
    }
    if (promptedUserIds.has(user.id) || shownRef.current) return;
    promptedUserIds.add(user.id);
    shownRef.current = true;
    setOpen(true);
  }, [canPrompt, user?.id]);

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
    <ActionSheet open={open} onClose={handleClose} title={t.channelSheetTitle}>
      <div className="flex flex-col items-center gap-4 pb-2 pt-1">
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
