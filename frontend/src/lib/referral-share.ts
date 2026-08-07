import { writeClipboard } from "@/lib/copy";
import type { Locale } from "@/lib/i18n";
import { dictionaries } from "@/lib/i18n";

let shareInFlight = false;

export function buildReferralShareBody(locale: Locale): string {
  return dictionaries[locale].referralShareMessage;
}

export function buildReferralShareText(locale: Locale, inviteLink: string): string {
  return `${buildReferralShareBody(locale)}\n\n${inviteLink}`;
}

/** Bot deep-link without ?start= — used as Telegram's `url` so the invite stays at the bottom of `text`. */
function telegramShareLandingUrl(inviteLink: string): string {
  try {
    const parsed = new URL(inviteLink);
    parsed.search = "";
    parsed.hash = "";
    return parsed.toString().replace(/\/$/, "");
  } catch {
    return inviteLink;
  }
}

function buildTelegramShareUrl(inviteLink: string, body: string): string {
  // Telegram's share sheet surfaces `url` above `text`. Keep the real invite
  // link only at the bottom of `text`; pass a bare bot landing as `url`.
  const params = new URLSearchParams({
    url: telegramShareLandingUrl(inviteLink),
    text: `${body}\n\n${inviteLink}`,
  });
  return `https://t.me/share/url?${params.toString()}`;
}

export type ReferralShareResult = "telegram" | "native" | "clipboard" | "busy" | "failed";

export async function shareReferralLink(
  locale: Locale,
  inviteLink: string,
): Promise<ReferralShareResult> {
  if (!inviteLink) return "failed";
  if (shareInFlight) return "busy";

  shareInFlight = true;
  const release = () => {
    window.setTimeout(() => {
      shareInFlight = false;
    }, 700);
  };

  try {
    const body = buildReferralShareBody(locale);
    const shareUrl = buildTelegramShareUrl(inviteLink, body);
    const tg = window.Telegram?.WebApp;

    if (tg?.openTelegramLink) {
      tg.openTelegramLink(shareUrl);
      return "telegram";
    }

    if (tg?.openLink) {
      tg.openLink(shareUrl);
      return "telegram";
    }

    if (typeof navigator.share === "function") {
      await navigator.share({
        title: "StarPay",
        text: buildReferralShareText(locale, inviteLink),
      });
      return "native";
    }

    await writeClipboard(buildReferralShareText(locale, inviteLink));
    return "clipboard";
  } catch {
    return "failed";
  } finally {
    release();
  }
}
