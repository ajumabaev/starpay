"use client";

import { createContext, ReactNode, useCallback, useContext, useEffect, useMemo, useRef, useState, useSyncExternalStore } from "react";

import { SplashScreen } from "@/components/splash-screen";
import { useLocalizedRouter } from "@/components/ui/localized-link";
import { StatusPage } from "@/components/status-page";
import { apiFetch, ClientApiError, ensureSessionState } from "@/lib/api";
import { localizeApiError } from "@/lib/api-errors";
import { startAnalyticsSession, stopAnalytics } from "@/lib/analytics";
import { isDesignMode } from "@/lib/design-mode";
import { isLandingDev } from "@/lib/landing-dev";
import { dictionaries, type Locale } from "@/lib/i18n";
import { getLocaleFromPathname, isKnownLanguage, stripLocale } from "@/lib/i18n/locale";
import { isPublicGuestBootPath, isMarketingHomePath } from "@/lib/public-web-paths";
import { useLocaleContext } from "@/components/locale-provider";
import { configureTelegramCompactViewport, isTelegramMiniApp, telegramLaunchExpected } from "@/lib/telegram-webapp";
import { showToast } from "@/lib/toast-store";
import { warmAppData } from "@/lib/warm-app-data";
import { syncPreferredCurrencyOnLogin } from "@/lib/currency-sync";
import { adoptMeOnboardingProgress } from "@/lib/onboarding/adopt-progress";
import { isKnownCurrency } from "@/lib/i18n/locale";
import { writeStoredLocale } from "@/lib/locale-preference";
import { usePathname } from "next/navigation";
import { isBrowserSessionRestorePending } from "@/lib/auth/session-restore";
import { invalidateQueryCache } from "@/lib/query-cache";
import {
  clearSessionExpired,
  isSessionExpired,
  subscribeSessionExpired,
} from "@/lib/session-expired-store";
export type Me = {
  id: number;
  telegram_id: number | null;
  telegram_username?: string;
  telegram_first_name?: string;
  telegram_last_name?: string;
  locale: string;
  timezone: string;
  preferred_currency: string;
  referral_code?: string;
  reward_stars?: string;
  privacy_transparent?: boolean;
  privacy_show_channel?: boolean;
  privacy_show_leaderboard?: boolean;
  privacy_show_purchases_stars?: boolean;
  privacy_show_purchases_premium?: boolean;
  privacy_show_purchases_gifts?: boolean;
  privacy_show_purchases_nft?: boolean;
  onboarding_pages_visited?: string[];
  onboarding_elements_seen?: string[];
};

export type PublicConfig = {
  maintenance_mode: boolean;
  /** False when client gate (db/redis/wallet session/…) is down — folded into maintenance_mode. */
  ready?: boolean;
  /** Bumps when App Config is saved — used to bust quote caches. */
  config_version?: number;
  support_url?: string;
  community_url?: string;
  bot_username?: string;
  referral_enabled?: boolean;
  spend_gifts_enabled?: boolean;
  reward_withdraw_enabled?: boolean;
  nft_inventory_enabled?: boolean;
  /** Min/max Stars when listing an NFT (defaults 1 … 1_000_000). */
  nft_list_min_stars?: number;
  nft_list_max_stars?: number;
  /** Stars fee for withdrawing a custody NFT to Telegram. */
  nft_withdraw_fee_stars?: number;
  /** Platform fee on inventory NFT sales (% of list price). */
  nft_sale_fee_percent?: string | number;
  /** Minimum platform fee (Stars) on inventory NFT sales. */
  nft_sale_fee_min_stars?: number;
  /** FX for display-only conversion (quote/pay stay UZS). */
  usd_uzs_rate?: string;
  usd_rub_rate?: string;
  payment_methods?: {
    id: string;
    available: boolean;
    degraded?: boolean;
    fee_percent?: string | number;
  }[];
  stars_volume_discounts?: { min_qty: number; percent: string | number }[];
  premium_volume_discounts?: { min_qty: number; percent: string | number }[];
};

/** Soft recover while on maintenance — never hammer /public/config. */
const MAINTENANCE_POLL_MS = 30_000;

function isMaintenanceConfig(config: PublicConfig | null | undefined): boolean {
  if (!config) return false;
  if (config.maintenance_mode) return true;
  if (config.ready === false) return true;
  return false;
}

/**
 * Boot gate — SplashScreen only while this is `"splash"`.
 * After `"ready"`, never return to splash (session refresh uses silent API calls).
 * Page/domain data loading uses skeleton UI inside routes, not splash.
 */
type BootState = "splash" | "session_expired" | "maintenance" | "blocked" | "ready";

/** Kick home + catalog warm after gate — never blocks splash. */
function kickWarmAppData(opts: {
  locale: string;
  userId?: number | null;
  configVersion?: number | null;
}) {
  void warmAppData(opts);
}

type AuthContextValue = {
  user: Me | null;
  locale: Locale;
  setLocale: (locale: Locale) => void;
  photoUrl: string | null;
  publicConfig: PublicConfig | null;
  refreshMe: () => Promise<void>;
  updateMe: (me: Me) => void;
  /** Open-web boot / cookie probe — gate must not flash sign-in meanwhile. */
  sessionRestorePending: boolean;
};

const AuthContext = createContext<AuthContextValue | null>(null);

export function useAuth() {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used within AuthProvider");
  return ctx;
}

function readTelegramPhotoUrl(): string | null {
  if (typeof window === "undefined") return null;
  return (window as any)?.Telegram?.WebApp?.initDataUnsafe?.user?.photo_url || null;
}

async function ensureTelegramReady(timeoutMs = 1200): Promise<any | null> {
  if (typeof window === "undefined" || !telegramLaunchExpected()) return null;
  const started = Date.now();
  while (Date.now() - started < timeoutMs) {
    const tg = (window as any)?.Telegram?.WebApp;
    if (tg) {
      configureTelegramCompactViewport(tg);
      return tg;
    }
    await new Promise((r) => setTimeout(r, 50));
  }
  return (window as any)?.Telegram?.WebApp ?? null;
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const pathname = usePathname();
  const router = useLocalizedRouter();
  const { locale, setLocale, ready } = useLocaleContext();
  const [boot, setBoot] = useState<BootState>("splash");
  const [browserSessionProbing, setBrowserSessionProbing] = useState(false);
  /** False until the first cookie-session probe has an answer — the shop gate must not open before. */
  const [restoreSettled, setRestoreSettled] = useState(false);
  const [user, setUser] = useState<Me | null>(null);
  const userRef = useRef<Me | null>(null);
  userRef.current = user;
  const [publicConfig, setPublicConfig] = useState<PublicConfig | null>(null);
  const [photoUrl, setPhotoUrl] = useState<string | null>(null);
  const adoptedUserIdRef = useRef<number | null>(null);
  const initialProbeDoneRef = useRef(false);

  // Failsafe: a probe that never answers must not leave the shop on a blank screen forever.
  useEffect(() => {
    const timer = window.setTimeout(() => setRestoreSettled(true), 8_000);
    return () => window.clearTimeout(timer);
  }, []);
  /** Stay on splash until URL locale matches DB locale (avoids device-lang flash). */
  const awaitingLocaleRef = useRef<Locale | null>(null);

  const enterReadyWithUser = useCallback(
    (me: Me) => {
      const adopted = adoptMeOnboardingProgress(me);
      setUser(adopted);
      if (isDesignMode()) {
        awaitingLocaleRef.current = null;
        setBoot("ready");
        return;
      }
      if (!isKnownLanguage(adopted.locale)) {
        awaitingLocaleRef.current = null;
        setBoot("ready");
        return;
      }
      writeStoredLocale(adopted.locale);
      const pathLocale = getLocaleFromPathname(
        typeof window !== "undefined" ? window.location.pathname : pathname,
      );
      if (pathLocale === adopted.locale) {
        // Persist DB locale for proxy cookie; stay on splash only if state still wrong.
        setLocale(adopted.locale);
        awaitingLocaleRef.current = null;
        setBoot("ready");
        return;
      }
      // Apply DB locale while splash is still up; ready only after path catches up.
      awaitingLocaleRef.current = adopted.locale;
      setLocale(adopted.locale);
    },
    [pathname, setLocale],
  );

  useEffect(() => {
    const want = awaitingLocaleRef.current;
    if (!want || boot !== "splash") return;
    if (locale === want && getLocaleFromPathname(pathname) === want) {
      awaitingLocaleRef.current = null;
      setBoot("ready");
    }
  }, [boot, locale, pathname]);

  useEffect(() => {
    if (!user || adoptedUserIdRef.current === user.id) return;
    adoptedUserIdRef.current = user.id;
    void syncPreferredCurrencyOnLogin(user)
      .then((patched) => {
        if (patched && isKnownCurrency(patched)) {
          setUser((prev) => (prev ? { ...prev, preferred_currency: patched } : prev));
        }
      })
      .catch(() => undefined);
  }, [user]);

  const refreshMe = useCallback(async () => {
    const me = await apiFetch<Me>("/me", { skipAuthRefresh: false });
    setUser(adoptMeOnboardingProgress(me));
  }, []);

  const updateMe = useCallback((me: Me) => {
    setUser(me);
  }, []);

  const signOut = useCallback(() => {
    stopAnalytics();
    invalidateQueryCache();
    clearSessionExpired();
    setUser(null);
    kickWarmAppData({ locale, userId: null, configVersion: publicConfig?.config_version });
  }, [locale, publicConfig?.config_version]);

  /** Open web: drop the dead session quietly — never the Telegram-only gate or a toast. */
  const handleBrowserAuthLoss = useCallback(() => {
    if (isTelegramMiniApp()) return;
    if (!userRef.current) {
      // A guest has nothing to lose — and POST /auth/logout here would wipe the cookies of a
      // login that landed while a stale 401 was still in flight.
      clearSessionExpired();
      return;
    }
    signOut();
    void apiFetch("/auth/logout", { method: "POST", skipAuthRefresh: true }).catch(() => undefined);
    setBoot((prev) => (prev === "session_expired" ? "ready" : prev));
  }, [signOut]);

  const sessionRestorePending = isBrowserSessionRestorePending(
    boot === "splash" || !restoreSettled,
    browserSessionProbing,
    Boolean(user),
  );

  useEffect(() => {
    if (!ready) return;
    let cancelled = false;

    const run = async () => {
      try {
        if (isDesignMode()) {
          clearSessionExpired();
          const config = await apiFetch<PublicConfig>("/public/config");
          if (cancelled) return;
          setPublicConfig(config);
          const me = await apiFetch<Me>("/me");
          if (cancelled) return;
          enterReadyWithUser(me);
          kickWarmAppData({
            locale: me.locale || locale,
            userId: me.id,
            configVersion: config.config_version,
          });
          return;
        }

        const bootPath = stripLocale(
          typeof window !== "undefined" ? window.location.pathname : pathname,
        );

        // Open web (no Telegram script expected): ask /me right away, in parallel with the config,
        // instead of refresh → /me one after another. 401 just means "no valid access cookie".
        const earlyMe: Promise<{ me: Me } | { error: unknown }> | null =
          !telegramLaunchExpected() && !isPublicGuestBootPath(bootPath)
            ? apiFetch<Me>("/me", { skipAuthRefresh: true }).then(
                (me) => ({ me }),
                (error: unknown) => ({ error }),
              )
            : null;

        if (isLandingDev() && isMarketingHomePath(bootPath)) {
          try {
            const config = await apiFetch<PublicConfig>("/public/config", { skipAuthRefresh: true });
            if (!cancelled) setPublicConfig(config);
          } catch {
            // Landing works without backend.
          }
          if (!cancelled) setBoot("ready");
          return;
        }

        // Telegram poll + config in parallel — splash is gate-only.
        const [tg, config] = await Promise.all([
          ensureTelegramReady(),
          apiFetch<PublicConfig>("/public/config", { skipAuthRefresh: true }).catch(() => null),
        ]);
        if (cancelled) return;
        setPhotoUrl(readTelegramPhotoUrl());
        if (config) setPublicConfig(config);
        if (config && isMaintenanceConfig(config)) {
          setBoot("maintenance");
          return;
        }

        // Mini App never shows the landing: start the /shop navigation now, behind the
        // splash, so it is already there when the gate opens (no blank frame).
        const miniAppOnLanding = isTelegramMiniApp(tg) && isMarketingHomePath(bootPath);
        if (miniAppOnLanding) router.replace("/shop");

        if (isPublicGuestBootPath(bootPath) && !miniAppOnLanding) {
          if (!cancelled) setBoot("ready");
          return;
        }

        if (!tg?.initData) {
          if (config && isMaintenanceConfig(config)) {
            setBoot("maintenance");
            return;
          }
          if (!cancelled) setBrowserSessionProbing(true);
          initialProbeDoneRef.current = true; // this boot path is the session probe
          try {
            const early = earlyMe ? await earlyMe : null;
            let me: Me;
            if (early && "me" in early) {
              me = early.me;
            } else {
              const failure = early && "error" in early ? early.error : null;
              // Only an expired access cookie (401) is worth a refresh; network / 5xx → guest view.
              if (failure && !(failure instanceof ClientApiError && failure.status === 401)) throw failure;
              if ((await ensureSessionState()) !== "ok") throw new ClientApiError("AUTH_REQUIRED", "", 401);
              me = await apiFetch<Me>("/me", { skipAuthRefresh: true });
            }
            if (cancelled) return;
            startAnalyticsSession();
            enterReadyWithUser(me);
            kickWarmAppData({
              locale: me.locale || locale,
              userId: me.id,
              configVersion: config?.config_version,
            });
            return;
          } catch {
            if (!cancelled) {
              setBoot("ready");
              kickWarmAppData({
                locale,
                userId: null,
                configVersion: config?.config_version,
              });
            }
            return;
          } finally {
            if (!cancelled) {
              setBrowserSessionProbing(false);
              setRestoreSettled(true);
            }
          }
        }

        const referralCode = tg.initDataUnsafe?.start_param || undefined;
        const clientTimezone =
          typeof Intl !== "undefined"
            ? Intl.DateTimeFormat().resolvedOptions().timeZone || undefined
            : undefined;

        try {
          const me = await apiFetch<Me>("/me");
          if (me.telegram_id && tg.initDataUnsafe?.user?.id && me.telegram_id !== tg.initDataUnsafe.user.id) {
            await apiFetch("/auth/logout", { method: "POST", skipAuthRefresh: true });
            throw new ClientApiError("SESSION_MISMATCH", "", 401);
          }
          if (cancelled) return;
          startAnalyticsSession();
          enterReadyWithUser(me);
          kickWarmAppData({
            locale: me.locale || locale,
            userId: me.id,
            configVersion: config?.config_version,
          });
          return;
        } catch (error) {
          const err = error as ClientApiError;
          if (err.code === "USER_BLOCKED") {
            if (!cancelled) setBoot("blocked");
            return;
          }
          if (err.code === "MAINTENANCE_MODE") {
            if (!cancelled) setBoot("maintenance");
            return;
          }
        }

        // Access/refresh dead — full Telegram login (sets new cookies).
        try {
          await ensureSessionState({ force: true });
          const login = await apiFetch<{ user: Me }>("/auth/telegram", {
            method: "POST",
            body: JSON.stringify({
              referral_code: referralCode || null,
              timezone: clientTimezone || null,
            }),
            skipAuthRefresh: true,
          });
          if (cancelled) return;
          startAnalyticsSession();
          enterReadyWithUser(login.user);
          kickWarmAppData({
            locale: login.user.locale || locale,
            userId: login.user.id,
            configVersion: config?.config_version,
          });
        } catch (error) {
          const err = error as ClientApiError;
          if (err.code === "USER_BLOCKED") {
            if (!cancelled) setBoot("blocked");
            return;
          }
          if (err.code === "MAINTENANCE_MODE") {
            if (!cancelled) setBoot("maintenance");
            return;
          }
          // Last resort: maybe ensureSession already restored cookies — retry /me.
          try {
            const me = await apiFetch<Me>("/me", { skipAuthRefresh: true });
            if (cancelled) return;
            startAnalyticsSession();
            enterReadyWithUser(me);
            kickWarmAppData({
              locale: me.locale || locale,
              userId: me.id,
              configVersion: config?.config_version,
            });
            return;
          } catch {
            // fall through
          }
          if (!cancelled) {
            if (isTelegramMiniApp()) {
              showToast(localizeApiError(error, locale), "error");
              setBoot("session_expired");
            } else {
              handleBrowserAuthLoss();
              setBoot("ready");
            }
          }
        }
      } catch (error) {
        const err = error as ClientApiError;
        if (err?.code === "MAINTENANCE_MODE") {
          if (!cancelled) setBoot("maintenance");
          return;
        }
        // Backend unreachable / 5xx during boot → maintenance + auto-recover poll.
        if (!cancelled) setBoot("maintenance");
      }
    };

    void run();
    return () => {
      cancelled = true;
      stopAnalytics();
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [ready]);

  // Keep session alive: access JWT is ~30m; refresh/Telegram before it dies.
  useEffect(() => {
    if (boot !== "ready" || isDesignMode()) return;

    // Only the very first probe of a guest is "pending" for the shop gate; later background
    // refreshes must not flicker the sign-in sheet on and off.
    const softRefresh = (initialGuestProbe = false) => {
      if (isTelegramMiniApp()) return;
      if (initialGuestProbe) setBrowserSessionProbing(true);
      void ensureSessionState()
        .then(async (state) => {
          if (state === "ok") {
            // A failed /me here is not a lost session — apiFetch already ends it on a real 401.
            await refreshMe().catch((error: unknown) => {
              console.warn("[auth] session refresh: /me failed", error);
            });
            return;
          }
          // Only a definitive refusal signs the user out; network / 5xx keep the session.
          if (state === "denied" && userRef.current) handleBrowserAuthLoss();
        })
        .finally(() => {
          if (initialGuestProbe) {
            setBrowserSessionProbing(false);
            setRestoreSettled(true);
          }
        });
    };

    const onVisible = () => {
      if (document.visibilityState === "visible") softRefresh();
    };

    // Refresh well before access TTL so pagination / SSE never hit a cold 401.
    const intervalId = window.setInterval(() => softRefresh(), 8 * 60_000);
    document.addEventListener("visibilitychange", onVisible);
    // Boot already restored the user on shop paths; the landing boots as a guest, so look for a
    // cookie session once (this effect re-runs when its callbacks change — don't refresh again).
    if (!initialProbeDoneRef.current) {
      initialProbeDoneRef.current = true;
      if (userRef.current || isTelegramMiniApp()) setRestoreSettled(true);
      else softRefresh(true);
    }
    return () => {
      window.clearInterval(intervalId);
      document.removeEventListener("visibilitychange", onVisible);
    };
  }, [boot, refreshMe, handleBrowserAuthLoss]);

  // While maintenance: rare probes only (tab visible). Retry CTA still checks immediately.
  useEffect(() => {
    if (boot !== "maintenance" || isDesignMode()) return;
    let cancelled = false;
    let intervalId: number | null = null;

    const probe = async () => {
      if (document.visibilityState === "hidden") return;
      try {
        const config = await apiFetch<PublicConfig>("/public/config", { skipAuthRefresh: true });
        if (cancelled) return;
        setPublicConfig(config);
        if (!isMaintenanceConfig(config)) {
          window.location.reload();
        }
      } catch {
        // Stay on maintenance; next tick retries.
      }
    };

    const arm = () => {
      if (intervalId !== null) window.clearInterval(intervalId);
      intervalId = null;
      if (document.visibilityState !== "visible") return;
      // First check after a short delay (boot already fetched config), then every 30s.
      intervalId = window.setInterval(() => {
        void probe();
      }, MAINTENANCE_POLL_MS);
    };

    const onVisible = () => {
      if (document.visibilityState === "visible") {
        void probe();
        arm();
      } else if (intervalId !== null) {
        window.clearInterval(intervalId);
        intervalId = null;
      }
    };

    arm();
    document.addEventListener("visibilitychange", onVisible);

    return () => {
      cancelled = true;
      if (intervalId !== null) window.clearInterval(intervalId);
      document.removeEventListener("visibilitychange", onVisible);
    };
  }, [boot]);

  const retryMaintenance = useCallback(() => {
    void apiFetch<PublicConfig>("/public/config", { skipAuthRefresh: true })
      .then((config) => {
        setPublicConfig(config);
        if (!isMaintenanceConfig(config)) {
          window.location.reload();
          return;
        }
      })
      .catch(() => {
        window.location.reload();
      });
  }, []);

  // Mini App hands us photo_url; the open web has no Telegram data, so use the
  // cached profile-photo proxy by Telegram id (404 → UserAvatar shows the initial).
  const avatarUrl =
    photoUrl ?? (user?.telegram_id ? `/api/recipients/photo/${user.telegram_id}` : null);

  const value = useMemo(
    () => ({
      user,
      locale,
      setLocale,
      photoUrl: avatarUrl,
      publicConfig,
      refreshMe,
      updateMe,
      sessionRestorePending,
    }),
    [user, locale, setLocale, avatarUrl, publicConfig, refreshMe, updateMe, sessionRestorePending],
  );

  const runtimeSessionExpired = useSyncExternalStore(
    subscribeSessionExpired,
    isSessionExpired,
    () => false,
  );

  // Server snapshot is false so hydration matches the SSR'd public page; the client
  // snapshot flips to true before paint when running inside a Telegram Mini App.
  const miniApp = useSyncExternalStore(subscribeNever, () => isTelegramMiniApp(), () => false);

  useEffect(() => {
    if (!runtimeSessionExpired || isTelegramMiniApp()) return;
    handleBrowserAuthLoss();
  }, [runtimeSessionExpired, handleBrowserAuthLoss]);

  const showMiniAppSessionExpired =
    isTelegramMiniApp() && (boot === "session_expired" || runtimeSessionExpired);

  // Landing + legal docs are public: render them right away (server HTML, crawlers, instant
  // paint) instead of hiding them behind the boot splash. Only a Mini App needs the splash
  // on top, because it is about to be redirected to /shop.
  const publicSsrPath = isPublicGuestBootPath(pathname || "/");
  if (boot === "splash" && !publicSsrPath) {
    return <SplashScreen />;
  }
  if (boot === "maintenance") {
    return <StatusPage kind="maintenance" locale={locale} onRetry={retryMaintenance} />;
  }
  if (boot === "blocked") {
    return (
      <StatusPage
        kind="blocked"
        locale={locale}
        supportUrl={publicConfig?.support_url}
      />
    );
  }
  if (showMiniAppSessionExpired) {
    return (
      <StatusPage
        kind="session_expired"
        locale={locale}
        botUsername={publicConfig?.bot_username}
        onRetry={() => {
          clearSessionExpired();
          window.location.reload();
        }}
      />
    );
  }

  return (
    <>
      <AuthContext.Provider value={value}>{children}</AuthContext.Provider>
      {boot === "splash" && miniApp ? <SplashScreen /> : null}
    </>
  );
}

function subscribeNever(): () => void {
  return () => undefined;
}
