"use client";

import { Check } from "@phosphor-icons/react";
import { useCallback, useEffect, useMemo, useState, useSyncExternalStore } from "react";

import { useAuth } from "@/components/auth-provider";
import { PaymentMethodIcon } from "@/components/payments/payment-method-icons";
import { ActionSheet } from "@/components/ui/action-sheet";
import { Button } from "@/components/ui/button";
import { useLocalizedRouter } from "@/components/ui/localized-link";
import { apiFetch } from "@/lib/api";
import { showApiErrorToast } from "@/lib/api-errors";
import { cn } from "@/lib/cn";
import { formatFiat } from "@/lib/format";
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
  whop_card: "paymentMethodWhopCard",
  prime_rub: "paymentMethodPrimeRub",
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

  const [selected, setSelected] = useState<PaymentMethodId>("p2p_uz");
  const [submitting, setSubmitting] = useState(false);

  useEffect(() => {
    if (!open) return;
    const firstAvailable = methods.find((m) => m.available)?.id ?? "p2p_uz";
    setSelected(firstAvailable);
    setSubmitting(false);
  }, [open, methods, target?.id]);

  const onClose = useCallback(() => {
    if (submitting) return;
    closePaymentMethodSheet();
  }, [submitting]);

  const amountLabel = useMemo(() => {
    if (!target) return "";
    const amount = formatFiat(target.amount, target.currency);
    return t.paymentMethodOrderHint
      .replace("{amount}", amount)
      .replace("{currency}", target.currency);
  }, [target, t.paymentMethodOrderHint]);

  const selectedMeta = methods.find((m) => m.id === selected);
  const canPay = Boolean(selectedMeta?.available) && !submitting;

  const onConfirm = useCallback(async () => {
    if (!target || !canPay) return;

    setSubmitting(true);
    try {
      const path =
        target.kind === "order"
          ? `/orders/${target.id}/checkout`
          : `/subscriptions/orders/${target.id}/checkout`;
      const res = await apiFetch<CheckoutResponse>(path, {
        method: "POST",
        body: JSON.stringify({ method: selected }),
      });

      if (selected === "p2p_uz" || res?.mode === "p2p") {
        closePaymentMethodSheet();
        router.push(target.payPath);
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
  }, [target, canPay, selected, router, locale, t.paymentMethodUnavailable]);

  return (
    <ActionSheet open={open} onClose={onClose} title={t.paymentMethodTitle}>
      <div className="flex flex-col gap-4 pb-1 pt-1">
        {amountLabel ? (
          <p className="px-1 text-center text-[13px] leading-relaxed text-muted-foreground">
            {amountLabel}
          </p>
        ) : null}

        <div className="flex flex-col gap-2" role="radiogroup" aria-label={t.paymentMethodTitle}>
          {methods.map((method) => {
            const active = selected === method.id;
            const available = method.available;
            const labelKey = METHOD_LABEL_KEYS[method.id];
            const label = t[labelKey] ?? method.id;

            return (
              <button
                key={method.id}
                type="button"
                role="radio"
                aria-checked={active}
                disabled={!available}
                onClick={() => {
                  if (available) setSelected(method.id);
                }}
                className={cn(
                  "flex h-12 w-full items-center gap-3 rounded-full px-4 text-left transition",
                  "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
                  available
                    ? active
                      ? "!border !border-solid !border-primary bg-primary/15"
                      : "!border !border-solid !border-surface bg-surface hover:bg-surface-hover"
                    : "!border !border-solid !border-surface bg-surface opacity-45",
                  !available && "pointer-events-none",
                )}
              >
                <PaymentMethodIcon id={method.id} />
                <span className="min-w-0 flex-1 truncate text-[13px] font-semibold text-foreground">
                  {label}
                </span>
                {active && available ? (
                  <Check size={18} weight="bold" className="shrink-0 text-primary" aria-hidden />
                ) : (
                  <span className="h-[18px] w-[18px] shrink-0" aria-hidden />
                )}
              </button>
            );
          })}
        </div>

        <Button
          type="button"
          className="mt-1 w-full"
          disabled={!canPay}
          loading={submitting}
          onClick={() => void onConfirm()}
        >
          {t.payCta}
        </Button>
      </div>
    </ActionSheet>
  );
}
