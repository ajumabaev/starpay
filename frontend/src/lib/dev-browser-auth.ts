/** Auto POST /auth/dev in local Docker when Telegram widget is unavailable. */
export function isDevBrowserAuth(): boolean {
  return process.env.NEXT_PUBLIC_DEV_BROWSER_AUTH === "1";
}