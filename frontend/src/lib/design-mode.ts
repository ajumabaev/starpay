/**
 * Client-side mock API — no real backend calls.
 * - `npm run dev` / `dev:landing` / `dev:ui` → on by default
 * - `npm run dev:api` or `NEXT_PUBLIC_DESIGN_MODE=0` → real API (Docker / prod proxy)
 * - `npm run up:dev` → on by default (docker-compose.dev.yml)
 * Production images never set this env var.
 */
export function isDesignMode(): boolean {
  return process.env.NEXT_PUBLIC_DESIGN_MODE === "1";
}
