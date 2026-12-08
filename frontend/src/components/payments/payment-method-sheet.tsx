"use client";

import { useCallback, useEffect, useMemo, useState, useSyncExternalStore } from "react";

import { useAuth } from "@/components/auth-provider";
import { PaymentMethodIcon } from "@/components/payments/payment-method-icons";
import { ActionSheet } from "@/components/ui/action-sheet";
import { Button } from "@/components/ui/button";
import { useLocalizedRouter } from "@/components/ui/localized-link";
import { apiFetch } from "@/lib/api";
import { showApiErrorToast } from "@/lib/api-errors";
import { cn } from "@/lib/cn";
import { dictionaries } from "@/lib/i18n";
import {
  closePaymentMethodSheet,
  getPaymentMethodSheetTarget,
  subscribePaymentMethodSheet,
} from "@/lib/payment-method-store";
import {
  resolvePaymentMethods,
  type PaymentMethodId,
} from "@/lib/payment-methods";
import { showToast } from "@/lib/toast-store";

const METHOD_LABEL_KEYS = {
  p2p_uz: "paymentMethodP2pUz",
  click: "paymentMethodClick",
  payme: "paymentMethodPayme",
} as const satisfies Record<PaymentMethodId, string>;

type CheckoutResponse = { pay_url?: string; mode?: string; payment_id?: string };

function openExternalPayUrl(url: string) {
  const cleaned = url.trim();
  if (!cleaned) return;
  const tg = typeof window !== "undefined" ? (window as any)?.Telegram?.WebApp : null;
  if (tg?.openLink) {
    try {
      tg.openLink(cleaned);
      return;
    } catch {
      // fall through
    }
  }
  window.location.assign(cleaned);
}

function checkoutPath(kind: "order" | "subscription" | "topup", id: string): string {
  if (kind === "order") return `/orders/${id}/checkout`;
  if (kind === "subscription") return `/subscriptions/orders/${id}/checkout`;
  return `/balance/topup/${id}/checkout`;
}

export function PaymentMethodSheet() {
  const { locale, publicConfig } = useAuth();
  const t = dictionaries[locale];
  const router = useLocalizedRouter();
  const target = useSyncExternalStore(
    subscribePaymentMethodSheet,
    getPaymentMethodSheetTarget,
    () => null,
  );
  const open = Boolean(target);
  const methods = useMemo(() => resolvePaymentMethods(publicConfig), [publicConfig]);

  const [selectedId, setSelectedId] = useState<PaymentMethodId | null>(null);
  const [submitting, setSubmitting] = useState(false);

  useEffect(() => {
    if (!open) return;
    const defaultCard = methods.find((m) => m.id === "p2p_uz" && m.available);
    setSelectedId(defaultCard ? "p2p_uz" : null);
    setSubmitting(false);
  }, [open, target?.id, methods]);

  const onClose = useCallback(() => {
    if (submitting) return;
    closePaymentMethodSheet();
  }, [submitting]);

  const onContinue = useCallback(async () => {
    if (!target || !selectedId || submitting) return;
    const meta = methods.find((m) => m.id === selectedId);
    if (!meta?.available) return;

    setSubmitting(true);
    try {
      const res = await apiFetch<CheckoutResponse>(checkoutPath(target.kind, target.id), {
        method: "POST",
        body: JSON.stringify({ method: selectedId }),
      });

      if (selectedId === "p2p_uz" || res?.mode === "p2p") {
        closePaymentMethodSheet();
        router.push(target.payPath);
        return;
      }

      if (res?.mode === "already_paid") {
        closePaymentMethodSheet();
        showToast(t.paymentAlreadyConfirmed, "success");
        const statusPath = target.payPath.replace(/\/pay\/?$/, "") || "/";
        router.push(statusPath);
        return;
      }

      if (!res?.pay_url) {
        showToast(t.paymentMethodUnavailable, "error");
        return;
      }
      closePaymentMethodSheet();
      openExternalPayUrl(res.pay_url);
    } catch (error) {
      showApiErrorToast(error, locale);
    } finally {
      setSubmitting(false);
    }
  }, [
    target,
    selectedId,
    submitting,
    methods,
    router,
    locale,
    t.paymentMethodUnavailable,
    t.paymentAlreadyConfirmed,
  ]);

  const canContinue = Boolean(selectedId) && !submitting;

  return (
    <ActionSheet open={open} onClose={onClose} title={t.paymentMethodTitle}>
      <div className="flex flex-col gap-2 pb-1 pt-1">
        <div
          className="flex flex-col gap-2"
          role="radiogroup"
          aria-label={t.paymentMethodTitle}
        >
          {methods.map((method) => {
            const available = method.available;
            const degraded = Boolean(method.degraded);
            const selected = selectedId === method.id;
            const labelKey = METHOD_LABEL_KEYS[method.id];
            const label = t[labelKey] ?? method.id;
            const isClick = method.id === "click";
            const fee = method.feePercent;
            const feeHint = available
              ? fee > 0
                ? t.paymentMethodFeeHint.replace("{percent}", String(fee))
                : t.paymentMethodNoFee
              : null;
            // Toggle off → disabled. Degraded → faded but selectable to recover.
            const canTap = available && !submitting;

            return (
              <button
                key={method.id}
                type="button"
                role="radio"
                aria-checked={selected}
                disabled={!canTap}
                aria-disabled={!available}
                onClick={() => {
                  if (canTap) setSelectedId(method.id);
                }}
                className={cn(
                  "flex min-h-12 w-full items-center gap-3 rounded-full px-4 py-2.5 text-left transition",
                  "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
                  // Same chrome as ProfileCurrencyList sheet rows.
                  selected && available
                    ? "!border !border-solid !border-primary bg-primary/15"
                    : "!border !border-solid !border-surface bg-surface hover:bg-surface-hover",
                  (!available || (degraded && available)) && "opacity-45",
                  !canTap && "pointer-events-none",
                )}
              >
                <span
                  className={cn(
                    "flex h-5 w-5 shrink-0 items-center justify-center rounded-full border-2",
                    selected ? "border-primary" : "border-muted-foreground/40",
                  )}
                  aria-hidden
                >
                  {selected ? <span className="h-2.5 w-2.5 rounded-full bg-primary" /> : null}
                </span>
                <span className="min-w-0 flex-1">
                  <span
                    className={cn(
                      "block truncate text-[13px] font-semibold",
                      isClick ? "light:text-[#141412] dark:text-foreground" : "text-foreground",
                    )}
                  >
                    {label}
                  </span>
                  {feeHint ? (
                    <span className="mt-0.5 block truncate text-[11px] text-muted-foreground">
                      {feeHint}
                    </span>
                  ) : null}
                </span>
                <PaymentMethodIcon id={method.id} />
              </button>
            );
          })}
        </div>

        <Button
          className="mt-2 w-full"
          disabled={!canContinue}
          loading={submitting}
          onClick={() => {
            void onContinue();
          }}
        >
          {t.paymentMethodContinue}
        </Button>
      </div>
    </ActionSheet>
  );
}
