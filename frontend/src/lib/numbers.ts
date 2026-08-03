/** International (en-US) number formatting — consistent across the app regardless of UI locale. */
export const NUMBER_LOCALE = "en-US";

export function formatNumber(value: number, options?: Intl.NumberFormatOptions): string {
  if (!Number.isFinite(value)) return "0";
  return new Intl.NumberFormat(NUMBER_LOCALE, options).format(value);
}

export function formatDecimal(value: number, maximumFractionDigits = 2): string {
  return formatNumber(value, {
    minimumFractionDigits: 0,
    maximumFractionDigits,
  });
}

export function formatInteger(value: number): string {
  return formatNumber(Math.round(value), { maximumFractionDigits: 0 });
}

function trimLeadingZeros(digits: string): string {
  if (!digits) return "";
  return digits.replace(/^0+/, "") || "0";
}

function formatIntegerDigits(digits: string): string {
  if (!digits) return "";
  return formatNumber(Number(trimLeadingZeros(digits)), { maximumFractionDigits: 0 });
}

/** Integer-only input with thousands separators (UZS). */
export function applyIntegerInput(raw: string): string {
  const digits = raw.replace(/\D/g, "");
  if (!digits) return "";
  return formatIntegerDigits(digits);
}

/** Decimal input with thousands separators and a fixed fraction limit. */
export function applyDecimalInput(raw: string, maxDecimals: number): string {
  const normalized = raw.replace(/,/g, "");
  let filtered = "";
  let hasSeparator = false;

  for (const char of normalized) {
    if (char >= "0" && char <= "9") {
      filtered += char;
    } else if (char === "." && !hasSeparator) {
      filtered += ".";
      hasSeparator = true;
    }
  }

  const dotIndex = filtered.indexOf(".");

  if (dotIndex === -1) {
    if (!filtered) return "";
    return formatIntegerDigits(trimLeadingZeros(filtered));
  }

  const intDigits = trimLeadingZeros(filtered.slice(0, dotIndex));
  const decDigits = filtered.slice(dotIndex + 1).slice(0, maxDecimals);
  const trailingDot = filtered.endsWith(".");
  const formattedInt = intDigits ? formatIntegerDigits(intDigits) : "0";

  if (trailingDot && decDigits.length === 0) {
    return `${formattedInt}.`;
  }

  if (decDigits.length === 0) {
    return formattedInt;
  }

  return `${formattedInt}.${decDigits}`;
}
