/** Dev-only: always show external landing (no Mini App auth). Set via `npm run dev:landing`. */
export function isLandingDev(): boolean {
  return process.env.NEXT_PUBLIC_LANDING_DEV === "1";
}