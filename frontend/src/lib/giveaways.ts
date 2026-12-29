import { formatTimeLeftUntil } from "@/lib/datetime";
import type { Locale } from "@/lib/i18n/locale";

export type GiveawayPrizePreview = {
  id: string;
  title: string;
  serial_label?: string;
  preview_url?: string;
  thumb_url?: string;
  is_animated?: boolean;
  /** Telegram-style pattern tint when thumb is missing. */
  pattern_color?: string;
};

export type GiveawayStatus = "active" | "completed" | "cancelled";

/** Completed and cancelled share the same terminal list/detail chrome. */
export function isGiveawayTerminal(status: GiveawayStatus | undefined): boolean {
  return status === "completed" || status === "cancelled";
}

/** No giveaway display name from API — list/detail cards use `giveawaysPrizesSectionTitle` for the prize grid heading. */
export type GiveawayListItem = {
  id: string;
  prize_count: number;
  prizes_preview: GiveawayPrizePreview[];
  ticket_pool_total: number;
  /** ISO — used for countdown while active. */
  ends_at: string;
  status: GiveawayStatus;
  /** User has entered at least once. */
  joined: boolean;
  /** Tickets spent in this giveaway (0 when not joined). */
  your_tickets: number;
  /** False after ends_at until the draw completes. */
  entry_open?: boolean;
  drawing_pending?: boolean;
};

/** Max rows returned for the ranked ticket leaderboard on giveaway detail. */
export const GIVEAWAY_TOP_PARTICIPANTS_MAX = 100;

export type GiveawayParticipant = {
  rank: number;
  user_id?: number;
  name: string;
  photo_url?: string;
  tickets: number;
};

export type GiveawayWinner = {
  id: string;
  /** Persisted prize draw order from the backend (1 = first trigger, 2 = second, …). */
  place: number;
  user_id?: number;
  name: string;
  photo_url?: string;
  prize_title: string;
  prize_preview_url?: string | null;
  prize_thumb_url?: string | null;
};

export type GiveawayDetail = GiveawayListItem & {
  participant_count: number;
  prizes: GiveawayPrizePreview[];
  top_participants: GiveawayParticipant[];
  /** Ranked rows available (capped at {@link GIVEAWAY_TOP_PARTICIPANTS_MAX} on the client). */
  top_participants_total: number;
  min_tickets_per_entry: number;
  winners?: GiveawayWinner[];
};

/** Badge + expanded list cap for ranked tickets (never full `participant_count`). */
export function resolveGiveawayTopParticipantsCount(
  detail: Pick<GiveawayDetail, "participant_count" | "top_participants_total">,
): number {
  return Math.min(
    detail.top_participants_total,
    detail.participant_count,
    GIVEAWAY_TOP_PARTICIPANTS_MAX,
  );
}

export type GiveawaysListResponse = {
  items: GiveawayListItem[];
};

/** Server-stored draw sequence only — not a client-side shuffle. */
export function sortGiveawayWinnersByDrawOrder(winners: GiveawayWinner[]): GiveawayWinner[] {
  return [...winners].sort((a, b) => {
    const byPlace = (a.place ?? 0) - (b.place ?? 0);
    if (byPlace !== 0) return byPlace;
    return a.id.localeCompare(b.id);
  });
}

export type GiveawayScopeFilter = "all" | "mine";
export type GiveawaySortFilter = "date" | "pool";

/** Ticket noun for CTA / labels (RU one/few/many, EN/UZ one/other). */
export function giveawayTicketNoun(locale: Locale, count: number): string {
  const n = Math.abs(Math.trunc(count));
  if (locale === "ru") {
    const mod100 = n % 100;
    const mod10 = n % 10;
    if (mod10 === 1 && mod100 !== 11) return "билет";
    if (mod10 >= 2 && mod10 <= 4 && (mod100 < 12 || mod100 > 14)) return "билета";
    return "билетов";
  }
  if (locale === "uz") {
    return n === 1 ? "chipta" : "chiptalar";
  }
  return n === 1 ? "ticket" : "tickets";
}

export function formatGiveawayEnterWithTickets(
  template: string,
  locale: Locale,
  count: number,
): string {
  return template
    .replaceAll("{count}", String(count))
    .replaceAll("{tickets}", giveawayTicketNoun(locale, count));
}

/** Localized countdown until `ends_at` (same templates as rating leaderboard). */
export function formatGiveawayTimeLeft(
  endsAtIso: string,
  locale: Locale,
  nowMs = Date.now(),
): string {
  return formatTimeLeftUntil(endsAtIso, locale, nowMs);
}

/** Leaderboard-style compact ticket counts (`13.7K`). */
export function formatGiveawayCompactCount(value: number): string {
  const n = Number(value);
  if (!Number.isFinite(n)) return "0";
  if (n >= 1_000_000) {
    const v = n / 1_000_000;
    return `${v >= 10 ? Math.round(v) : v.toFixed(1).replace(/\.0$/, "")}M`;
  }
  if (n >= 1000) {
    const v = n / 1000;
    return `${v >= 10 ? Math.round(v) : v.toFixed(1).replace(/\.0$/, "")}K`;
  }
  return String(Math.round(n));
}