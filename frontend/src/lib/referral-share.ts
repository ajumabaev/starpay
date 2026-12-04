import { writeClipboard } from "@/lib/copy";
import type { Locale } from "@/lib/i18n";
import { dictionaries } from "@/lib/i18n";
import { isTelegramMiniApp } from "@/lib/telegram-webapp";

let shareInFlight = false;

export function buildReferralShareBody(locale: Locale): string {
  return dictionaries[locale].referralShareMessage;
}

/** Full share text: body + invite on the next line (no blank gap). */
export function buildReferralShareText(locale: Locale, inviteLink: string): string {
  return `${buildReferralShareBody(locale)}\n${inviteLink}`;
}

function buildTelegramShareUrl(locale: Locale, inviteLink: string): string {
  // Only `text` — Telegram always prepends `url` above the message, which
  // would duplicate a t.me link at the top. Keep the invite at the end only.
  const params = new URLSearchParams({
    text: buildReferralShareText(locale, inviteLink),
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
    if (isTelegramMiniApp()) {
      const shareUrl = buildTelegramShareUrl(locale, inviteLink);
      const tg = window.Telegram?.WebApp;

      if (tg?.openTelegramLink) {
        tg.openTelegramLink(shareUrl);
        return "telegram";
      }

      if (tg?.openLink) {
        tg.openLink(shareUrl);
        return "telegram";
      }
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
