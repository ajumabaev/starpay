/**
 * Minimum invitee order size (UZS) that can earn the referrer 1 point for that invitee in a period.
 * Product rule: at most one point per invitee per period (see help copy).
 */
export const REFERRAL_LEADERBOARD_UZS_PER_POINT = 10_000;

/**
 * Fallback when API still sends ``total_spent`` as UZS volume instead of a ``points`` count.
 * Prefer ``entry.points`` from the backend once referral leaderboard ships.
 */
export function referralLeaderboardPointsFromSpent(totalSpentUzs: string | number): number {
  const n = Number(totalSpentUzs);
  if (!Number.isFinite(n) || n < REFERRAL_LEADERBOARD_UZS_PER_POINT) return 0;
  return Math.floor(n / REFERRAL_LEADERBOARD_UZS_PER_POINT);
}

/** Prefer API ``points``; ``total_spent`` may duplicate the points count as a small integer. */
export function referralLeaderboardDisplayPoints(
  entry: { points?: number | null; total_spent: string | number },
): number | null {
  if (entry.points != null && Number.isFinite(Number(entry.points))) {
    return Number(entry.points);
  }
  const spent = Number(entry.total_spent);
  if (Number.isFinite(spent) && spent > 0 && spent < REFERRAL_LEADERBOARD_UZS_PER_POINT) {
    return Math.floor(spent);
  }
  const fromUzs = referralLeaderboardPointsFromSpent(entry.total_spent);
  return fromUzs > 0 ? fromUzs : null;
}