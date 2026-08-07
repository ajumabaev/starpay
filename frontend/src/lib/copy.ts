import { showToast } from "@/lib/toast-store";

function hapticSuccess() {
  try {
    // Telegram WebApp typings are not always available in the bundle.
    const haptic = (window as any)?.Telegram?.WebApp?.HapticFeedback;
    haptic?.notificationOccurred?.("success");
  } catch {
    // ignore
  }
}

export async function writeClipboard(text: string): Promise<void> {
  if (typeof navigator !== "undefined" && navigator.clipboard?.writeText) {
    await navigator.clipboard.writeText(text);
    return;
  }
  const ta = document.createElement("textarea");
  ta.value = text;
  ta.setAttribute("readonly", "");
  ta.style.position = "fixed";
  ta.style.opacity = "0";
  document.body.appendChild(ta);
  ta.select();
  const ok = document.execCommand("copy");
  document.body.removeChild(ta);
  if (!ok) throw new Error("copy failed");
}

/**
 * Instant iOS-like copy feedback: toast + haptic fire immediately,
 * clipboard write runs in the background.
 */
export function copyWithFeedback(text: string, successMessage: string, failMessage: string) {
  // skipDedupe — spam-copy restarts the premium stack every tap.
  showToast(successMessage, "success", 2200, undefined, true);
  hapticSuccess();
  void writeClipboard(text).catch(() => {
    showToast(failMessage, "error", 3500, undefined, true);
  });
}
