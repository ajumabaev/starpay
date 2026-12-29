"use client";

import { EnvelopeSimple, InstagramLogo, TelegramLogo } from "@phosphor-icons/react";
import { useMemo } from "react";

import { LandingFooterWordmark } from "@/components/landing/landing-footer-wordmark";
import { LandingReveal, LandingRevealGroup, LandingRevealItem } from "@/components/landing/landing-reveal";
import { landingContainerClass } from "@/components/landing/landing-layout";
import { LandingAnchor } from "@/components/landing/landing-anchor";
import { LANDING_PRODUCT_NAV, LANDING_SECTION_NAV } from "@/components/landing/landing-nav";
import { LocalizedLink } from "@/components/ui/localized-link";
import { cn } from "@/lib/cn";
import { resolveLandingFooterContacts } from "@/lib/landing-footer-contacts";
import { dictionaries, type Locale } from "@/lib/i18n";

const LEGAL_LINKS = [
  { key: "landingFooterTerms" as const, href: "/legal/terms" },
  { key: "landingFooterPrivacy" as const, href: "/legal/privacy" },
  { key: "landingFooterCookies" as const, href: "/legal/cookies" },
  { key: "landingFooterRefunds" as const, href: "/legal/refunds" },
] as const;

const CONTACT_ICONS = [
  {
    id: "telegram" as const,
    Icon: TelegramLogo,
    ariaKey: "landingFooterContactTelegramAria" as const,
  },
  {
    id: "instagram" as const,
    Icon: InstagramLogo,
    ariaKey: "landingFooterContactInstagramAria" as const,
  },
  {
    id: "email" as const,
    Icon: EnvelopeSimple,
    ariaKey: "landingFooterContactEmailAria" as const,
  },
] as const;

export function LandingFooter({
  locale,
  botUsername,
  communityUrl,
  supportUrl,
  className,
}: {
  locale: Locale;
  botUsername?: string | null;
  communityUrl?: string | null;
  supportUrl?: string | null;
  className?: string;
}) {
  const t = dictionaries[locale];
  const year = new Date().getFullYear();

  const contacts = useMemo(
    () => resolveLandingFooterContacts({ botUsername, communityUrl, supportUrl }),
    [botUsername, communityUrl, supportUrl],
  );

  return (
    <footer
      id="landing-footer"
      className={cn(
        "landing-footer border-t border-white/[0.06] pb-10 pt-14 sm:pb-12 sm:pt-16 lg:pt-20",
        className,
      )}
    >
      <div className={landingContainerClass}>
        <ButtonColumns locale={locale} t={t} contacts={contacts} />
      </div>

      <LandingReveal>
        <LandingFooterWordmark homeAria={t.landingLogoAria} />
      </LandingReveal>

      <div className={landingContainerClass}>
        <div className="flex flex-col gap-4 border-t border-white/[0.06] pt-8 sm:flex-row sm:flex-wrap sm:items-center sm:justify-between sm:gap-6 sm:pt-10">
            <p className="text-xs text-muted-foreground">
              {t.landingFooterCopyright.replace("{year}", String(year))}
            </p>
            <nav
              className="flex flex-col gap-2 sm:flex-row sm:flex-wrap sm:items-center sm:gap-x-5 sm:gap-y-2"
              aria-label={t.landingFooterLegalAria}
            >
              <LocalizedLink
                href="/install"
                prefetch={false}
                className="text-xs text-muted-foreground hover:text-foreground hover:underline"
              >
                {t.landingFooterInstall}
              </LocalizedLink>
              {LEGAL_LINKS.map(({ key, href }) => (
                <LocalizedLink
                  key={key}
                  href={href}
                  prefetch
                  className="text-xs text-muted-foreground hover:text-foreground hover:underline"
                >
                  {t[key]}
                </LocalizedLink>
              ))}
            </nav>
        </div>
      </div>
    </footer>
  );
}

function ButtonColumns({
  locale,
  t,
  contacts,
}: {
  locale: Locale;
  t: Record<string, string>;
  contacts: ReturnType<typeof resolveLandingFooterContacts>;
}) {
  const contactItems = CONTACT_ICONS.map(({ id, Icon, ariaKey }) => ({
    id,
    href: contacts[id],
    Icon,
    aria: t[ariaKey],
  }));

  return (
    <LandingRevealGroup className="grid gap-8 sm:grid-cols-2 lg:grid-cols-3 lg:gap-10">
      <LandingRevealItem>
        <FooterLinkList
          title={t.landingFooterNavTitle}
          items={LANDING_SECTION_NAV.map(({ key, targetId }) => ({
            label: t[key],
            targetId,
          }))}
        />
      </LandingRevealItem>
      <LandingRevealItem>
        <FooterLinkList
          title={t.landingFooterProductsTitle}
          items={LANDING_PRODUCT_NAV.map(({ key, targetId }) => ({
            label: t[key],
            targetId,
          }))}
        />
      </LandingRevealItem>
      <LandingRevealItem className="sm:col-span-2 lg:col-span-1">
        <FooterContactsColumn title={t.landingFooterContactsTitle} items={contactItems} />
      </LandingRevealItem>
    </LandingRevealGroup>
  );
}

function FooterContactsColumn({
  title,
  items,
  className,
}: {
  title: string;
  items: {
    id: string;
    href: string | null;
    Icon: (typeof CONTACT_ICONS)[number]["Icon"];
    aria: string;
  }[];
  className?: string;
}) {
  const shellClass =
    "inline-flex h-10 w-10 items-center justify-center rounded-full bg-surface-elevated text-foreground";

  return (
    <div className={className}>
      <p className="text-xs font-semibold uppercase tracking-[0.16em] text-primary">{title}</p>
      <div className="mt-4 flex flex-wrap gap-2.5">
        {items.map(({ id, href, Icon, aria }) =>
          href ? (
            <a
              key={id}
              href={href}
              target={id === "email" ? undefined : "_blank"}
              rel={id === "email" ? undefined : "noopener noreferrer"}
              className={cn(
                shellClass,
                "hover:bg-surface-hover focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
              )}
              aria-label={aria}
            >
              <Icon size={20} weight="regular" aria-hidden />
            </a>
          ) : (
            <span key={id} className={shellClass} aria-label={aria}>
              <Icon size={20} weight="regular" aria-hidden />
            </span>
          ),
        )}
      </div>
    </div>
  );
}

const footerNavItemClass =
  "text-sm text-foreground/90 hover:text-foreground hover:underline";

function FooterLinkList({
  title,
  items,
  className,
}: {
  title: string;
  items: { label: string; targetId: string }[];
  className?: string;
}) {
  return (
    <div className={className}>
      <p className="text-xs font-semibold uppercase tracking-[0.16em] text-primary">{title}</p>
      <ul className="mt-4 flex flex-col gap-2.5">
        {items.map((item) => (
          <li key={item.targetId}>
            <LandingAnchor targetId={item.targetId} className={footerNavItemClass}>
              {item.label}
            </LandingAnchor>
          </li>
        ))}
      </ul>
    </div>
  );
}