import type { Locale } from "@/lib/i18n";
import { dictionaries } from "@/lib/i18n";

export function resolveTimeZone(timeZone?: string | null): string {
  if (timeZone && timeZone.trim()) return timeZone.trim();
  try {
    return Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC";
  } catch {
    return "UTC";
  }
}

function localeTag(locale: Locale): string {
  return locale === "ru" ? "ru-RU" : locale === "uz" ? "uz-UZ" : "en-US";
}

/** Stable YYYY-MM-DD in the given IANA timezone. */
export function ymdInTimeZone(date: Date, timeZone: string): string {
  return new Intl.DateTimeFormat("en-CA", {
    timeZone,
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).format(date);
}

function zonedClock(date: Date, timeZone: string, locale: Locale) {
  const parts = Object.fromEntries(
    new Intl.DateTimeFormat(localeTag(locale), {
      timeZone,
      hour: "2-digit",
      minute: "2-digit",
      hour12: false,
    })
      .formatToParts(date)
      .filter((p) => p.type !== "literal")
      .map((p) => [p.type, p.value]),
  );
  return `${(parts.hour || "00").padStart(2, "0")}:${(parts.minute || "00").padStart(2, "0")}`;
}

function dayMonthLabel(date: Date, timeZone: string, locale: Locale, includeYear: boolean) {
  const opts: Intl.DateTimeFormatOptions = {
    timeZone,
    day: "numeric",
    month: "long",
  };
  if (includeYear) opts.year = "numeric";
  return new Intl.DateTimeFormat(localeTag(locale), opts).format(date);
}

function monthLabel(date: Date, timeZone: string, locale: Locale) {
  const raw = new Intl.DateTimeFormat(localeTag(locale), { timeZone, month: "long" }).format(date);
  return raw.charAt(0).toUpperCase() + raw.slice(1);
}

function yearOf(date: Date, timeZone: string): number {
  return Number(
    new Intl.DateTimeFormat("en-US", { timeZone, year: "numeric" }).format(date),
  );
}

function monthOf(date: Date, timeZone: string): number {
  return Number(
    new Intl.DateTimeFormat("en-US", { timeZone, month: "numeric" }).format(date),
  );
}

function yesterdayYmd(now: Date, timeZone: string): string {
  const today = ymdInTimeZone(now, timeZone);
  let probe = new Date(now.getTime() - 12 * 3600_000);
  for (let i = 0; i < 48; i += 1) {
    if (ymdInTimeZone(probe, timeZone) !== today) return ymdInTimeZone(probe, timeZone);
    probe = new Date(probe.getTime() - 3600_000);
  }
  return today;
}

/** Row datetime like `30 июля 23:58` (omit year when same as now in user TZ). */
export function formatDateTimeNoSeconds(
  value: string,
  locale: Locale,
  timeZone?: string | null,
): string {
  const tz = resolveTimeZone(timeZone);
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  const now = new Date();
  const includeYear = yearOf(date, tz) !== yearOf(now, tz);
  return `${dayMonthLabel(date, tz, locale, includeYear)} ${zonedClock(date, tz, locale)}`;
}

export function formatClockTime(value: string, locale: Locale, timeZone?: string | null): string {
  const tz = resolveTimeZone(timeZone);
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return zonedClock(date, tz, locale);
}

export type DateGroupKind = "day" | "month" | "year";

export type DateGroup<T extends { created_at: string } = { created_at: string }> = {
  key: string;
  kind: DateGroupKind;
  label: string;
  items: T[];
};

/**
 * Newest-first grouping:
 * - current month → by day (Today / Yesterday / 26 июля)
 * - older months this year → by month (Июнь)
 * - past years → by year (2025)
 */
export function groupByCalendarBuckets<T extends { created_at: string }>(
  rows: T[],
  locale: Locale,
  timeZone?: string | null,
): DateGroup<T>[] {
  const tz = resolveTimeZone(timeZone);
  const t = dictionaries[locale];
  const now = new Date();
  const nowYear = yearOf(now, tz);
  const nowMonth = monthOf(now, tz);
  const todayYmd = ymdInTimeZone(now, tz);
  const ydayYmd = yesterdayYmd(now, tz);

  type Bucket = DateGroup<T> & { sort: number };
  const map = new Map<string, Bucket>();

  for (const row of rows) {
    const date = new Date(row.created_at);
    if (Number.isNaN(date.getTime())) continue;
    const y = yearOf(date, tz);
    const m = monthOf(date, tz);
    const ymd = ymdInTimeZone(date, tz);

    let key: string;
    let kind: DateGroupKind;
    let label: string;
    let sort: number;

    if (y === nowYear && m === nowMonth) {
      kind = "day";
      key = `d:${ymd}`;
      sort = Number(ymd.replace(/-/g, ""));
      if (ymd === todayYmd) label = t.dateToday;
      else if (ymd === ydayYmd) label = t.dateYesterday;
      else label = dayMonthLabel(date, tz, locale, false);
    } else if (y === nowYear) {
      kind = "month";
      key = `m:${y}-${m}`;
      sort = y * 100 + m;
      label = monthLabel(date, tz, locale);
    } else {
      kind = "year";
      key = `y:${y}`;
      sort = y;
      label = String(y);
    }

    const bucket = map.get(key);
    if (bucket) bucket.items.push(row);
    else map.set(key, { key, kind, label, items: [row], sort });
  }

  return [...map.values()]
    .sort((a, b) => b.sort - a.sort)
    .map(({ sort: _sort, ...rest }) => rest);
}

export function formatGroupedRowTime(
  value: string,
  locale: Locale,
  kind: DateGroupKind,
  timeZone?: string | null,
): string {
  const tz = resolveTimeZone(timeZone);
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  const clock = zonedClock(date, tz, locale);
  if (kind === "day") return clock;
  const includeYear = yearOf(date, tz) !== yearOf(new Date(), tz);
  return `${dayMonthLabel(date, tz, locale, includeYear)} ${clock}`;
}
