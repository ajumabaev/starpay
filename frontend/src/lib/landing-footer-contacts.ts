import { STARPAY_LEGAL } from "@/content/legal/operator";
import { normalizeExternalUrl } from "@/lib/navigation/external-links";
import { telegramBotUrl } from "@/lib/telegram-bot-link";

export type LandingFooterContacts = {
  telegram: string | null;
  instagram: string | null;
  email: string | null;
};

function resolveEmail(supportUrl: string | null | undefined): string | null {
  const support = normalizeExternalUrl(supportUrl);
  if (!support) return null;
  const lower = support.toLowerCase();
  if (lower.startsWith("mailto:")) return support;
  if (lower.includes("t.me/") || lower.includes("telegram.")) return null;
  if (support.includes("@")) return `mailto:${support.replace(/^mailto:/i, "")}`;
  return null;
}

/** Footer social / contact targets (env + public config). */
function isTelegramUrl(url: string): boolean {
  return /t\.me|telegram\./i.test(url);
}

export function resolveLandingFooterContacts({
  botUsername,
  communityUrl,
  supportUrl,
}: {
  botUsername?: string | null;
  communityUrl?: string | null;
  supportUrl?: string | null;
}): LandingFooterContacts {
  const support = normalizeExternalUrl(supportUrl);
  const telegram =
    normalizeExternalUrl(communityUrl) ??
    (support && isTelegramUrl(support) ? support : null) ??
    normalizeExternalUrl(telegramBotUrl(botUsername));
  const instagram =
    normalizeExternalUrl(process.env.NEXT_PUBLIC_LANDING_INSTAGRAM_URL) ??
    STARPAY_LEGAL.instagramUrl;
  const emailFromEnv = (() => {
    const raw = process.env.NEXT_PUBLIC_LANDING_EMAIL?.trim();
    if (!raw) return null;
    return raw.toLowerCase().startsWith("mailto:") ? raw : `mailto:${raw}`;
  })();

  const email =
    resolveEmail(supportUrl) ?? emailFromEnv ?? `mailto:${STARPAY_LEGAL.supportEmail}`;

  return { telegram, instagram, email };
}