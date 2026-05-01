import { useState, useRef } from "react";
import { useTranslation } from "react-i18next";
import { useQueryClient } from "@tanstack/react-query";
import { Users, Copy } from "lucide-react";
import { Header } from "@/components/layout/Header";
import { AppLayout } from "@/components/layout/AppLayout";
import { showToast } from "@/store/toastStore";
import {
  useReferral,
  useClaimRewards,
  type FriendItem,
} from "@/hooks/useRewards";
import { useAuth } from "@/providers/AuthProvider";
import { formatNumber } from "@/lib/utils";
import { StarIcon } from "@/components/ui/StarIcon";

export function ReferralPage() {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const { user } = useAuth();
  const { data: referralData, isLoading: isReferralLoading } = useReferral();
  const claimRewards = useClaimRewards();
  const [copied, setCopied] = useState(false);

  const pendingFriendIds = useRef<Set<number>>(new Set());
  const claimTimer = useRef<ReturnType<typeof setTimeout> | null>(null);

  const TABS = [
    { name: t("pages.stars.title"), url: "/stars" },
    { name: t("pages.referral.tabName"), url: "/referral" },
    // { name: t('pages.rankings.tabName'), url: '/rankings' },
    { name: t("pages.orders.tabName"), url: "/orders" },
  ];

  const refCode = referralData?.referral_code;
  const botUser = referralData?.bot_username;
  const refLink = refCode
    ? `https://t.me/${botUser}?start=ref_${refCode}`
    : "—";
  const maxPct = referralData?.referrer_max_pct ?? 10.0;
  const friends = referralData?.friends || [];
  const referrer = referralData?.referred_by;

  const handleCopy = () => {
    if (!refCode) return;
    navigator.clipboard
      .writeText(refLink)
      .then(() => {
        setCopied(true);
        showToast(t("pages.referral.linkCopied") || "Copied!", "success");
        setTimeout(() => setCopied(false), 2000);
      })
      .catch(() => showToast(t("common.error") || "Copy failed", "error"));
  };

  const handleInvite = async () => {
    if (!refCode) return;
    const tg = (window as any).Telegram?.WebApp;
    const message = `${t("pages.referral.shareMessage")}\n\n${refLink}`;
    const shareUrl = `https://t.me/share/url?text=${encodeURIComponent(message)}`;

    if (tg?.openTelegramLink && typeof tg.openTelegramLink === "function") {
      try {
        tg.openTelegramLink(shareUrl);
        return;
      } catch {
        // Fallback to browser sharing if native WebApp link opening fails.
      }
    }

    if (navigator.share && typeof navigator.share === "function") {
      try {
        await navigator.share({ text: message, url: refLink });
        return;
      } catch {
        // Continue to fallback if share failed or was canceled.
      }
    }

    const newWindow = window.open(shareUrl, "_blank", "noopener,noreferrer");
    if (!newWindow) {
      try {
        window.location.href = shareUrl;
      } catch {
        showToast(
          t("pages.referral.inviteFailed") ||
            "Invite failed. Please try again.",
          "error",
        );
      }
      return;
    }

    if (newWindow.closed) {
      showToast(
        t("pages.referral.inviteFailed") || "Invite failed. Please try again.",
        "error",
      );
    }
  };

  const getTelegramUsername = (): string | null => {
    const tg = (window as any).Telegram?.WebApp;
    return tg?.initDataUnsafe?.user?.username ?? null;
  };

  const handleClaimSingle = (friendId: number, amount: number) => {
    if (amount <= 0) {
      showToast(t("pages.referral.nothingToClaim"), "warning");
      return;
    }
    if (amount < 50) {
      showToast(t("pages.referral.minClaimAmount"), "warning");
      return;
    }
    const username = getTelegramUsername();
    if (!username) {
      showToast(t("pages.stars.usernameRequiredAlert"), "warning");
      return;
    }

    pendingFriendIds.current.add(friendId);
    if (claimTimer.current) clearTimeout(claimTimer.current);
    claimTimer.current = setTimeout(async () => {
      const ids = [...pendingFriendIds.current];
      pendingFriendIds.current.clear();
      try {
        await claimRewards.mutateAsync({
          types: ["referral", "invite_bonus"],
          invited_ids: ids,
          username,
        });
        queryClient.invalidateQueries({ queryKey: ["referral"] });
      } catch (error: any) {
        showToast(error.message || t("pages.referral.claimFailed"), "error");
      }
    }, 1500);
  };

  const handleClaimReferrer = async (amount: number) => {
    if (amount <= 0) {
      showToast(t("pages.referral.nothingToClaim"), "warning");
      return;
    }
    if (amount < 50) {
      showToast(t("pages.referral.minClaimAmount"), "warning");
      return;
    }
    const username = getTelegramUsername();
    if (!username) {
      showToast(t("pages.stars.usernameRequiredAlert"), "warning");
      return;
    }
    try {
      if (!user?.id) {
        throw new Error(t("pages.referral.claimFailed") || "Claim failed");
      }
      await claimRewards.mutateAsync({
        types: ["invited", "invite_bonus"],
        invited_ids: [user.id],
        username,
      });
      queryClient.invalidateQueries({ queryKey: ["referral"] });
    } catch (error: any) {
      showToast(error.message || t("pages.referral.claimFailed"), "error");
    }
  };

  const handleClaimAll = () => {
    const claimableFriends = friends.filter((f) => f.claimable_stars > 0);
    let totalClaimable = claimableFriends.reduce(
      (sum, f) => sum + f.claimable_stars,
      0,
    );

    const referrerClaimable = referrer?.claimable_stars || 0;
    totalClaimable += referrerClaimable;

    if (totalClaimable <= 0) {
      showToast(t("pages.referral.nothingToClaim"), "warning");
      return;
    }
    if (totalClaimable < 50) {
      showToast(t("pages.referral.minClaimAmount"), "warning");
      return;
    }
    claimableFriends.forEach((f) => {
      pendingFriendIds.current.add(f.id);
    });
    if (claimTimer.current) clearTimeout(claimTimer.current);
    claimTimer.current = setTimeout(async () => {
      const ids = [...pendingFriendIds.current];
      pendingFriendIds.current.clear();
      if (user?.id) {
        ids.push(user.id);
      }
      const username = getTelegramUsername();
      if (!username) {
        showToast(t("pages.stars.usernameRequiredAlert"), "warning");
        return;
      }
      try {
        const payload: any = {
          types: ["referral", "invite_bonus", "invited"],
          username,
        };
        if (ids.length > 0) {
          payload.invited_ids = ids;
        }
        await claimRewards.mutateAsync(payload);
        queryClient.invalidateQueries({ queryKey: ["referral"] });
      } catch (error: any) {
        showToast(error.message || t("pages.referral.claimFailed"), "error");
      }
    }, 500);
  };

  const renderProgressBar = (
    completed: number,
    max: number,
    vibrant = false,
    gap = 8,
    paddingY = 5,
    paddingX = 5,
  ) => {
    const safeMax = max || 1;
    const totalPct = Math.min(completed / safeMax, 1);
    const filled = totalPct * safeMax;

    return (
      <div
        className="w-full relative rounded-full bg-white/[0.03] overflow-hidden"
        style={{
          padding: `${paddingY}px ${paddingX}px`,
          gap: `${gap}px`,
          height: `${12 + paddingY * 2}px`,
          display: "flex",
          alignItems: "center",
          justifyContent: "center",
        }}
      >
        {Array.from({ length: safeMax }).map((_, i) => {
          const fillAmount = Math.min(Math.max(filled - i, 0), 1);

          return (
            <div
              key={i}
              className="flex-1 h-full bg-white/[0.08] rounded-full relative overflow-hidden"
            >
              {/* 
                THE "PHYSICAL DRAPE" FIX:
                Ensures the gradient color is 100% continuous across all gaps.
              */}
              {fillAmount > 0 && (
                <div
                  className="absolute inset-y-0 h-full transition-opacity duration-300"
                  style={{
                    width: `calc(${safeMax * 100}% + ${(safeMax - 1) * gap}px)`,
                    left: `calc(-${i * 100}% - ${i * gap}px)`,
                    background: vibrant
                      ? "linear-gradient(to right, #F9A42F, #F04A23)"
                      : "#F9A42F",
                    // Use mask-image to clip the fill within the segment accurately
                    WebkitMaskImage: `linear-gradient(to right, black ${fillAmount * 100}%, transparent ${fillAmount * 100}%)`,
                    maskImage: `linear-gradient(to right, black ${fillAmount * 100}%, transparent ${fillAmount * 100}%)`,
                  }}
                />
              )}
            </div>
          );
        })}
      </div>
    );
  };

  return (
    <AppLayout
      subNav={
        <div className="sub-navbar flex justify-center items-center py-3 px-3.5 bg-primary gap-2">
          <button
            onClick={handleInvite}
            disabled={!refCode}
            className="flex-1 h-12 bg-accent text-black p-3 rounded-full font-medium text-sm disabled:opacity-60 disabled:cursor-not-allowed transition-opacity"
          >
            {t("pages.referral.inviteFriend")}
          </button>
          <button
            onClick={handleCopy}
            title={
              copied
                ? t("common.copied") || "Copied!"
                : t("pages.referral.copyLink") || "Copy link"
            }
            className="shrink-0 p-3.5 rounded-full bg-accent text-black"
          >
            <Copy className="w-5 h-5 rotate-90" />
          </button>
        </div>
      }
    >
      <Header tabs={TABS} activeTab={t("pages.referral.tabName")} />
      <main className="pt-4 space-y-6 pb-28">
        <div className="space-y-4">
          {/* ── Instructions & Referral Link ── */}
          <section className="bg-secondary py-2.5 px-3.5 rounded-full flex flex-col gap-4 relative overflow-hidden">
            {/* Decorative Background */}
            <div className="absolute -top-10 -right-10 w-32 h-32 bg-accent/10 rounded-full blur-2xl pointer-events-none" />

            <div className="flex items-center gap-4">
              <div className="w-12 h-12 bg-accent rounded-full flex items-center justify-center bg-accent/10 rounded-full shrink-0">
                <StarIcon className="w-6 h-6" color="#000000" />
              </div>

              <div className="flex-1 flex flex-col gap-1">
                <h2 className="text-[13px] font-medium text-white">
                  {t("pages.referral.inviteTitle")}
                </h2>
                <p className="text-[13px] text-on-secondary leading-relaxed">
                  {t("pages.referral.inviteSubtitle", { maxPct })}
                </p>
              </div>
            </div>
          </section>

          {friends.length > 0 && (
            <>
              {/* ── Global Percentage Panel ── */}
              <section className="bg-secondary rounded-[16px] py-4 px-3.5 flex flex-col gap-4">
                <div className="flex items-center justify-between">
                  <div className="flex flex-col gap-1">
                    <h3 className="text-[13px] font-medium text-white">
                      {t("pages.referral.yourPercentage") || "Your Percentage"}
                    </h3>
                    <span className="text-[13px] text-on-secondary">
                      {t("pages.referral.percentageDesc") ||
                        "Earned from all friends' purchases"}
                    </span>
                  </div>
                  <span className="text-2xl font-medium text-accent">
                    {referralData?.summary?.percentage !== undefined
                      ? referralData.summary.percentage.toFixed(1)
                      : "2.0"}
                    %
                  </span>
                </div>

                <hr className="h-0 border-t border-[#7A7A7A33]" />

                <div className="flex flex-col gap-2">
                  <div className="flex items-center justify-between text-[12px]">
                    <span className="text-[12px] text-white font-medium">
                      {t("pages.referral.activity") || "Activity"}
                    </span>
                    <span
                      className={
                        "text-[12px] font-medium " +
                        (referralData?.summary?.days_since_last_newbie !==
                          undefined &&
                        referralData.summary.days_since_last_newbie < 30
                          ? "text-accent"
                          : "text-on-secondary")
                      }
                    >
                      {referralData?.summary?.days_since_last_newbie !==
                        undefined &&
                      referralData.summary.days_since_last_newbie < 30
                        ? t("pages.referral.daysLeftCount", {
                            count:
                              30 - referralData.summary.days_since_last_newbie,
                          })
                        : t("pages.referral.inactive") || "Inactive"}
                    </span>
                  </div>
                  {renderProgressBar(
                    referralData?.summary?.days_since_last_newbie !==
                      undefined &&
                      referralData.summary.days_since_last_newbie < 30
                      ? 30 - referralData.summary.days_since_last_newbie
                      : 0,
                    30,
                    true,
                    6,
                    5,
                    7,
                  )}
                </div>
              </section>
            </>
          )}
        </div>

        {/* ── Referred By ── */}
        {referrer && (
          <section className="flex flex-col gap-3">
            <div className="flex items-center justify-left px-1">
              <div className="flex items-center gap-2">
                <h3 className="text-sm font-medium flex items-center">
                  {t("pages.referral.referredBy")}
                </h3>
              </div>
            </div>

            <div className="flex flex-col gap-2">
              <div className="bg-secondary rounded-[16px] pt-3 pb-[13.25px] px-3.5 flex flex-col gap-3">
                <div className="flex items-center justify-between">
                  <div className="flex gap-2 flex-1 min-w-0 pr-4">
                    <div className="flex items-center gap-2">
                      {referrer.username ? (
                        <a
                          href={`https://t.me/${referrer.username.replace("@", "")}`}
                          target="_blank"
                          rel="noopener noreferrer"
                          className="font-medium text-[13px] text-accent truncate"
                        >
                          {referrer.username.replace("@", "")}
                        </a>
                      ) : (
                        <span className="font-medium text-[13px] text-accent truncate">
                          {referrer.first_name ||
                            referrer.telegram_id ||
                            referrer.id}
                        </span>
                      )}
                    </div>
                    {referrer.claimable_stars > 0 && (
                      <>
                        <div className="flex items-center">
                          <span className="text-[13px] font-medium text-on-secondary">
                            •
                          </span>
                        </div>
                        <div className="flex items-center gap-1.5">
                          <span className="text-[13px] font-medium text-white">
                            {formatNumber(referrer.claimable_stars)}
                          </span>
                          <StarIcon className="w-4.5 h-4.5" />
                        </div>
                      </>
                    )}
                  </div>

                  {/* Individual Claim Button */}
                  <div>
                    <button
                      onClick={() =>
                        handleClaimReferrer(referrer.claimable_stars)
                      }
                      className={
                        "flex justify-center items-center shrink-0 px-4.5 py-2 rounded-full text-[11px] font-medium bg-accent text-black" +
                        (referrer.claimable_stars > 0 ? "" : " invisible")
                      }
                    >
                      {t("pages.referral.claim")}
                    </button>
                  </div>
                </div>
                <div className="flex flex-col gap-1.5">
                  <div className="flex justify-between items-center px-1">
                    <span className="text-[11px] lowercase tracking-wider text-on-secondary font-medium">
                      {t("pages.referral.purchases") || "purchases"}
                    </span>
                    <span className="text-[11px] text-accent font-medium">
                      {referrer.completed_orders || 0}/
                      {referrer.max_orders || 4}
                    </span>
                  </div>
                  {renderProgressBar(
                    referrer.completed_orders || 0,
                    referrer.max_orders || 4,
                  )}
                </div>
              </div>
            </div>
          </section>
        )}

        {/* ── Invited Friends List ── */}
        <section className="flex flex-col gap-3">
          <div className="flex items-center justify-between px-1">
            <div className="flex items-center gap-2">
              <h3 className="text-sm font-medium flex items-center">
                {t("pages.referral.totalInvited")} ({friends.length})
              </h3>
            </div>
            <div className="flex items-center">
              {friends.length > 0 && (
                <button
                  onClick={handleClaimAll}
                  type="button"
                  className="text-[12.5px] font-medium tracking-wider text-accent"
                >
                  {t("pages.referral.claimAll")}
                </button>
              )}
            </div>
          </div>

          {isReferralLoading ? (
            <div className="text-center py-10 text-on-secondary text-sm">
              {t("common.loading")}
            </div>
          ) : friends.length === 0 ? (
            <div className="flex flex-col items-center justify-center py-10 gap-3 text-center min-h-[45vh]">
              <div className="bg-secondary p-6 rounded-full">
                <Users className="w-12 h-12 text-on-secondary" />
              </div>
              <p className="text-on-primary font-medium">
                {t("pages.referral.noFriends")}
              </p>
            </div>
          ) : (
            <div className="flex flex-col gap-2">
              {friends.map((friend: FriendItem) => (
                <div
                  className="bg-secondary rounded-[16px] pt-3 pb-[13.25px] px-3.5 flex flex-col gap-3"
                  key={friend.id}
                >
                  <div className="flex items-center justify-between">
                    <div className="flex gap-2 flex-1 min-w-0 pr-4">
                      <div className="flex items-center gap-2">
                        {friend.username ? (
                          <a
                            href={`https://t.me/${friend.username.replace("@", "")}`}
                            target="_blank"
                            rel="noopener noreferrer"
                            className="font-medium text-[13px] text-accent truncate"
                          >
                            {friend.username.replace("@", "")}
                          </a>
                        ) : (
                          <span className="font-medium text-[13px] text-accent truncate">
                            {friend.first_name ||
                              friend.telegram_id ||
                              friend.id}
                          </span>
                        )}
                      </div>
                      {friend.claimable_stars > 0 && (
                        <>
                          <div className="flex items-center">
                            <span className="text-[13px] font-medium text-on-secondary">
                              •
                            </span>
                          </div>
                          <div className="flex items-center gap-1.5">
                            <span className="text-[13px] font-medium text-white">
                              {formatNumber(friend.claimable_stars)}
                            </span>
                            <StarIcon className="w-4.5 h-4.5" />
                          </div>
                        </>
                      )}
                    </div>

                    {/* Individual Claim Button */}
                    <div>
                      <button
                        onClick={() =>
                          handleClaimSingle(friend.id, friend.claimable_stars)
                        }
                        className={
                          "flex justify-center items-center shrink-0 px-4.5 py-2 rounded-full text-[11px] font-medium bg-accent text-black" +
                          (friend.claimable_stars > 0 ? "" : " invisible")
                        }
                      >
                        {t("pages.referral.claim")}
                      </button>
                    </div>
                  </div>
                  <div className="flex flex-col gap-1.5">
                    <div className="flex justify-between items-center px-1">
                      <span className="text-[11px] lowercase tracking-wider text-on-secondary font-medium">
                        {t("pages.referral.activenessLevel") || "Activeness"}
                      </span>
                      <span className="text-[11px] text-accent font-medium">
                        {friend.activeness_level}/3
                      </span>
                    </div>
                    {renderProgressBar(friend.activeness_level || 0, 3, true)}
                  </div>
                </div>
              ))}
            </div>
          )}
        </section>
      </main>
    </AppLayout>
  );
}
