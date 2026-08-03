/**
 * Local UI-only mode (`npm run dev:ui`): mock API, no backend / Telegram.
 * Must be exactly `"1"` — docker `up:dev` sets `"0"` so a shared frontend
 * volume cannot keep serving mocks after a design session.
 */
export function isDesignMode(): boolean {
  return process.env.NEXT_PUBLIC_DESIGN_MODE === "1";
}
