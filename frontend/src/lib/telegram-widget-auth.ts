import type { Me } from "@/components/auth-provider";
import { apiFetch } from "@/lib/api";

export type TelegramWidgetUser = {
  id: number;
  first_name?: string;
  last_name?: string;
  username?: string;
  photo_url?: string;
  auth_date: number;
  hash: string;
};

export function telegramWidgetInitData(user: TelegramWidgetUser): string {
  return new URLSearchParams({
    id: String(user.id),
    auth_date: String(user.auth_date),
    hash: user.hash,
    ...(user.first_name ? { first_name: user.first_name } : {}),
    ...(user.last_name ? { last_name: user.last_name } : {}),
    ...(user.username ? { username: user.username } : {}),
    ...(user.photo_url ? { photo_url: user.photo_url } : {}),
  }).toString();
}

function clientTimezone(): string | null {
  try {
    return Intl.DateTimeFormat().resolvedOptions().timeZone || null;
  } catch {
    return null;
  }
}

export async function completeTelegramWidgetLogin(
  user: TelegramWidgetUser,
): Promise<Me | null> {
  const initData = telegramWidgetInitData(user);
  try {
  const login = await apiFetch<{ user: Me }>("/auth/telegram/widget", {
    method: "POST",
    headers: { "X-Telegram-Init-Data": initData },
    body: JSON.stringify({
      referral_code: null,
      timezone: clientTimezone(),
    }),
    skipAuthRefresh: true,
  });
  return login.user ?? null;
  } catch {
    return null;
  }
}