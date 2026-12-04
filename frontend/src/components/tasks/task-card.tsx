"use client";

import { useState } from "react";
import {
  Broadcast,
  CalendarCheck,
  Gift,
  ShoppingCart,
  UsersThree,
} from "@phosphor-icons/react";

import { useAuth } from "@/components/auth-provider";
import { StarsMark } from "@/components/icons/stars-mark";
import { useLocalizedRouter } from "@/components/ui/localized-link";
import { apiFetch, ClientApiError } from "@/lib/api";
import { showApiErrorToast } from "@/lib/api-errors";
import { cn } from "@/lib/cn";
import { publishLocalDomainEvent } from "@/lib/domain-events";
import { REWARD_CLAIMED } from "@/lib/domain-sync";
import { formatCrypto } from "@/lib/format";
import { dictionaries } from "@/lib/i18n";
import { markQueryCacheStale } from "@/lib/query-cache";
import { shareReferralLink } from "@/lib/referral-share";
import { openTelegramContactLink } from "@/lib/telegram-channel";
import { showToast } from "@/lib/toast-store";
import { localizedTaskCopy, type TaskItem } from "@/lib/tasks";

type ClaimResponse = {
  claimed_count?: number;
  claimed_total?: string;
};

async function claimRewardIds(ids: number[]) {
  const result = await apiFetch<ClaimResponse>("/rewards/claim", {
    method: "POST",
    body: JSON.stringify({ ids }),
  });
  // Mirror the SSE `reward.claimed` payload locally: the toast must not depend on
  // a live stream, and the identical dedupe key collapses the echo into one toast.
  if (Number(result.claimed_count || 0) > 0) {
    publishLocalDomainEvent(REWARD_CLAIMED, {
      claimed_count: result.claimed_count ?? ids.length,
      claimed_total: result.claimed_total ?? "0",
    });
  }
  return result;
}

function TaskIcon({ metric, active }: { metric: string; active: boolean }) {
  const weight = active ? "fill" : "regular";
  const className = "h-[22px] w-[22px]";
  if (metric === "invite_count") return <UsersThree className={className} weight={weight} />;
  if (metric === "buy_count") return <ShoppingCart className={className} weight={weight} />;
  if (metric === "channel_join") return <Broadcast className={className} weight={weight} />;
  if (metric === "bot_open") return <CalendarCheck className={className} weight={weight} />;
  return <Gift className={className} weight={weight} />;
}

type Props = {
  task: TaskItem;
  onChanged: () => void;
};

export function TaskCard({ task, onChanged }: Props) {
  const { locale, publicConfig } = useAuth();
  const t = dictionaries[locale];
  const router = useLocalizedRouter();
  const [busy, setBusy] = useState(false);
  const { title, description } = localizedTaskCopy(task, t);

  const target = Math.max(1, Number(task.target_count) || 1);
  const progress = Math.min(target, Math.max(0, Number(task.progress) || 0));
  const ready = progress >= target || Boolean(task.claimable_id) || task.status === "completed";
  const canClaim = Boolean(task.claimable_id);
  const claimed = task.status === "claimed" && !canClaim;
  const locked = claimed;

  const runAction = async () => {
    if (busy || locked) return;
    setBusy(true);
    try {
      if (canClaim && task.claimable_id) {
        await claimRewardIds([task.claimable_id]);
        // Toast + balance refresh ride on the `reward.claimed` event.
        markQueryCacheStale("tasks:");
        onChanged();
        return;
      }

      if (task.metric === "channel_join") {
        const metaUser = String(task.metadata?.channel_username || "").replace(/^@/, "");
        const url =
          (metaUser ? `https://t.me/${metaUser}` : "") || publicConfig?.community_url || "";
        try {
          const verified = await apiFetch<{ claimable_id?: number | null }>(
            `/tasks/${encodeURIComponent(task.code)}/verify`,
            { method: "POST" },
          );
          if (verified.claimable_id) {
            await claimRewardIds([verified.claimable_id]);
          }
          markQueryCacheStale("tasks:");
          onChanged();
        } catch (error) {
          // Redirect only when the user still needs to join — already-subscribed
          // users should verify/claim without opening the channel.
          if (error instanceof ClientApiError && error.code === "NOT_SUBSCRIBED" && url) {
            openTelegramContactLink(url);
          }
          throw error;
        }
        return;
      }

      if (task.metric === "bot_open") {
        const pinged = await apiFetch<{ claimable_ids?: number[] }>("/tasks/bot-open", {
          method: "POST",
        });
        const ids = pinged.claimable_ids || [];
        if (ids.length > 0) {
          await claimRewardIds(ids);
        }
        markQueryCacheStale("tasks:");
        onChanged();
        return;
      }

      if (!ready) {
        if (task.metric === "invite_count") {
          showToast(t.taskIncompleteInvite, "info", 3200, `task-incomplete:${task.code}`);
          const referral = await apiFetch<{ deep_link?: string | null }>("/referral");
          const link = referral.deep_link || "";
          if (link) {
            const result = await shareReferralLink(locale, link);
            if (result === "clipboard") showToast(t.copied, "success", 1800, "task:invite-copy");
          } else {
            router.push("/referral");
          }
          return;
        }
        if (task.metric === "buy_count") {
          showToast(t.taskIncompleteBuy, "info", 3200, `task-incomplete:${task.code}`);
          router.push("/shop");
          return;
        }
        showToast(t.taskIncompleteDefault, "info", 3200, `task-incomplete:${task.code}`);
      }
    } catch (error) {
      showApiErrorToast(error, locale);
    } finally {
      setBusy(false);
    }
  };

  return (
    <button
      type="button"
      disabled={locked || busy}
      aria-disabled={locked || busy}
      onClick={() => void runAction()}
      className={cn(
        "flex h-[72px] w-full items-center gap-3 overflow-hidden rounded-[16px] bg-surface px-4 text-left",
        "transition-[opacity,background-color] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
        !locked && !busy && "active:bg-surface-hover/40",
        locked && "pointer-events-none cursor-not-allowed opacity-45",
        busy && "opacity-75",
      )}
    >
      <span
        className={cn(
          "flex h-11 w-11 shrink-0 items-center justify-center rounded-full",
          locked
            ? "bg-surface-elevated text-muted-foreground"
            : canClaim
              ? "bg-primary text-primary-foreground"
              : "bg-surface-elevated text-primary",
        )}
        aria-hidden
      >
        <TaskIcon metric={task.metric} active={!locked && (ready || canClaim)} />
      </span>

      <span className="min-w-0 flex-1">
        <span className="block truncate text-sm font-medium text-foreground">{title}</span>
        {target > 1 ? (
          <span className="mt-0.5 block text-xs text-muted-foreground">
            {t.taskProgressDone
              .replace("{progress}", String(progress))
              .replace("{target}", String(target))}
          </span>
        ) : description ? (
          <span className="mt-0.5 block truncate text-xs text-muted-foreground">{description}</span>
        ) : task.cadence === "daily" ? (
          <span className="mt-0.5 block text-xs text-muted-foreground">{t.taskCadenceDaily}</span>
        ) : null}
      </span>

      <span
        className={cn(
          "inline-flex shrink-0 items-center gap-1 text-sm font-medium",
          locked ? "text-muted-foreground" : canClaim ? "text-primary" : "text-price",
        )}
      >
        <span className="tabular-nums">+{formatCrypto(task.reward_amount)}</span>
        <StarsMark className="h-3.5 w-3.5 shrink-0" />
      </span>
    </button>
  );
}
