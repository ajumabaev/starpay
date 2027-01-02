"use client";

import { createContext, ReactNode, useCallback, useContext, useEffect, useMemo, useRef, useState, useSyncExternalStore } from "react";

import { SplashScreen } from "@/components/splash-screen";
import { useLocalizedRouter } from "@/components/ui/localized-link";
import { StatusPage } from "@/components/status-page";
import { apiFetch, ClientApiError, refreshBrowserSession } from "@/lib/api";
import { localizeApiError } from "@/lib/api-errors";
import { startAnalyticsSession, stopAnalytics } from "@/lib/analytics";
import { resolveUserPhotoUrl } from "@/lib/design-avatar";
import { readTelegramInitDataPhotoUrl } from "@/lib/telegram-init-data-photo";
import { warmImageUrl } from "@/lib/warm-media";
import { isDevBrowserAuth } from "@/lib/dev-browser-auth";
import { isDesignMode } from "@/lib/design-mode";
import { isLandingDev } from "@/lib/landing-dev";
import type { Locale } from "@/lib/i18n";
import { isKnownLanguage, stripLocale } from "@/lib/i18n/locale";
import { isPublicGuestBootPath, isMarketingHomePath, isOfferPublicPath } from "@/lib/public-web-paths";
import { useLocaleContext } from "@/components/locale-provider";
import { isInstalledPwa } from "@/lib/pwa-display";
import { configureTelegramCompactViewport, getTelegramWebApp, isTelegramMiniApp, telegramLaunchExpected } from "@/lib/telegram-webapp";
import { showToast } from "@/lib/toast-store";
import { warmAppData } from "@/lib/warm-app-data";
import { syncPreferredCurrencyOnLogin } from "@/lib/currency-sync";
import { adoptMeOnboardingProgress } from "@/lib/onboarding/adopt-progress";
import { isKnownCurrency } from "@/lib/i18n/locale";
import { applyDocumentTheme, isKnownThemeMode } from "@/lib/app-theme";
import { adoptThemePreference } from "@/lib/theme-preference-store";
import { writeStoredLocale } from "@/lib/locale-preference";
import { usePathname } from "next/navigation";
import { isBrowserSessionRestorePending } from "@/lib/auth/session-restore";
import {
  bindCatalogCacheIdentity,
  clearCatalogQueryCache,
  hydrateCatalogQueryCache,
  invalidateQueryCache,
  PUBLIC_CONFIG_CACHE_KEY,
  writeQueryCache,
} from "@/lib/query-cache";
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
  theme_mode?: string;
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
  /** Stored profile photo (`/api/users/{id}/avatar?v=…`); preferred over client TG CDN. */
  avatar_url?: string | null;
  avatar_thumb_url?: string | null;
  /** Show Premium tab after the first premium grant (prize / admin). */
  inventory_premium_unlocked?: boolean;
  /** True once the user has installed/opened the PWA (tracked in DB). */
  pwa_installed?: boolean;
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
  /** Buyer weekly prize board on /rating (independent of referral prize board). */
  prize_leaderboard_enabled?: boolean;
  referral_prize_leaderboard_enabled?: boolean;
  spend_gifts_enabled?: boolean;
  giveaway_tickets_enabled?: boolean;
  /** UZS spend required for 1 giveaway ticket (Decimal string). */
  giveaway_ticket_spend_uzs?: string;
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
  /** Shop Premium durations. Includes 1 only when the admin price is set. */
  premium_months?: number[];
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
  nftInventoryEnabled?: boolean;
}) {
  const userId = opts.userId ?? null;
  const configVersion = opts.configVersion ?? null;
  if (userId != null && userId > 0 && configVersion != null) {
    bindCatalogCacheIdentity(userId, configVersion);
    hydrateCatalogQueryCache(userId, configVersion);
  } else {
    bindCatalogCacheIdentity(null, null);
  }
  void warmAppData(opts);
}

type AuthContextValue = {
  user: Me | null;
  locale: Locale;
  setLocale: (locale: Locale) => void;
  /** Stored / API avatar from ``/me`` (not merged with Telegram CDN). */
  photoUrl: string | null;
  /** 128px WebP variant when available. */
  photoThumbUrl: string | null;
  /** Telegram initData userpic for the viewer (Mini App). */
  initDataPhotoUrl: string | null;
  /** Open-web / stored fallback when initData or CDN fails. */
  telegramPhotoUrl: string | null;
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

const SESSION_HINT_KEY = "starpay-has-session";

function hasSessionHint(): boolean {
  if (typeof window === "undefined") return false;
  try {
    return window.localStorage.getItem(SESSION_HINT_KEY) === "1";
  } catch {
    return false;
  }
}

function writeSessionHint(present: boolean): void {
  if (typeof window === "undefined") return;
  try {
    if (present) window.localStorage.setItem(SESSION_HINT_KEY, "1");
    else window.localStorage.removeItem(SESSION_HINT_KEY);
  } catch {
    // storage disabled
  }
}

async function ensureTelegramReady(timeoutMs = 2500): Promise<ReturnType<typeof getTelegramWebApp>> {
  if (typeof window === "undefined" || !telegramLaunchExpected()) return null;
  const immediate = getTelegramWebApp();
  if (immediate) {
    configureTelegramCompactViewport(immediate);
    return immediate;
  }
  if (window.__starpayTgReady) return null;

  await new Promise<void>((resolve) => {
    let settled = false;
    const finish = () => {
      if (settled) return;
      settled = true;
      window.clearTimeout(timer);
      window.removeEventListener("starpay-tg-ready", finish);
      resolve();
    };
    const timer = window.setTimeout(finish, timeoutMs);
    window.addEventListener("starpay-tg-ready", finish, { once: true });
    if (window.__starpayTgReady || getTelegramWebApp()) finish();
  });

  const tg = getTelegramWebApp();
  if (tg) configureTelegramCompactViewport(tg);
  return tg;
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

  useEffect(() => {
    if (!user?.id || publicConfig?.config_version == null) return;
    bindCatalogCacheIdentity(user.id, publicConfig.config_version);
    hydrateCatalogQueryCache(user.id, publicConfig.config_version);
    writeQueryCache(PUBLIC_CONFIG_CACHE_KEY, publicConfig);
  }, [user?.id, publicConfig]);
  const [browserAvatarUrl, setBrowserAvatarUrl] = useState<string | null>(null);
  const [initDataPhotoUrl, setInitDataPhotoUrl] = useState<string | null>(() =>
    readTelegramInitDataPhotoUrl(),
  );
  const syncInitDataPhotoUrl = useCallback((opts?: { bumpSvgCache?: boolean }) => {
    setInitDataPhotoUrl(
      readTelegramInitDataPhotoUrl(
        opts?.bumpSvgCache ? { bust: true } : undefined,
      ),
    );
  }, []);
  const adoptedUserIdRef = useRef<number | null>(null);
  const initialProbeDoneRef = useRef(false);

  // Failsafe: a probe that never answers must not leave the shop on a blank screen forever.
  useEffect(() => {
    const timer = window.setTimeout(() => setRestoreSettled(true), 8_000);
    return () => window.clearTimeout(timer);
  }, []);
  const enterReadyWithUser = useCallback(
    (me: Me) => {
      const adopted = adoptMeOnboardingProgress(me);
      writeSessionHint(true);
      setUser(adopted);
      if (!isDesignMode() && isKnownLanguage(adopted.locale)) {
        writeStoredLocale(adopted.locale);
        setLocale(adopted.locale);
      }
      if (!isDesignMode() && isKnownThemeMode(adopted.theme_mode)) {
        applyDocumentTheme(adoptThemePreference(adopted.theme_mode));
      }
      // Open the gate right away — don't hold splash across a locale router.replace.
      setBoot("ready");
    },
    [setLocale],
  );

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
    syncInitDataPhotoUrl();
  }, [syncInitDataPhotoUrl]);

  useEffect(() => {
    syncInitDataPhotoUrl();
    const onVisible = () => {
      if (document.visibilityState === "visible") {
        syncInitDataPhotoUrl({ bumpSvgCache: true });
        return;
      }
      if (document.visibilityState === "hidden") {
        void apiFetch("/me/profile-photo-flush", { method: "POST" }).catch(() => undefined);
      }
    };
    document.addEventListener("visibilitychange", onVisible);
    return () => document.removeEventListener("visibilitychange", onVisible);
  }, [syncInitDataPhotoUrl]);

  // Profile photo Celery sync finishes seconds after login — pick up avatar_url without reload.
  useEffect(() => {
    if (!user?.id || isDesignMode()) return;
    const timers = [
      window.setTimeout(() => void refreshMe().catch(() => undefined), 4_000),
      window.setTimeout(() => void refreshMe().catch(() => undefined), 14_000),
    ];
    let lastVis = 0;
    const onVisible = () => {
      if (document.visibilityState !== "visible") return;
      const now = Date.now();
      if (now - lastVis < 45_000) return;
      lastVis = now;
      void refreshMe().catch(() => undefined);
    };
    document.addEventListener("visibilitychange", onVisible);
    return () => {
      timers.forEach((t) => window.clearTimeout(t));
      document.removeEventListener("visibilitychange", onVisible);
    };
  }, [user?.id, refreshMe]);

  const updateMe = useCallback((me: Me) => {
    writeSessionHint(true);
    setUser(me);
  }, []);

  const signOut = useCallback(() => {
    const leavingUserId = userRef.current?.id ?? null;
    stopAnalytics();
    if (leavingUserId != null) clearCatalogQueryCache(leavingUserId);
    bindCatalogCacheIdentity(null, null);
    invalidateQueryCache();
    clearSessionExpired();
    writeSessionHint(false);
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
            nftInventoryEnabled: config.nft_inventory_enabled,
          });
          return;
        }

        const bootPath = stripLocale(
          typeof window !== "undefined" ? window.location.pathname : pathname,
        );

        if (isLandingDev() && (isMarketingHomePath(bootPath) || isOfferPublicPath(bootPath))) {
          try {
            const config = await apiFetch<PublicConfig>("/public/config", { skipAuthRefresh: true });
            if (!cancelled) setPublicConfig(config);
          } catch {
            // Landing works without backend.
          }
          if (!cancelled) setBoot("ready");
          return;
        }

        // Kick /public/config immediately while resolving Telegram WebApp (0ms when already loaded).
        const configPromise = apiFetch<PublicConfig>("/public/config", {
          skipAuthRefresh: true,
        }).catch(() => null);

        const tg = await ensureTelegramReady();
        if (cancelled) return;
        syncInitDataPhotoUrl();

        // Mini App never shows the landing: start the /shop navigation now, behind the
        // splash, so it is already there when the gate opens (no blank frame).
        const miniAppOnLanding =
          (isTelegramMiniApp(tg) || isInstalledPwa()) &&
          (isMarketingHomePath(bootPath) || isOfferPublicPath(bootPath));
        if (miniAppOnLanding) router.replace("/shop");

        if (isPublicGuestBootPath(bootPath) && !miniAppOnLanding) {
          const config = await configPromise;
          if (cancelled) return;
          if (config) setPublicConfig(config);
          if (config && isMaintenanceConfig(config)) {
            setBoot("maintenance");
            return;
          }
          setBoot("ready");
          return;
        }

        if (!tg?.initData) {
          // Open web: fetch /me in parallel with /public/config; on 401 use browser-only
          // refresh (which already returns `user`, avoiding a second /me and never polling TG).
          if (!cancelled) setBrowserSessionProbing(true);
          initialProbeDoneRef.current = true;
          let probeConfig: PublicConfig | null = null;
          try {
            const [config, early] = await Promise.all([
              configPromise,
              apiFetch<Me>("/me", { skipAuthRefresh: true }).then(
                (me) => ({ me }),
                (error: unknown) => ({ error }),
              ),
            ]);
            probeConfig = config;
            if (cancelled) return;
            if (config) setPublicConfig(config);
            if (config && isMaintenanceConfig(config)) {
              setBoot("maintenance");
              return;
            }

            const clientTimezone =
              typeof Intl !== "undefined"
                ? Intl.DateTimeFormat().resolvedOptions().timeZone || undefined
                : undefined;

            const loginDevBrowser = async (): Promise<Me | null> => {
              if (!isDevBrowserAuth()) return null;
              try {
                const login = await apiFetch<{ user: Me }>("/auth/dev", {
                  method: "POST",
                  body: JSON.stringify({
                    referral_code: null,
                    timezone: clientTimezone || null,
                  }),
                  skipAuthRefresh: true,
                });
                writeSessionHint(true);
                return login.user;
              } catch {
                return null;
              }
            };

            let me: Me;
            if ("me" in early) {
              me = early.me;
            } else {
              const failure = early.error;
              // Only an expired access cookie (401) is worth a refresh; network / 5xx → guest view.
              if (!(failure instanceof ClientApiError && failure.status === 401)) throw failure;
              const refreshed = await refreshBrowserSession<Me>();
              if (refreshed.state === "ok") {
                me = refreshed.user ?? (await apiFetch<Me>("/me", { skipAuthRefresh: true }));
              } else {
                const devMe = await loginDevBrowser();
                if (devMe) {
                  me = devMe;
                } else {
                  if (refreshed.state === "denied") writeSessionHint(false);
                  throw new ClientApiError("AUTH_REQUIRED", "", 401);
                }
              }
            }
            if (cancelled) return;
            startAnalyticsSession();
            enterReadyWithUser(me);
            kickWarmAppData({
              locale: me.locale || locale,
              userId: me.id,
              configVersion: config?.config_version,
              nftInventoryEnabled: config?.nft_inventory_enabled,
            });
            return;
          } catch {
            if (!cancelled) {
              setBoot("ready");
              kickWarmAppData({
                locale,
                userId: null,
                nftInventoryEnabled: probeConfig?.nft_inventory_enabled,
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

        // Mini App: run auth in parallel with /public/config.
        // Brand-new users (no session hint) go straight to POST /auth/telegram (1 round-trip).
        // Returning users try GET /me (skipAuthRefresh) and fall straight to POST /auth/telegram on 401.
        const referralCode = tg.initDataUnsafe?.start_param || undefined;
        const clientTimezone =
          typeof Intl !== "undefined"
            ? Intl.DateTimeFormat().resolvedOptions().timeZone || undefined
            : undefined;

        const loginWithTelegram = async (): Promise<Me> => {
          const login = await apiFetch<{ user: Me }>("/auth/telegram", {
            method: "POST",
            body: JSON.stringify({
              referral_code: referralCode || null,
              timezone: clientTimezone || null,
            }),
            skipAuthRefresh: true,
          });
          return login.user;
        };

        const resolveMiniAppUser = async (): Promise<Me> => {
          if (!hasSessionHint()) {
            return loginWithTelegram();
          }
          try {
            const me = await apiFetch<Me>("/me", { skipAuthRefresh: true });
            if (me.telegram_id && tg.initDataUnsafe?.user?.id && me.telegram_id !== tg.initDataUnsafe.user.id) {
              await apiFetch("/auth/logout", { method: "POST", skipAuthRefresh: true }).catch(() => undefined);
              writeSessionHint(false);
              return loginWithTelegram();
            }
            return me;
          } catch (error) {
            const err = error as ClientApiError;
            if (err.code === "USER_BLOCKED" || err.code === "MAINTENANCE_MODE") throw error;
            return loginWithTelegram();
          }
        };

        const [config, authOutcome] = await Promise.all([
          configPromise,
          resolveMiniAppUser().then(
            (me) => ({ me }),
            (error: unknown) => ({ error }),
          ),
        ]);
        if (cancelled) return;
        if (config) setPublicConfig(config);
        if (config && isMaintenanceConfig(config)) {
          setBoot("maintenance");
          return;
        }

        if ("me" in authOutcome) {
          startAnalyticsSession();
          enterReadyWithUser(authOutcome.me);
          kickWarmAppData({
            locale: authOutcome.me.locale || locale,
            userId: authOutcome.me.id,
            configVersion: config?.config_version,
            nftInventoryEnabled: config?.nft_inventory_enabled,
          });
          return;
        }

        const err = authOutcome.error as ClientApiError;
        if (err?.code === "USER_BLOCKED") {
          setBoot("blocked");
          return;
        }
        if (err?.code === "MAINTENANCE_MODE") {
          setBoot("maintenance");
          return;
        }
        if (isTelegramMiniApp()) {
          showToast(localizeApiError(authOutcome.error, locale), "error");
          setBoot("session_expired");
        } else {
          handleBrowserAuthLoss();
          setBoot("ready");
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
      void refreshBrowserSession<Me>()
        .then(async (res) => {
          if (res.state === "ok") {
            if (res.user) {
              writeSessionHint(true);
              setUser(adoptMeOnboardingProgress(res.user));
              return;
            }
            // A failed /me here is not a lost session — apiFetch already ends it on a real 401.
            await refreshMe().catch((error: unknown) => {
              console.warn("[auth] session refresh: /me failed", error);
            });
            return;
          }
          // Only a definitive refusal signs the user out; network / 5xx keep the session.
          if (res.state === "denied") {
            writeSessionHint(false);
            if (userRef.current) handleBrowserAuthLoss();
          }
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

  // Open web only (never Mini App): silently resolve avatar via Fragment when the user has a username.
  // No username → skip request and let UserAvatar render the letter initial.
  useEffect(() => {
    if (isDesignMode() || isTelegramMiniApp()) {
      setBrowserAvatarUrl(null);
      return;
    }
    const username = (user?.telegram_username || "").trim();
    if (!user || !username) {
      setBrowserAvatarUrl(null);
      return;
    }
    let cancelled = false;
    void apiFetch<{ photo_url?: string | null }>("/me/avatar", { skipAuthRefresh: true })
      .then((res) => {
        if (!cancelled) setBrowserAvatarUrl(res.photo_url || null);
      })
      .catch(() => {
        if (!cancelled) setBrowserAvatarUrl(null);
      });
    return () => {
      cancelled = true;
    };
  }, [user?.id, user?.telegram_username]);

  const profileDisplayName = useMemo(() => {
    if (!user) return "User";
    const full = `${user.telegram_first_name || ""} ${user.telegram_last_name || ""}`.trim();
    return full || (user.telegram_username ? `@${user.telegram_username}` : "User");
  }, [user]);

  const storedAvatar = (user?.avatar_url || "").trim() || null;
  const storedAvatarThumb = (user?.avatar_thumb_url || "").trim() || null;
  const avatarUrl = resolveUserPhotoUrl(storedAvatar, profileDisplayName);
  const avatarThumbUrl = resolveUserPhotoUrl(storedAvatarThumb, profileDisplayName);
  const browserResolved = isTelegramMiniApp()
    ? null
    : resolveUserPhotoUrl(browserAvatarUrl, profileDisplayName);
  /** Stored CDN when initData is primary (Mini App) or open-web fallback. */
  const telegramPhotoUrl = isTelegramMiniApp()
    ? avatarThumbUrl ?? avatarUrl
    : browserResolved;

  useEffect(() => {
    warmImageUrl(storedAvatarThumb || storedAvatar);
    warmImageUrl(storedAvatar);
  }, [storedAvatar, storedAvatarThumb]);

  const value = useMemo(
    () => ({
      user,
      locale,
      setLocale,
      photoUrl: avatarUrl,
      photoThumbUrl: avatarThumbUrl,
      initDataPhotoUrl,
      telegramPhotoUrl,
      publicConfig,
      refreshMe,
      updateMe,
      sessionRestorePending,
    }),
    [
      user,
      locale,
      setLocale,
      avatarUrl,
      avatarThumbUrl,
      initDataPhotoUrl,
      telegramPhotoUrl,
      publicConfig,
      refreshMe,
      updateMe,
      sessionRestorePending,
    ],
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
