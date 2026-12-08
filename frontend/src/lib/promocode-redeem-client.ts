import { apiFetch, ClientApiError } from "@/lib/api";
import type { Locale } from "@/lib/i18n";
import { dictionaries } from "@/lib/i18n";
import { showToast } from "@/lib/toast-store";

export type PromoCodeRedeemOutcome = "credited" | "throttled";

export type PromoCodeRedeemResult = {
  outcome: PromoCodeRedeemOutcome;
  stars_credited: string;
  reward_stars_available: string;
};

const PROMO_ERROR_CODES = new Set([
  "PROMO_CODE_NOT_FOUND",
  "PROMO_CODE_INVALID",
  "PROMO_CODE_EXPIRED",
  "PROMO_CODE_EXHAUSTED",
  "PROMO_CODE_ENDED",
  "PROMO_CODE_ALREADY_USED",
]);

export async function redeemPromocode(code: string): Promise<PromoCodeRedeemResult> {
  return apiFetch<PromoCodeRedeemResult>("/promo-codes/redeem", {
    method: "POST",
    body: JSON.stringify({ code }),
  });
}

function promoToastMessage(code: string, locale: Locale): string | null {
  const t = dictionaries[locale];
  if (code === "PROMO_CODE_ALREADY_USED") {
    return typeof t.promocodeAlreadyUsed === "string" ? t.promocodeAlreadyUsed : null;
  }
  const keyed = t[`err_${code}` as keyof typeof t];
  return typeof keyed === "string" && keyed ? keyed : null;
}

/** Frontend-only promo toasts — never use API client_message for copy. */
export function showPromocodeOutcomeToast(
  locale: Locale,
  result: PromoCodeRedeemResult,
  code: string,
): void {
  if (result.outcome === "throttled") {
    return;
  }
  const t = dictionaries[locale];
  const amount = result.stars_credited;
  const message =
    typeof t.promocodeSuccessAmount === "string" && t.promocodeSuccessAmount
      ? t.promocodeSuccessAmount.replace("{amount}", amount)
      : t.promocodeSuccess;
  showToast(message, "success", 4500, `promocode:ok:${code}:${Date.now()}`, true);
}

export function showPromocodeErrorToast(error: unknown, locale: Locale): boolean {
  if (!(error instanceof ClientApiError)) {
    return false;
  }
  if (error.code === "RATE_LIMITED") {
    return true;
  }
  const message = promoToastMessage(error.code, locale);
  if (!message) {
    return false;
  }
  const kind = error.code === "PROMO_CODE_ALREADY_USED" ? "info" : "error";
  showToast(message, kind, 4500, `promocode:err:${error.code}:${Date.now()}`, true);
  return true;
}

export function isPromocodeClientError(error: unknown): boolean {
  return error instanceof ClientApiError && PROMO_ERROR_CODES.has(error.code);
}