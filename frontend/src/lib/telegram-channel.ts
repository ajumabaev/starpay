import { normalizeExternalUrl } from "@/lib/navigation/external-links";

/** Prefer Telegram WebApp link openers for t.me URLs; otherwise open in a new tab. */
export function openTelegramContactLink(url: string): void {
  const cleaned = url.trim();
  if (!cleaned) return;
  const tg = typeof window !== "undefined" ? window.Telegram?.WebApp : undefined;
  if (tg?.openTelegramLink && /(?:^|\.)t\.me\//i.test(cleaned)) {
    try {
      tg.openTelegramLink(cleaned);
      return;
    } catch {
      /* fallthrough */
    }
  }
  if (tg?.openLink) {
    try {
      tg.openLink(cleaned);
      return;
    } catch {
      /* fallthrough */
    }
  }
  window.open(cleaned, "_blank", "noopener,noreferrer");
}

export function normalizeTelegramChannelUrl(url: string | null | undefined): string | null {
  const normalized = normalizeExternalUrl(url);
  if (!normalized) return null;
  try {
    const withProto = normalized.includes("://") ? normalized : `https://${normalized}`;
    const parsed = new URL(withProto);
    const host = parsed.hostname.replace(/^www\./, "").toLowerCase();
    if (host === "t.me" || host === "telegram.me" || host === "telegram.dog") {
      return `https://t.me${parsed.pathname}${parsed.search}`;
    }
  } catch {
    /* ignore */
  }
  return normalized;
}
