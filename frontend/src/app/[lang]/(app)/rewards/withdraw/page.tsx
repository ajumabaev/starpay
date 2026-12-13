"use client";

import { PlusCircle } from "@phosphor-icons/react";
import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from "react";

import { useAuth } from "@/components/auth-provider";
import { WithdrawConfirmSheet } from "@/components/balance/withdraw-confirm-sheet";
import { StarsMark } from "@/components/icons/stars-mark";
import { PageContainer } from "@/components/layout/page-section";
import {
  RecipientUsernameField,
  type RecipientUsernameFieldHandle,
  type RecipientUsernameState,
} from "@/components/shared/recipient-username-field";
import { LocalizedLink, useLocalizedRouter } from "@/components/ui/localized-link";
import { Skeleton } from "@/components/ui/skeleton";
import { StarsCryptoAmount } from "@/components/ui/stars-amount";
import { cn } from "@/lib/cn";
import { formatCrypto } from "@/lib/format";
import { useBottomCta } from "@/lib/hooks/use-bottom-cta";
import { useRewardsBalance } from "@/lib/hooks/use-rewards-balance";
import { dictionaries } from "@/lib/i18n";
import { applyIntegerInput, formatInteger, stripGrouping } from "@/lib/numbers";
import { setRewardWithdrawDraft } from "@/lib/reward-withdraw-draft-store";

const AMOUNT_DEBOUNCE_MS = 400;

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
  /** Settled amount — validation waits until typing pauses (buy-stars pattern). */
  const [committedAmount, setCommittedAmount] = useState("");
  const [continueAttempted, setContinueAttempted] = useState(false);
  const [confirmOpen, setConfirmOpen] = useState(false);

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

  useEffect(() => {
    if (!amount.trim()) {
      setCommittedAmount("");
      return;
    }
    const timer = window.setTimeout(() => {
      setCommittedAmount(amount);
    }, AMOUNT_DEBOUNCE_MS);
    return () => window.clearTimeout(timer);
  }, [amount]);

  const amountPending =
    stripGrouping(amount).trim() !== stripGrouping(committedAmount).trim();

  const amountNum = Number(stripGrouping(committedAmount) || 0);
  const amountOk =
    Number.isFinite(amountNum) &&
    amountNum > 0 &&
    amountNum <= available &&
    (maxWithdraw <= 0 || amountNum <= maxWithdraw) &&
    (minWithdraw <= 0 || amountNum >= minWithdraw);

  // Empty / still-typing never show errors (buy-stars pattern).
  const amountError = useMemo((): ReactNode | null => {
    if (amountPending || !committedAmount.trim()) return null;
    if (!Number.isFinite(amountNum) || amountNum <= 0) return t.invalidAmount;
    if (minWithdraw > 0 && amountNum < minWithdraw) {
      return (
        <span className="inline-flex flex-wrap items-center gap-1">
          {t.withdrawMinHint}{" "}
          <StarsCryptoAmount amount={minWithdraw} iconClassName="h-3.5 w-3.5" />
        </span>
      );
    }
    if (maxWithdraw > 0 && amountNum > maxWithdraw) {
      return (
        <span className="inline-flex flex-wrap items-center gap-1">
          {t.withdrawMaxHintPrefix}{" "}
          <StarsCryptoAmount amount={maxWithdraw} iconClassName="h-3.5 w-3.5" />
          <span>{t.withdrawMaxHintSuffix}</span>
        </span>
      );
    }
    if (amountNum > available) return t.withdrawInsufficient;
    return null;
  }, [
    amountNum,
    amountPending,
    available,
    committedAmount,
    maxWithdraw,
    minWithdraw,
    t,
  ]);

  const canContinue =
    withdrawEnabled &&
    !amountPending &&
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
    const next = applyIntegerInput(String(Math.floor(maxFillable)));
    setAmount(next);
    setCommittedAmount(next);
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
    setConfirmOpen(true);
  }, [amountNum, canContinue, recipient.normalized, recipient.valid]);

  const onSubmitted = useCallback(() => {
    router.replace("/balance");
  }, [router]);

  useBottomCta({
    label: t.withdrawContinue,
    disabled: !canContinue || confirmOpen,
    onClick: onContinue,
  });

  return (
    <PageContainer maxWidth="buy-form" className="flex flex-col gap-4">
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
            <LocalizedLink
              href="/balance/topup"
              prefetch
              className={cn(
                "flex min-w-0 items-center gap-[7px] rounded-full",
                "text-muted-foreground transition hover:text-foreground",
                "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
              )}
              aria-label={t.balanceTopUp}
            >
              <span className="flex min-w-0 items-center gap-1 text-[11.5px] font-medium">
                <span className="shrink-0 leading-tight underline decoration-dotted underline-offset-4">
                  {t.withdrawBalanceLabel}
                </span>
                <StarsCryptoAmount
                  amount={availableRaw}
                  iconClassName="h-3.5 w-3.5"
                  className="truncate text-[11.5px] font-medium leading-tight"
                />
              </span>
              <PlusCircle size={22} weight="regular" className="shrink-0 text-primary" aria-hidden />
            </LocalizedLink>
          )}
        </div>

        <div className="relative">
          <span className="pointer-events-none absolute left-5 top-1/2 flex h-[22px] w-[22px] -translate-y-1/2 items-center justify-center">
            <StarsMark className="h-[18px] w-[18px]" />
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

      <WithdrawConfirmSheet
        open={confirmOpen}
        onClose={() => setConfirmOpen(false)}
        amount={String(amountNum)}
        destination={recipient.normalized}
        onSubmitted={onSubmitted}
      />
    </PageContainer>
  );
}
