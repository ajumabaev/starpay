"use client";

import { useCallback, useMemo, useRef, useState } from "react";

import { useAuth } from "@/components/auth-provider";
import { StarPayLogo } from "@/components/icons/starpay-logo";
import { PageContainer } from "@/components/layout/page-section";
import {
  RecipientUsernameField,
  type RecipientUsernameFieldHandle,
  type RecipientUsernameState,
} from "@/components/shared/recipient-username-field";
import { useLocalizedRouter } from "@/components/ui/localized-link";
import { Skeleton } from "@/components/ui/skeleton";
import { cn } from "@/lib/cn";
import { formatCrypto } from "@/lib/format";
import { useBottomCta } from "@/lib/hooks/use-bottom-cta";
import { useRewardsBalance } from "@/lib/hooks/use-rewards-balance";
import { dictionaries } from "@/lib/i18n";
import { applyIntegerInput, formatInteger, stripGrouping } from "@/lib/numbers";
import { setRewardWithdrawDraft } from "@/lib/reward-withdraw-draft-store";

export default function WithdrawFormPage() {
  const { locale, publicConfig } = useAuth();
  const t = dictionaries[locale];
  const router = useLocalizedRouter();
  const { data: rewards, loading } = useRewardsBalance();
  const recipientRef = useRef<RecipientUsernameFieldHandle>(null);
  const [recipient, setRecipient] = useState<RecipientUsernameState>({
    username: "",
    normalized: "",
    valid: false,
    checking: false,
  });
  const [amount, setAmount] = useState("");
  const [continueAttempted, setContinueAttempted] = useState(false);

  const availableRaw = rewards?.available ?? "0";
  const available = Number(availableRaw);
  const minWithdrawRaw = Number(rewards?.withdraw_min ?? 0);
  const minWithdraw = Number.isFinite(minWithdrawRaw) && minWithdrawRaw > 0 ? minWithdrawRaw : 0;
  const maxWithdrawRaw = Number(rewards?.withdraw_max ?? 0);
  const maxWithdraw = Number.isFinite(maxWithdrawRaw) && maxWithdrawRaw > 0 ? maxWithdrawRaw : 0;
  const withdrawEnabled =
    rewards?.withdraw_enabled ?? publicConfig?.reward_withdraw_enabled ?? false;
  const maxFillable = maxWithdraw > 0 ? Math.min(available, maxWithdraw) : available;
  const canUseMax = Number.isFinite(maxFillable) && maxFillable > 0 && withdrawEnabled;

  const amountNum = Number(stripGrouping(amount) || 0);
  const amountOk =
    Number.isFinite(amountNum) &&
    amountNum > 0 &&
    amountNum <= available &&
    (maxWithdraw <= 0 || amountNum <= maxWithdraw) &&
    (minWithdraw <= 0 || amountNum >= minWithdraw);

  // Empty fields never show errors (home buy-form pattern).
  const amountError = useMemo(() => {
    if (!amount.trim()) return null;
    if (!Number.isFinite(amountNum) || amountNum <= 0) return t.invalidAmount;
    if (minWithdraw > 0 && amountNum < minWithdraw) {
      return t.withdrawMinHint.replace("{min}", formatCrypto(minWithdraw));
    }
    if (maxWithdraw > 0 && amountNum > maxWithdraw) {
      return t.withdrawMaxHint.replace("{max}", formatCrypto(maxWithdraw));
    }
    if (amountNum > available) return t.withdrawInsufficient;
    return null;
  }, [amount, amountNum, available, maxWithdraw, minWithdraw, t]);

  const canContinue =
    withdrawEnabled &&
    amountOk &&
    recipient.valid &&
    !recipient.checking &&
    !loading &&
    !amountError;

  const amountPlaceholder = t.starsPlaceholder
    .replace("{min}", formatInteger(minWithdraw > 0 ? Math.floor(minWithdraw) : 1))
    .replace(
      "{max}",
      formatInteger(Math.floor(maxFillable > 0 ? maxFillable : maxWithdraw || available || 0)),
    );

  const setMax = () => {
    if (!canUseMax) return;
    setAmount(applyIntegerInput(String(Math.floor(maxFillable))));
  };

  const onContinue = useCallback(() => {
    setContinueAttempted(true);
    if (!recipient.valid) {
      recipientRef.current?.validate();
      return;
    }
    if (!canContinue) return;
    setRewardWithdrawDraft({
      amount: String(amountNum),
      destination_address: recipient.normalized,
    });
    router.push("/rewards/withdraw/confirm");
  }, [amountNum, canContinue, recipient.normalized, recipient.valid, router]);

  useBottomCta({
    label: t.withdrawContinue,
    disabled: !canContinue,
    onClick: onContinue,
  });

  return (
    <PageContainer className="flex flex-col gap-4">
      {!withdrawEnabled ? (
        <p className="text-xs text-destructive">{t.withdrawDisabled}</p>
      ) : null}

      <RecipientUsernameField
        ref={recipientRef}
        inputId="starpay-withdraw-username"
        forceError={continueAttempted}
        onStateChange={setRecipient}
      />

      <section>
        <div className="mb-2 flex items-center justify-between gap-2">
          <label
            htmlFor="starpay-withdraw-amount"
            className="text-[12.5px] font-semibold text-foreground"
          >
            {t.withdrawAmount}
          </label>
          {loading && !rewards ? (
            <Skeleton className="h-3.5 w-24 rounded-full" />
          ) : (
            <span className="flex min-w-0 items-center gap-1 text-[11.5px] font-medium text-muted-foreground">
              <span className="shrink-0 leading-tight underline decoration-dotted underline-offset-4">
                {t.withdrawBalanceLabel}
              </span>
              <span className="truncate tabular-nums leading-tight">
                {`${formatCrypto(availableRaw)} ${t.starsUnit}`}
              </span>
            </span>
          )}
        </div>

        <div className="relative">
          <span className="pointer-events-none absolute left-5 top-1/2 flex h-[22px] w-[22px] -translate-y-1/2 items-center justify-center">
            <StarPayLogo className="h-[18px] w-[18px]" />
          </span>
          <input
            id="starpay-withdraw-amount"
            type="text"
            inputMode="numeric"
            autoComplete="off"
            value={amount}
            onChange={(e) => setAmount(applyIntegerInput(e.target.value))}
            placeholder={amountPlaceholder}
            aria-invalid={!!amountError}
            className={cn(
              "starpay-field h-12 w-full rounded-full border border-border bg-surface text-[12.5px] font-medium text-foreground outline-none focus:border-primary",
              "pl-14 pr-[4.75rem]",
            )}
          />
          <button
            type="button"
            disabled={!canUseMax}
            onClick={setMax}
            className={cn(
              "absolute right-2 top-1/2 z-10 -translate-y-1/2",
              "inline-flex h-8 shrink-0 items-center rounded-full px-3 text-[11.5px] font-semibold",
              "bg-primary text-primary-foreground transition",
              "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
              "disabled:pointer-events-none disabled:opacity-40",
            )}
          >
            {t.withdrawMax}
          </button>
        </div>
        <p
          className={cn(
            "mt-2 min-h-4 text-[11.5px] leading-4",
            amountError ? "text-destructive" : "invisible",
          )}
          aria-live="polite"
        >
          {amountError || "\u00a0"}
        </p>
      </section>
    </PageContainer>
  );
}
