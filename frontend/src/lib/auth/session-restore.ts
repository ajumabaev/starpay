import { isTelegramMiniApp } from "@/lib/telegram-webapp";

/**
 * Cookie session may still restore on the open web — don't flash sign-in while boot/probe runs.
 * (Same idea as ds-store `isStoreCustomerSessionRestorePending`.)
 */
export function isBrowserSessionRestorePending(
  bootSplash: boolean,
  browserSessionProbing: boolean,
  userPresent: boolean,
): boolean {
  if (userPresent) return false;
  if (isTelegramMiniApp()) return false;
  if (bootSplash) return true;
  if (browserSessionProbing) return true;
  return false;
}