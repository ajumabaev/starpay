import { formatDecimal } from "@/lib/numbers";

export function formatAmount(
  value: string | number | undefined | null,
  maximumFractionDigits = 4,
): string {
  const n = Number(value ?? 0);
  if (!Number.isFinite(n)) return "0";
  return formatDecimal(n, maximumFractionDigits);
}

/** Stars are whole units — truncate so a displayed balance is never larger than the real one. */
const CRYPTO_DISPLAY_DECIMALS = 0;

/**
 * Reward / Stars amounts (balances, rewards, order quantities).
 * Truncates instead of rounding so displayed balance is never inflated.
 */
export function formatCrypto(value: string | number | undefined | null): string {
  const n = Number(value ?? 0);
  if (!Number.isFinite(n)) return "0";
  const factor = 10 ** CRYPTO_DISPLAY_DECIMALS;
  const truncated =
    CRYPTO_DISPLAY_DECIMALS === 0 ? Math.trunc(n) : Math.trunc(n * factor) / factor;
  return formatAmount(truncated, CRYPTO_DISPLAY_DECIMALS);
}

/** Exact (ungrouped, truncated) value for prefilling amount inputs. */
export function cryptoInputValue(
  value: string | number | undefined | null,
  decimals = 0,
): string {
  const n = Number(value ?? 0);
  if (!Number.isFinite(n) || n <= 0) return "";
  if (decimals <= 0) return String(Math.trunc(n));
  const factor = 10 ** decimals;
  return String(Math.trunc(n * factor) / factor);
}

export function formatFiat(value: string | number | undefined | null, currency?: string): string {
  const digits = currency === "UZS" ? 0 : 2;
  return formatAmount(value, digits);
}

export function shortAddress(address: string, head = 6, tail = 4): string {
  const value = address.trim();
  if (value.length <= head + tail + 1) return value;
  return `${value.slice(0, head)}…${value.slice(-tail)}`;
}

/** Middle-ellipsis for long Telegram usernames (copy still uses the full handle). */
export function shortUsername(username: string, head = 6, tail = 4): string {
  const value = username.trim().replace(/^@/, "");
  if (value.length <= head + tail) return value;
  return `${value.slice(0, head)}…${value.slice(-tail)}`;
}
