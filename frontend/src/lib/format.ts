import { formatDecimal } from "@/lib/numbers";

export function formatAmount(
  value: string | number | undefined | null,
  maximumFractionDigits = 4,
): string {
  const n = Number(value ?? 0);
  if (!Number.isFinite(n)) return "0";
  return formatDecimal(n, maximumFractionDigits);
}

export function formatCrypto(value: string | number | undefined | null): string {
  return formatAmount(value, 9);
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
