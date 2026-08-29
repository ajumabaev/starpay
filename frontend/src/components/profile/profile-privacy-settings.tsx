"use client";

import { CaretDown, ShieldCheck } from "@phosphor-icons/react";
import { useEffect, useRef, useState } from "react";

import { useAuth, type Me } from "@/components/auth-provider";
import { apiFetch } from "@/lib/api";
import { showApiErrorToast } from "@/lib/api-errors";
import { cn } from "@/lib/cn";
import { dictionaries } from "@/lib/i18n";

export type PrivacyField =
  | "privacy_show_leaderboard"
  | "privacy_show_purchases_stars"
  | "privacy_show_purchases_premium"
  | "privacy_show_purchases_gifts"
  | "privacy_show_purchases_nft";

export const PRIVACY_FIELDS: PrivacyField[] = [
  "privacy_show_leaderboard",
  "privacy_show_purchases_stars",
  "privacy_show_purchases_premium",
  "privacy_show_purchases_gifts",
  "privacy_show_purchases_nft",
];

export const PRIVACY_CHANNEL_FIELDS: PrivacyField[] = [
  "privacy_show_purchases_stars",
  "privacy_show_purchases_premium",
  "privacy_show_purchases_gifts",
  "privacy_show_purchases_nft",
];

type PrivacyPatch = Partial<
  Pick<
    Me,
    | "privacy_transparent"
    | "privacy_show_channel"
    | "privacy_show_leaderboard"
    | "privacy_show_purchases_stars"
    | "privacy_show_purchases_premium"
    | "privacy_show_purchases_gifts"
    | "privacy_show_purchases_nft"
  >
>;

function readPrivacy(user: Me | null, pending: PrivacyPatch) {
  return {
    transparent: pending.privacy_transparent ?? user?.privacy_transparent ?? true,
    channelEnabled: pending.privacy_show_channel ?? user?.privacy_show_channel ?? true,
    leaderboard: pending.privacy_show_leaderboard ?? user?.privacy_show_leaderboard ?? true,
    stars: pending.privacy_show_purchases_stars ?? user?.privacy_show_purchases_stars ?? true,
    premium: pending.privacy_show_purchases_premium ?? user?.privacy_show_purchases_premium ?? true,
    gifts: pending.privacy_show_purchases_gifts ?? user?.privacy_show_purchases_gifts ?? true,
    nft: pending.privacy_show_purchases_nft ?? user?.privacy_show_purchases_nft ?? true,
  };
}

function PrivacySwitch({
  label,
  checked,
  disabled,
  onChange,
}: {
  label: string;
  checked: boolean;
  disabled: boolean;
  onChange: () => void;
}) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={checked}
      aria-label={label}
      disabled={disabled}
      onClick={onChange}
      className={cn(
        "relative h-7 w-12 shrink-0 rounded-full transition",
        "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
        "disabled:opacity-60",
        checked ? "bg-primary" : "bg-surface-elevated",
      )}
    >
      <span
        className={cn(
          "absolute top-0.5 h-6 w-6 rounded-full bg-white transition-[left]",
          checked ? "left-[22px]" : "left-0.5",
        )}
      />
    </button>
  );
}

function PrivacyDetailRow({
  label,
  checked,
  disabled,
  onChange,
}: {
  label: string;
  checked: boolean;
  disabled: boolean;
  onChange: () => void;
}) {
  return (
    <div
      className={cn(
        "flex min-h-14 items-center gap-4 px-4 py-3",
        disabled && "pointer-events-none",
      )}
    >
      <div className="min-w-0 flex-1">
        <p className="text-sm font-medium text-foreground">{label}</p>
      </div>
      <PrivacySwitch label={label} checked={checked} disabled={disabled} onChange={onChange} />
    </div>
  );
}

/** Privacy block: master transparent toggle + expandable per-field toggles. */
export function ProfilePrivacySettingsGroup({
  defaultExpanded = false,
}: {
  defaultExpanded?: boolean;
}) {
  const { locale, user, updateMe } = useAuth();
  const t = dictionaries[locale];
  const [pending, setPending] = useState<PrivacyPatch>({});
  const [expanded, setExpanded] = useState(defaultExpanded);
  const [channelExpanded, setChannelExpanded] = useState(false);
  const inFlightRef = useRef(false);

  useEffect(() => {
    if (!expanded) setChannelExpanded(false);
  }, [expanded]);

  const privacy = readPrivacy(user, pending);
  const detailsDisabled = !privacy.transparent;
  const channelItemsDisabled = detailsDisabled || !privacy.channelEnabled;

  const patchPrivacy = async (body: PrivacyPatch) => {
    if (inFlightRef.current) return;
    inFlightRef.current = true;
    setPending((current) => ({ ...current, ...body }));
    try {
      const me = await apiFetch<Me>("/me", {
        method: "PATCH",
        body: JSON.stringify(body),
        skipAuthRefresh: true,
      });
      updateMe(me);
    } catch (error) {
      showApiErrorToast(error, locale);
    } finally {
      setPending({});
      inFlightRef.current = false;
    }
  };

  const channelRows: { field: PrivacyField; label: string; checked: boolean }[] = [
    { field: "privacy_show_purchases_stars", label: t.productStars, checked: privacy.stars },
    { field: "privacy_show_purchases_premium", label: t.productPremium, checked: privacy.premium },
    { field: "privacy_show_purchases_gifts", label: t.productGifts, checked: privacy.gifts },
    { field: "privacy_show_purchases_nft", label: t.productNfts, checked: privacy.nft },
  ];

  const toggleExpanded = () => setExpanded((open) => !open);
  const toggleChannelExpanded = () => setChannelExpanded((open) => !open);

  return (
    <div className="overflow-hidden rounded-[16px] bg-surface">
      <div className="flex h-[72px] w-full items-center gap-3 px-4 text-sm font-medium text-foreground">
        <button
          type="button"
          onClick={toggleExpanded}
          className={cn(
            "flex min-w-0 flex-1 items-center gap-3 text-left",
            "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring",
          )}
        >
          <span
            className="flex h-11 w-11 shrink-0 items-center justify-center rounded-full bg-surface-elevated text-primary"
            aria-hidden
          >
            <ShieldCheck className="h-[22px] w-[22px]" weight="regular" />
          </span>
          <span className="min-w-0 flex-1 truncate">{t.profilePrivacy}</span>
        </button>

        <PrivacySwitch
          label={t.privacyTransparent}
          checked={privacy.transparent}
          disabled={false}
          onChange={() => void patchPrivacy({ privacy_transparent: !privacy.transparent })}
        />

        <button
          type="button"
          aria-expanded={expanded}
          aria-label={t.profilePrivacy}
          onClick={toggleExpanded}
          className="flex shrink-0 items-center focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
        >
          <CaretDown
            size={16}
            weight="bold"
            className={cn(
              "shrink-0 text-muted-foreground transition-transform duration-200",
              expanded && "rotate-180",
            )}
            aria-hidden
          />
        </button>
      </div>

      {expanded ? (
        <div className="border-t border-border-subtle px-3 pb-3 pt-2">
          <div className={cn(!privacy.transparent && "opacity-45")}>
            <PrivacyDetailRow
              label={t.privacyLeaderboard}
              checked={privacy.leaderboard}
              disabled={detailsDisabled}
              onChange={() =>
                void patchPrivacy({ privacy_show_leaderboard: !privacy.leaderboard })
              }
            />
          </div>

          <div
            className={cn(
              "mt-2 overflow-hidden rounded-[12px] bg-surface-elevated",
              detailsDisabled && "opacity-45",
            )}
          >
            <div className="flex items-center gap-3 px-4 py-3.5">
              <button
                type="button"
                onClick={toggleChannelExpanded}
                disabled={detailsDisabled}
                className={cn(
                  "min-w-0 flex-1 text-left",
                  "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring",
                  detailsDisabled && "pointer-events-none",
                )}
              >
                <p className="text-sm font-semibold text-foreground">{t.privacyChannelTitle}</p>
              </button>
              <PrivacySwitch
                label={t.privacyChannelTitle}
                checked={privacy.channelEnabled}
                disabled={detailsDisabled}
                onChange={() => void patchPrivacy({ privacy_show_channel: !privacy.channelEnabled })}
              />
              <button
                type="button"
                aria-expanded={channelExpanded}
                aria-label={t.privacyChannelTitle}
                onClick={toggleChannelExpanded}
                disabled={detailsDisabled}
                className={cn(
                  "flex shrink-0 items-center focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
                  detailsDisabled && "pointer-events-none opacity-60",
                )}
              >
                <CaretDown
                  size={16}
                  weight="bold"
                  className={cn(
                    "shrink-0 text-muted-foreground transition-transform duration-200",
                    channelExpanded && "rotate-180",
                  )}
                  aria-hidden
                />
              </button>
            </div>
            {channelExpanded ? (
              <div
                className={cn(
                  "divide-y divide-border-subtle border-t border-border-subtle",
                  !privacy.channelEnabled && "opacity-45",
                )}
              >
                {channelRows.map((row) => (
                  <PrivacyDetailRow
                    key={row.field}
                    label={row.label}
                    checked={row.checked}
                    disabled={channelItemsDisabled}
                    onChange={() => void patchPrivacy({ [row.field]: !row.checked })}
                  />
                ))}
              </div>
            ) : null}
          </div>
        </div>
      ) : null}
    </div>
  );
}
