"use client";

import { CreditCard, DownloadSimple } from "@phosphor-icons/react";
import { useEffect, useLayoutEffect, useState, type ReactNode } from "react";

import { useAuth } from "@/components/auth-provider";
import { StarPayLogo } from "@/components/icons/starpay-logo";
import { TelegramIcon } from "@/components/icons/telegram-icon";
import { OfferLottie } from "@/components/offer/offer-lottie";
import { useLocaleContext } from "@/components/locale-provider";
import { LocalizedLink, useLocalizedRouter } from "@/components/ui/localized-link";
import { STARPAY_LEGAL } from "@/content/legal/operator";
import { cn } from "@/lib/cn";
import { dictionaries } from "@/lib/i18n";
import type { OfferServerData } from "@/lib/landing-server-data";
import { normalizeExternalUrl } from "@/lib/navigation/external-links";
import { offerBotStartUrl } from "@/lib/offer-bot-link";
import { isInstalledPwa } from "@/lib/pwa-display";
import {
  captureInstallPrompt,
  detectInstallPlatform,
  rememberInstallSourceFromSearch,
  requestInstallFromGesture,
} from "@/lib/pwa-install";

import "./offer-taplink.css";

const SPARKLE_PATH =
  "M12 0C12 6.627 17.373 12 24 12C17.373 12 12 17.373 12 24C12 17.373 6.627 12 0 12C6.627 12 12 6.627 12 0Z";

const CTA_SPARKLES = [
  "top-[18%] left-[8%] h-[1.1rem] w-[1.1rem] text-white offer-cta-sparkle",
  "bottom-[20%] right-[8%] h-[0.9rem] w-[0.9rem] text-white/90 offer-cta-sparkle-delay-2",
  "top-[25%] right-[25%] h-[0.6rem] w-[0.6rem] text-white/80 offer-cta-sparkle-delay-1",
  "bottom-[15%] left-[22%] h-[0.4rem] w-[0.4rem] text-white/70 offer-cta-sparkle-delay-3",
] as const;

const CARD_FOCUS =
  "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring";

function PaymentLogo({
  lightSrc,
  darkSrc,
  alt,
}: {
  lightSrc: string;
  darkSrc: string;
  alt: string;
}) {
  return (
    <span className="offer-pay-logo flex h-12 items-center justify-center rounded-xl bg-surface-elevated px-3 [box-shadow:var(--nav-float-shadow)]">
      <img src={lightSrc} alt={alt} width={72} height={20} decoding="async" className="h-5 w-auto object-contain dark:hidden" draggable={false} />
      <img src={darkSrc} alt="" width={72} height={20} decoding="async" className="hidden h-5 w-auto object-contain dark:block" draggable={false} />
    </span>
  );
}

function ProductLink({
  href,
  ariaLabel,
  className,
  children,
}: {
  href: string;
  ariaLabel: string;
  className?: string;
  children: ReactNode;
}) {
  const external = href.startsWith("http");
  if (external) {
    return (
      <a href={href} aria-label={ariaLabel} className={className} rel="noopener noreferrer">
        {children}
      </a>
    );
  }
  return (
    <LocalizedLink href={href} aria-label={ariaLabel} className={className}>
      {children}
    </LocalizedLink>
  );
}

export function OfferTaplinkPage({
  serverData,
  install = false,
}: {
  serverData: OfferServerData;
  install?: boolean;
}) {
  const { locale } = useLocaleContext();
  const { publicConfig } = useAuth();
  const router = useLocalizedRouter();
  const t = dictionaries[locale];
  const botUsername = publicConfig?.bot_username ?? serverData.config?.bot_username;
  const supportUrl =
    normalizeExternalUrl(publicConfig?.support_url ?? serverData.config?.support_url) ??
    `https://t.me/${STARPAY_LEGAL.supportTelegram.replace(/^@/, "")}`;
  const [installHint, setInstallHint] = useState(false);
  const [iosInstall, setIosInstall] = useState(false);

  const ctaHref = offerBotStartUrl(botUsername, "premium") ?? "/shop";

  useLayoutEffect(() => {
    if (!install) return;
    if (detectInstallPlatform() === "ios") {
      setIosInstall(true);
      setInstallHint(true);
    }
  }, [install]);

  useEffect(() => {
    if (!install) return;
    rememberInstallSourceFromSearch(window.location.search);
    captureInstallPrompt();
    if (isInstalledPwa()) {
      router.replace("/shop");
      return;
    }
    const onInstalled = () => {
      router.replace("/shop");
    };
    window.addEventListener("appinstalled", onInstalled);
    return () => {
      window.removeEventListener("appinstalled", onInstalled);
    };
  }, [install, router]);

  return (
    <div className="landing-shell offer-shell relative flex min-h-dvh w-full items-stretch justify-center overflow-x-clip px-0 py-0 text-foreground sm:items-center sm:px-6 sm:py-6">
      <div className="offer-shell-grid pointer-events-none absolute inset-0" />
      <div className="offer-shell-wash pointer-events-none absolute inset-x-0 top-0 h-[55%]" />
      <main
        className={cn(
          "offer-frame relative z-10 flex w-full max-w-[420px] flex-col px-5 py-5 sm:px-6 sm:py-6",
          install && "justify-center sm:justify-start",
        )}
      >
        <header className="offer-enter-fade flex justify-center">
          <div className="flex items-center gap-2.5">
            <StarPayLogo className="h-10 w-10" />
            <span className="text-[19px] font-semibold tracking-tight text-foreground">StarPay</span>
          </div>
        </header>

        <section className="offer-enter-fade offer-enter-delay-160 pt-5 text-center">
          <h1 className="text-balance text-[clamp(28px,8.2vw,35px)] font-bold leading-[1.12] tracking-tight text-foreground">
            {install ? (
              <>
                {t.pwaInstallTitleLead}{" "}
                <span className="text-primary">{t.pwaInstallTitleAccent}</span>
              </>
            ) : (
              <>
                {t.offerHeroLead}
                <span className="text-primary"> {t.offerHeroLeadAccent}</span>
                <br />
                {t.offerHeroMiddle}
                <br />
                <span className="text-primary">{t.offerHeroAccent}</span>
              </>
            )}
          </h1>
        </section>

        {install ? null : (
          <section className="mt-5 grid w-full grid-cols-3 grid-rows-2 gap-2.5">
            <ProductLink
              href="/premium"
              ariaLabel={t.offerPremiumAria}
              className={cn(
                "offer-product-card offer-card-premium offer-enter-scale offer-enter-delay-180 group relative col-span-2 row-span-2 flex min-h-[13.5rem] flex-col justify-between overflow-hidden rounded-2xl p-5",
                CARD_FOCUS,
              )}
            >
              <span className="pointer-events-none absolute -right-16 -top-16 h-40 w-40 rounded-full bg-[#2AABEE]/15 blur-2xl" />
              <span className="offer-card-title-premium relative text-[13px] font-bold uppercase tracking-[0.12em]">
                {t.offerPremium}
              </span>
              <span className="relative my-3 flex flex-1 items-center justify-center">
                <OfferLottie
                  src="/offer/premium.json"
                  className="offer-product-art offer-product-art-premium h-[7.5rem] w-[7.5rem] group-hover:scale-105 group-hover:-rotate-3"
                />
              </span>
              <span className="relative">
                <span className={cn("offer-premium-line", locale === "ru" && "offer-premium-line-ru", locale === "uz" && "offer-premium-line-uz")}>
                  {t.offerPremiumLine}
                </span>
              </span>
            </ProductLink>

            <ProductLink
              href="/stars"
              ariaLabel={t.offerStarsAria}
              className={cn(
                "offer-product-card offer-card-stars offer-enter-scale offer-enter-delay-260 group flex flex-col items-center justify-center gap-2.5 overflow-hidden rounded-2xl p-3",
                CARD_FOCUS,
              )}
            >
              <OfferLottie
                src="/offer/stars.json"
                className="offer-product-art h-14 w-14 group-hover:scale-110"
              />
              <span className="offer-card-title-stars text-[clamp(12px,3.5vw,14px)] font-bold uppercase tracking-[0.06em]">
                {t.offerStars}
              </span>
            </ProductLink>

            <ProductLink
              href="/gifts"
              ariaLabel={t.offerGiftsAria}
              className={cn(
                "offer-product-card offer-card-gifts offer-enter-scale offer-enter-delay-340 group flex flex-col items-center justify-center gap-2.5 overflow-hidden rounded-2xl p-3",
                CARD_FOCUS,
              )}
            >
              <OfferLottie
                src="/offer/gifts.json"
                className="offer-product-art h-[4.5rem] w-[4.5rem] group-hover:scale-110"
              />
              <span className="offer-card-title-gifts text-[clamp(12px,3.5vw,14px)] font-bold uppercase tracking-[0.06em]">
                {t.offerGifts}
              </span>
            </ProductLink>
          </section>
        )}

        {install ? null : (
          <section className="offer-enter-fade offer-enter-delay-400 mt-4 w-full">
            <div className="flex items-center gap-2 text-[13px] font-semibold text-muted-foreground">
              <CreditCard className="h-4 w-4 shrink-0 text-primary" aria-hidden />
              <span className="uppercase tracking-wide">{t.offerPayTitle}</span>
            </div>
            <div className="mt-3 grid grid-cols-2 gap-2.5">
              <PaymentLogo
                lightSrc="/images/payments/click-light.svg"
                darkSrc="/images/payments/click.svg"
                alt="Click"
              />
              <PaymentLogo
                lightSrc="/images/payments/payme-light.svg"
                darkSrc="/images/payments/payme.svg"
                alt="Payme"
              />
            </div>
          </section>
        )}

        <div className="mt-4">
          {install && iosInstall ? null : install ? (
            <button
              type="button"
              aria-label={t.pwaInstallCta}
              className={cn(
                "offer-cta offer-enter-fade offer-enter-delay-460 relative flex min-h-12 w-full items-center justify-center gap-2 overflow-hidden rounded-2xl bg-primary px-5 py-4 text-[17px] font-semibold text-primary-foreground [box-shadow:0_10px_30px_-8px_color-mix(in_srgb,var(--primary)_60%,transparent)] hover:bg-primary-hover",
                CARD_FOCUS,
              )}
              onClick={() => {
                void requestInstallFromGesture().then((result) => {
                  if (result !== "prompted") setInstallHint(true);
                });
              }}
            >
              <span className="pointer-events-none absolute inset-0 overflow-hidden rounded-2xl">
                <span className="offer-cta-shine absolute inset-0 w-[60%] bg-gradient-to-r from-transparent via-white/80 to-transparent" />
              </span>
              {CTA_SPARKLES.map((sparkleClass) => (
                <svg
                  key={sparkleClass}
                  aria-hidden
                  viewBox="0 0 24 24"
                  fill="currentColor"
                  className={cn(
                    "pointer-events-none absolute z-20 [filter:drop-shadow(0_0_2px_rgba(255,255,255,0.6))]",
                    sparkleClass,
                  )}
                >
                  <path d={SPARKLE_PATH} />
                </svg>
              ))}
              <DownloadSimple className="relative z-10 h-5 w-5" weight="bold" aria-hidden />
              <span className="relative z-10">{t.pwaInstallCta}</span>
            </button>
          ) : (
            <ProductLink
              href={ctaHref}
              ariaLabel={t.offerCta}
              className={cn(
                "offer-cta offer-enter-fade offer-enter-delay-460 relative flex min-h-12 w-full items-center justify-center gap-2 overflow-hidden rounded-2xl bg-[#2AABEE] px-5 py-4 text-[17px] font-semibold text-white [box-shadow:0_10px_30px_-8px_rgba(42,171,238,0.6)] hover:bg-[#1E96DA]",
                CARD_FOCUS,
              )}
            >
              <span className="pointer-events-none absolute inset-0 overflow-hidden rounded-2xl">
                <span className="offer-cta-shine absolute inset-0 w-[60%] bg-gradient-to-r from-transparent via-white/80 to-transparent" />
              </span>
              {CTA_SPARKLES.map((sparkleClass) => (
                <svg
                  key={sparkleClass}
                  aria-hidden
                  viewBox="0 0 24 24"
                  fill="currentColor"
                  className={cn(
                    "pointer-events-none absolute z-20 [filter:drop-shadow(0_0_2px_rgba(255,255,255,0.6))]",
                    sparkleClass,
                  )}
                >
                  <path d={SPARKLE_PATH} />
                </svg>
              ))}
              <TelegramIcon className="relative z-10 h-5 w-5" color="currentColor" />
              <span className="relative z-10">{t.offerCta}</span>
            </ProductLink>
          )}
          {install && installHint ? (
            <p className={cn("text-center text-[13px] leading-relaxed text-muted-foreground", iosInstall ? "mt-0" : "mt-3")}>
              {iosInstall ? t.pwaInstallHintIos : t.pwaInstallHint}
            </p>
          ) : null}
        </div>

        {install ? null : (
          <nav
            className="mt-4 flex w-full flex-wrap justify-center gap-x-4 gap-y-1 text-[13px] text-muted-foreground"
            aria-label={t.offerNavAria}
          >
            <LocalizedLink href="/#landing-pricing" className="hover:text-foreground">
              {t.offerNavPrices}
            </LocalizedLink>
            <LocalizedLink href="/legal/terms" className="hover:text-foreground">
              {t.offerNavTerms}
            </LocalizedLink>
            <LocalizedLink href="/legal/privacy" className="hover:text-foreground">
              {t.offerNavPrivacy}
            </LocalizedLink>
            <a href={supportUrl} className="hover:text-foreground" rel="noopener noreferrer">
              {t.offerNavHelp}
            </a>
          </nav>
        )}
      </main>
    </div>
  );
}
