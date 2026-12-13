"use client";

import { MagnifyingGlass, User, X } from "@phosphor-icons/react";
import {
  forwardRef,
  useCallback,
  useEffect,
  useImperativeHandle,
  useMemo,
  useRef,
  useState,
} from "react";

import { useAuth } from "@/components/auth-provider";
import { Spinner } from "@/components/ui/spinner";
import { apiFetch } from "@/lib/api";
import { showApiErrorToast } from "@/lib/api-errors";
import { cn } from "@/lib/cn";
import { dictionaries } from "@/lib/i18n";
import {
  isValidTelegramUsername,
  normalizeTelegramUsername,
} from "@/lib/orders";
import {
  fetchQueryCache,
  isQueryCacheFresh,
  peekQueryCache,
} from "@/lib/query-cache";
import { showToast } from "@/lib/toast-store";

const VALIDATE_STALE_MS = 5 * 60_000;

type RecipientState = "idle" | "checking" | "valid" | "invalid" | "missing_self";

type RecipientInfo = {
  username: string;
  firstName: string;
  lastName: string;
  photoUrl: string | null;
};

type ValidateApiResult = {
  ok: boolean;
  username: string;
  name?: string;
  photo_url?: string | null;
};

export type RecipientUsernameState = {
  username: string;
  normalized: string;
  valid: boolean;
  checking: boolean;
};

export type RecipientUsernameFieldHandle = {
  validate: (raw?: string) => void;
};

function recipientCacheKey(handle: string, asset = "STARS", months?: number, giftId?: string) {
  const upper = asset.toUpperCase();
  if (upper === "PREMIUM") {
    return `recipients:validate:v3:PREMIUM:${months ?? 3}:${handle}`;
  }
  if (upper === "GIFTS") {
    return `recipients:validate:v3:GIFTS:${giftId || ""}:${handle}`;
  }
  if (upper === "NFT") {
    return `recipients:validate:v3:NFT:${handle}`;
  }
  return `recipients:validate:v3:STARS:${handle}`;
}

function formatPersonName(firstName: string, lastName: string, fallback = ""): string {
  return `${firstName.trim()} ${lastName.trim()}`.trim() || fallback;
}

function splitPersonName(fullName: string): { firstName: string; lastName: string } {
  const parts = fullName.trim().split(/\s+/).filter(Boolean);
  if (!parts.length) return { firstName: "", lastName: "" };
  return { firstName: parts[0], lastName: parts.slice(1).join(" ") };
}

function selfTelegramPhoto(): string | null {
  if (typeof window === "undefined") return null;
  return (
    (
      window as Window & {
        Telegram?: { WebApp?: { initDataUnsafe?: { user?: { photo_url?: string } } } };
      }
    ).Telegram?.WebApp?.initDataUnsafe?.user?.photo_url || null
  );
}

function selfTelegramUsername(): string {
  if (typeof window === "undefined") return "";
  return normalizeTelegramUsername(
    (
      window as Window & {
        Telegram?: { WebApp?: { initDataUnsafe?: { user?: { username?: string } } } };
      }
    ).Telegram?.WebApp?.initDataUnsafe?.user?.username || "",
  );
}

function selfTelegramNames(): { firstName: string; lastName: string } {
  if (typeof window === "undefined") return { firstName: "", lastName: "" };
  const tg = (
    window as Window & {
      Telegram?: {
        WebApp?: { initDataUnsafe?: { user?: { first_name?: string; last_name?: string } } };
      };
    }
  ).Telegram?.WebApp?.initDataUnsafe?.user;
  return {
    firstName: (tg?.first_name || "").trim(),
    lastName: (tg?.last_name || "").trim(),
  };
}

export const RecipientUsernameField = forwardRef<
  RecipientUsernameFieldHandle,
  {
    inputId?: string;
    forceError?: boolean;
    onStateChange?: (state: RecipientUsernameState) => void;
    /** Catalog asset for Fragment/Telethon recipient lookup (default STARS). */
    asset?: "STARS" | "PREMIUM" | "GIFTS" | "NFT";
    /** Premium gift months — used only when asset is PREMIUM. */
    months?: number;
    /** Telegram gift id — privacy check for GIFTS validate. */
    giftId?: string;
  }
>(function RecipientUsernameField(
  {
    inputId = "starpay-username",
    forceError = false,
    onStateChange,
    asset = "STARS",
    months = 3,
    giftId,
  },
  ref,
) {
  const { locale, user, initDataPhotoUrl } = useAuth();
  const t = dictionaries[locale];
  const upper = asset.toUpperCase();
  const productAsset =
    upper === "PREMIUM"
      ? "PREMIUM"
      : upper === "GIFTS"
        ? "GIFTS"
        : upper === "NFT"
          ? "NFT"
          : "STARS";
  const premiumMonths = productAsset === "PREMIUM" ? months : undefined;

  const [username, setUsername] = useState("");
  const [recipientState, setRecipientState] = useState<RecipientState>("idle");
  const [recipientInfo, setRecipientInfo] = useState<RecipientInfo | null>(null);

  const validateSeq = useRef(0);
  const lastValidatedHandle = useRef("");
  const recipientStateRef = useRef<RecipientState>("idle");
  const recipientInfoRef = useRef<RecipientInfo | null>(null);
  recipientStateRef.current = recipientState;
  recipientInfoRef.current = recipientInfo;

  const usernameNormalized = normalizeTelegramUsername(username);
  const usernameFormatOk = isValidTelegramUsername(usernameNormalized);
  const recipientOk = recipientState === "valid" && usernameFormatOk;
  const recipientChecking = recipientState === "checking";
  const recipientLocked = recipientState === "valid" && !!recipientInfo;

  const selfHandle = useMemo(
    () =>
      normalizeTelegramUsername(user?.telegram_username || "") || selfTelegramUsername(),
    [user?.telegram_username],
  );
  const isMyselfSelected =
    !!usernameNormalized && !!selfHandle && usernameNormalized === selfHandle;

  useEffect(() => {
    onStateChange?.({
      username,
      normalized: usernameNormalized,
      valid: recipientOk,
      checking: recipientChecking,
    });
  }, [username, usernameNormalized, recipientOk, recipientChecking, onStateChange]);

  const buildSelfRecipientInfo = useCallback(
    (handle: string): RecipientInfo | null => {
      const fromTg = selfTelegramNames();
      const firstName = (fromTg.firstName || user?.telegram_first_name || "").trim();
      const lastName = (fromTg.lastName || user?.telegram_last_name || "").trim();
      if (!firstName && !lastName && !handle) return null;
      return {
        username: handle,
        firstName,
        lastName,
        photoUrl: initDataPhotoUrl || selfTelegramPhoto(),
      };
    },
    [initDataPhotoUrl, user?.telegram_first_name, user?.telegram_last_name],
  );

  const applyValidateResult = useCallback(
    (res: ValidateApiResult, requestedHandle: string) => {
      const confirmed = normalizeTelegramUsername(res.username || requestedHandle);
      const mine =
        normalizeTelegramUsername(user?.telegram_username || "") || selfTelegramUsername();
      const isSelf = !!mine && confirmed === mine;
      const fromApi = splitPersonName(res.name || "");
      let firstName = "";
      let lastName = "";
      let photoUrl: string | null = res.photo_url || null;
      if (isSelf) {
        const fromTg = selfTelegramNames();
        firstName = fromTg.firstName || user?.telegram_first_name || fromApi.firstName;
        lastName = fromTg.lastName || user?.telegram_last_name || fromApi.lastName;
        photoUrl = initDataPhotoUrl || selfTelegramPhoto() || photoUrl;
      } else {
        firstName = fromApi.firstName;
        lastName = fromApi.lastName;
      }
      setUsername(confirmed);
      setRecipientInfo({
        username: confirmed,
        firstName: firstName.trim(),
        lastName: lastName.trim(),
        photoUrl,
      });
      lastValidatedHandle.current = confirmed;
      setRecipientState("valid");
    },
    [initDataPhotoUrl, user?.telegram_username, user?.telegram_first_name, user?.telegram_last_name],
  );

  const validateRecipient = useCallback(
    async (raw: string, opts?: { soft?: boolean }) => {
      const soft = opts?.soft === true;
      const handle = normalizeTelegramUsername(raw);
      if (!handle) {
        setRecipientState("idle");
        setRecipientInfo(null);
        lastValidatedHandle.current = "";
        return;
      }
      if (!isValidTelegramUsername(handle)) {
        setRecipientState("invalid");
        setRecipientInfo(null);
        lastValidatedHandle.current = "";
        return;
      }
      if (
        lastValidatedHandle.current === handle &&
        recipientStateRef.current === "valid" &&
        recipientInfoRef.current
      ) {
        return;
      }

      const cacheKey = recipientCacheKey(handle, productAsset, premiumMonths, giftId);
      const cached = peekQueryCache<ValidateApiResult>(cacheKey);
      if (cached?.ok && isQueryCacheFresh(cacheKey, VALIDATE_STALE_MS)) {
        applyValidateResult(cached, handle);
        return;
      }

      const seq = ++validateSeq.current;
      const keepValidUi =
        soft &&
        lastValidatedHandle.current === handle &&
        recipientStateRef.current === "valid" &&
        Boolean(recipientInfoRef.current);
      if (!keepValidUi) {
        setRecipientState("checking");
      }
      try {
        const body: { username: string; asset: string; months?: number; gift_id?: string } = {
          username: handle,
          asset: productAsset,
        };
        if (productAsset === "PREMIUM") {
          body.months = premiumMonths ?? 3;
        }
        if (productAsset === "GIFTS" && giftId) {
          body.gift_id = giftId;
        }
        const res = await fetchQueryCache(cacheKey, () =>
          apiFetch<ValidateApiResult>("/recipients/validate", {
            method: "POST",
            body: JSON.stringify(body),
          }),
        );
        if (seq !== validateSeq.current) return;
        applyValidateResult(res, handle);
      } catch (err) {
        if (seq !== validateSeq.current) return;
        lastValidatedHandle.current = "";
        setRecipientState("invalid");
        setRecipientInfo(null);
        showApiErrorToast(err, locale);
      }
    },
    [applyValidateResult, locale, premiumMonths, productAsset, giftId],
  );

  // Product switch (Stars ↔ Premium): full re-check.
  useEffect(() => {
    lastValidatedHandle.current = "";
    const handle = normalizeTelegramUsername(username);
    if (!handle || !isValidTelegramUsername(handle)) return;
    void validateRecipient(handle);
    // eslint-disable-next-line react-hooks/exhaustive-deps -- product only
  }, [productAsset]);

  // Premium months switch: keep valid UI — selection is not a username change.
  useEffect(() => {
    const handle = normalizeTelegramUsername(username);
    if (!handle || !isValidTelegramUsername(handle)) return;
    if (recipientStateRef.current === "valid" && lastValidatedHandle.current === handle) {
      return;
    }
    void validateRecipient(handle);
    // eslint-disable-next-line react-hooks/exhaustive-deps -- months only
  }, [premiumMonths]);

  useImperativeHandle(
    ref,
    () => ({
      validate: (raw) => {
        void validateRecipient(raw ?? username);
      },
    }),
    [validateRecipient, username],
  );

  const selectMyself = useCallback(() => {
    if (recipientStateRef.current === "checking") return;
    const fromMe = normalizeTelegramUsername(user?.telegram_username || "");
    const mine = fromMe || selfTelegramUsername();
    if (!mine) {
      setRecipientState("missing_self");
      setRecipientInfo(null);
      showToast(t.usernameMissingSelf, "error", 3500);
      return;
    }
    const optimistic = buildSelfRecipientInfo(mine);
    if (optimistic) {
      setUsername(mine);
      setRecipientInfo(optimistic);
      lastValidatedHandle.current = mine;
      setRecipientState("valid");
    } else {
      setUsername(mine);
    }
    void validateRecipient(mine, { soft: true });
  }, [buildSelfRecipientInfo, user?.telegram_username, validateRecipient, t.usernameMissingSelf]);

  const clearUsername = () => {
    if (recipientStateRef.current === "checking") return;
    validateSeq.current += 1;
    lastValidatedHandle.current = "";
    setUsername("");
    setRecipientState("idle");
    setRecipientInfo(null);
  };

  const usernameIssue =
    forceError || recipientState === "invalid" || recipientState === "missing_self"
      ? !usernameNormalized
        ? t.usernameRequired
        : !usernameFormatOk || recipientState === "invalid"
          ? t.invalidUsername
          : recipientState === "missing_self"
            ? t.usernameMissingSelf
            : ""
      : "";

  const usernameLeftIcon = recipientChecking ? (
    <Spinner size={18} className="text-muted" label={t.usernameChecking} />
  ) : recipientLocked ? (
    recipientInfo.photoUrl ? (
      // eslint-disable-next-line @next/next/no-img-element
      <img
        src={recipientInfo.photoUrl}
        alt=""
        width={28}
        height={28}
        className="h-7 w-7 min-h-7 min-w-7 shrink-0 rounded-full object-cover"
      />
    ) : (
      <User size={18} weight="regular" className="text-muted" aria-hidden />
    )
  ) : (
    <MagnifyingGlass size={18} className="text-muted" weight="regular" aria-hidden />
  );

  // Photo is 28×28; icons sit in a 22×22 slot at left-5. Nudge photo left so centers match Stars.
  const hasPhoto = recipientLocked && !!recipientInfo?.photoUrl;
  const leftIconSlot = (
    <span
      className={cn(
        "pointer-events-none absolute top-1/2 flex shrink-0 -translate-y-1/2 items-center justify-center",
        hasPhoto ? "left-[17px] h-7 w-7" : "left-5 h-[22px] w-[22px]",
      )}
    >
      {usernameLeftIcon}
    </span>
  );

  return (
    <section>
      <div className="mb-2 flex items-center justify-between gap-2">
        <label htmlFor={inputId} className="text-[12.5px] font-semibold text-foreground">
          {t.usernameLabel}
        </label>
        {!isMyselfSelected ? (
          <button
            type="button"
            onMouseDown={(e) => e.preventDefault()}
            onClick={selectMyself}
            disabled={recipientChecking}
            className={cn(
              "text-[11.5px] font-medium text-primary hover:text-primary-hover",
              recipientChecking && "pointer-events-none opacity-40",
            )}
          >
            {t.selectMyself}
          </button>
        ) : null}
      </div>
      <div
        className={cn(
          "relative transition-opacity",
          recipientChecking && "pointer-events-none opacity-50",
        )}
      >
        {recipientLocked ? (
          <div
            className={cn(
              "starpay-field flex h-12 w-full items-center rounded-full border border-border bg-surface pl-14 pr-10",
              "text-[12.5px] font-medium text-foreground",
            )}
            aria-label={t.usernameLabel}
          >
            {leftIconSlot}
            <span className="truncate">
              {formatPersonName(
                recipientInfo.firstName,
                recipientInfo.lastName,
                `${recipientInfo.username}`,
              )}
            </span>
            <button
              type="button"
              onMouseDown={(e) => e.preventDefault()}
              onClick={clearUsername}
              disabled={recipientChecking}
              aria-label={t.clearInput}
              className="absolute right-3.5 top-1/2 flex h-7 w-7 -translate-y-1/2 items-center justify-center rounded-md text-muted hover:text-foreground"
            >
              <X size={18} weight="bold" aria-hidden />
            </button>
          </div>
        ) : (
          <>
            {leftIconSlot}
            <input
              id={inputId}
              className={cn(
                "starpay-field h-12 w-full rounded-full border border-border bg-surface text-[12.5px] font-medium text-foreground outline-none focus:border-primary",
                "pl-14",
                username.trim() ? "pr-10" : "pr-3",
              )}
              value={username}
              autoCapitalize="off"
              autoCorrect="off"
              spellCheck={false}
              placeholder={t.usernamePlaceholder}
              disabled={recipientChecking}
              aria-busy={recipientChecking || undefined}
              onChange={(e) => {
                lastValidatedHandle.current = "";
                setUsername(e.target.value.replace(/^@/, ""));
                setRecipientState("idle");
                setRecipientInfo(null);
              }}
              onBlur={() => {
                void validateRecipient(username);
              }}
              onKeyDown={(e) => {
                if (e.key !== "Enter") return;
                e.preventDefault();
                (e.currentTarget as HTMLInputElement).blur();
              }}
            />
            {username.trim() ? (
              <button
                type="button"
                onMouseDown={(e) => e.preventDefault()}
                onClick={clearUsername}
                disabled={recipientChecking}
                aria-label={t.clearInput}
                className="absolute right-3.5 top-1/2 flex h-7 w-7 -translate-y-1/2 items-center justify-center rounded-md text-muted hover:text-foreground"
              >
                <X size={18} weight="bold" aria-hidden />
              </button>
            ) : null}
          </>
        )}
      </div>
      <p
        className={cn(
          "mt-2 min-h-4 text-[11.5px] leading-4",
          usernameIssue ? "text-destructive" : "invisible",
        )}
        aria-live="polite"
      >
        {usernameIssue || "\u00a0"}
      </p>
    </section>
  );
});
