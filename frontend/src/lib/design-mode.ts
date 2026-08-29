/**
 * Client-side mock API — no real backend calls.
 * - `npm run dev:ui` → always on (port 3001)
 * - `npm run up:dev` → on by default (docker-compose.dev.yml); set `"0"` for integration tests
 * Production images never set this env var.
 */
export function isDesignMode(): boolean {
  return process.env.NEXT_PUBLIC_DESIGN_MODE === "1";
}
