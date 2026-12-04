import type { OnboardingFlowDef, OnboardingStepDef } from "@/lib/onboarding/types";
import { ONBOARDING_DEFAULT_FOCUS_SCALE } from "@/lib/onboarding/types";

const STEP = (
  id: string,
  target: string,
  titleKey: string,
  bodyKey: string,
  opts: Partial<Omit<OnboardingStepDef, "id" | "target" | "titleKey" | "bodyKey">> = {},
): OnboardingStepDef => ({
  id,
  target,
  titleKey,
  bodyKey,
  padding: 10,
  focusScale: ONBOARDING_DEFAULT_FOCUS_SCALE,
  placement: "auto",
  ...opts,
});

/** All steps keyed by id — global steps are reused across pages. */
export const ONBOARDING_STEPS: Record<string, OnboardingStepDef> = {
  "global.header.profile": STEP(
    "global.header.profile",
    '[data-onboard="header-profile"]',
    "onboardingHeaderProfileTitle",
    "onboardingHeaderProfileBody",
    { radius: 999, padding: 6, focusScale: 1.02 },
  ),
  "global.header.balance": STEP(
    "global.header.balance",
    '[data-onboard="header-balance"]',
    "onboardingHeaderBalanceTitle",
    "onboardingHeaderBalanceBody",
    { radius: 999, padding: 6, focusScale: 1.02 },
  ),
  "global.nav.bar": STEP(
    "global.nav.bar",
    '[data-onboard="nav-bar"]',
    "onboardingNavBarTitle",
    "onboardingNavBarBody",
    { radius: 999, padding: 6, placement: "top", focusScale: 1 },
  ),
  "global.catalog.tabs": STEP(
    "global.catalog.tabs",
    '[data-onboard="catalog-tabs"]',
    "onboardingCatalogTabsTitle",
    "onboardingCatalogTabsBody",
    { radius: 999, padding: 6, focusScale: 1 },
  ),
  "global.page.cta": STEP(
    "global.page.cta",
    '[data-onboard="page-cta"]',
    "onboardingPageCtaTitle",
    "onboardingPageCtaBody",
    { radius: 999, padding: 6, placement: "top", focusScale: 1 },
  ),
  "global.list.first": STEP(
    "global.list.first",
    '[data-onboard="list-first-item"]',
    "onboardingListFirstTitle",
    "onboardingListFirstBody",
    { radius: 14, padding: 8, optional: true },
  ),
  "gifts.card": STEP(
    "gifts.card",
    '[data-onboard="gifts-card"]',
    "onboardingGiftsCardTitle",
    "onboardingGiftsCardBody",
    { radius: 14, padding: 8, optional: true },
  ),
  "nfts.card": STEP(
    "nfts.card",
    '[data-onboard="nfts-card"]',
    "onboardingNftsCardTitle",
    "onboardingNftsCardBody",
    { radius: 14, padding: 8, optional: true },
  ),
  "inventory.card": STEP(
    "inventory.card",
    '[data-onboard="inventory-card"]',
    "onboardingInventoryCardTitle",
    "onboardingInventoryCardBody",
    { radius: 14, padding: 8, optional: true },
  ),
  "inventory.history.card": STEP(
    "inventory.history.card",
    '[data-onboard="inventory-history-card"]',
    "onboardingInventoryHistoryCardTitle",
    "onboardingInventoryHistoryCardBody",
    { radius: 14, padding: 8, optional: true },
  ),
  "orders.card": STEP(
    "orders.card",
    '[data-onboard="orders-card"]',
    "onboardingOrdersCardTitle",
    "onboardingOrdersCardBody",
    { radius: 14, padding: 8, optional: true },
  ),
  "tasks.card": STEP(
    "tasks.card",
    '[data-onboard="tasks-card"]',
    "onboardingTasksCardTitle",
    "onboardingTasksCardBody",
    { radius: 14, padding: 8, optional: true },
  ),
  "gift.detail.hero": STEP(
    "gift.detail.hero",
    '[data-onboard="gift-detail-hero"]',
    "onboardingGiftDetailHeroTitle",
    "onboardingGiftDetailHeroBody",
    { radius: 14, padding: 8, focusScale: 1 },
  ),
  "gift.detail.recipient": STEP(
    "gift.detail.recipient",
    '[data-onboard="gift-detail-recipient"]',
    "onboardingGiftDetailRecipientTitle",
    "onboardingGiftDetailRecipientBody",
    { radius: 14, padding: 8 },
  ),
  "nft.detail.hero": STEP(
    "nft.detail.hero",
    '[data-onboard="nft-detail-hero"]',
    "onboardingNftDetailHeroTitle",
    "onboardingNftDetailHeroBody",
    { radius: 14, padding: 8, focusScale: 1 },
  ),
  "nft.detail.recipient": STEP(
    "nft.detail.recipient",
    '[data-onboard="nft-detail-recipient"]',
    "onboardingNftDetailRecipientTitle",
    "onboardingNftDetailRecipientBody",
    { radius: 14, padding: 8, optional: true },
  ),
  "nft.detail.attributes": STEP(
    "nft.detail.attributes",
    '[data-onboard="nft-detail-attributes"]',
    "onboardingNftDetailAttributesTitle",
    "onboardingNftDetailAttributesBody",
    { radius: 14, padding: 8, optional: true },
  ),
  "inventory.detail.hero": STEP(
    "inventory.detail.hero",
    '[data-onboard="nft-detail-hero"]',
    "onboardingInventoryDetailHeroTitle",
    "onboardingInventoryDetailHeroBody",
    { radius: 14, padding: 8, focusScale: 1 },
  ),
  "inventory.detail.attributes": STEP(
    "inventory.detail.attributes",
    '[data-onboard="nft-detail-attributes"]',
    "onboardingInventoryDetailAttributesTitle",
    "onboardingInventoryDetailAttributesBody",
    { radius: 14, padding: 8, optional: true },
  ),
  "home.products": STEP(
    "home.products",
    '[data-onboard="home-products"]',
    "onboardingHomeProductsTitle",
    "onboardingHomeProductsBody",
    { radius: 20, padding: 8, focusScale: 1 },
  ),
  "home.referral": STEP(
    "home.referral",
    '[data-onboard="home-referral"]',
    "onboardingHomeReferralTitle",
    "onboardingHomeReferralBody",
    { radius: 14, padding: 8 },
  ),
  "stars.recipient": STEP(
    "stars.recipient",
    '[data-onboard="stars-recipient"]',
    "onboardingStarsRecipientTitle",
    "onboardingStarsRecipientBody",
    { radius: 14, padding: 8 },
  ),
  "stars.amount": STEP(
    "stars.amount",
    '[data-onboard="stars-amount"]',
    "onboardingStarsAmountTitle",
    "onboardingStarsAmountBody",
    { radius: 14, padding: 8 },
  ),
  "premium.recipient": STEP(
    "premium.recipient",
    '[data-onboard="premium-recipient"]',
    "onboardingPremiumRecipientTitle",
    "onboardingPremiumRecipientBody",
    { radius: 14, padding: 8 },
  ),
  "premium.plans": STEP(
    "premium.plans",
    '[data-onboard="premium-plans"]',
    "onboardingPremiumPlansTitle",
    "onboardingPremiumPlansBody",
    { radius: 14, padding: 8 },
  ),
  "nfts.toolbar": STEP(
    "nfts.toolbar",
    '[data-onboard="nfts-toolbar"]',
    "onboardingNftsToolbarTitle",
    "onboardingNftsToolbarBody",
    { radius: 14, padding: 8, focusScale: 1 },
  ),
  "inventory.tabs": STEP(
    "inventory.tabs",
    '[data-onboard="inventory-tabs"]',
    "onboardingInventoryTabsTitle",
    "onboardingInventoryTabsBody",
    { radius: 14, padding: 6, focusScale: 1 },
  ),
  "inventory.deposit": STEP(
    "inventory.deposit",
    '[data-onboard="page-cta"]',
    "onboardingInventoryDepositTitle",
    "onboardingInventoryDepositBody",
    { radius: 999, padding: 6, placement: "top", focusScale: 1 },
  ),
  "balance.total": STEP(
    "balance.total",
    '[data-onboard="balance-total"]',
    "onboardingBalanceTotalTitle",
    "onboardingBalanceTotalBody",
    { radius: 14, padding: 8 },
  ),
  "balance.actions": STEP(
    "balance.actions",
    '[data-onboard="balance-actions"]',
    "onboardingBalanceActionsTitle",
    "onboardingBalanceActionsBody",
    { radius: 14, padding: 8, focusScale: 1 },
  ),
  "balance.history": STEP(
    "balance.history",
    '[data-onboard="balance-history-tabs"]',
    "onboardingBalanceHistoryTitle",
    "onboardingBalanceHistoryBody",
    { radius: 14, padding: 6, focusScale: 1 },
  ),
  "balance.topup.amount": STEP(
    "balance.topup.amount",
    '[data-onboard="balance-topup-amount"]',
    "onboardingBalanceTopupAmountTitle",
    "onboardingBalanceTopupAmountBody",
    { radius: 14, padding: 10, focusScale: 1 },
  ),
  "balance.topup.numpad": STEP(
    "balance.topup.numpad",
    '[data-onboard="balance-topup-numpad"]',
    "onboardingBalanceTopupNumpadTitle",
    "onboardingBalanceTopupNumpadBody",
    { radius: 14, padding: 8, placement: "top", focusScale: 1 },
  ),
  "balance.topup.cta": STEP(
    "balance.topup.cta",
    '[data-onboard="balance-topup-cta"]',
    "onboardingBalanceTopupCtaTitle",
    "onboardingBalanceTopupCtaBody",
    { radius: 999, padding: 6, placement: "top", focusScale: 1 },
  ),
  "subscriptions.plans": STEP(
    "subscriptions.plans",
    '[data-onboard="subscriptions-plans"]',
    "onboardingSubscriptionsPlansTitle",
    "onboardingSubscriptionsPlansBody",
    { radius: 14, padding: 8, focusScale: 1, optional: true, waitTimeoutMs: 800 },
  ),
  "orders.tabs": STEP(
    "orders.tabs",
    '[data-onboard="orders-tabs"]',
    "onboardingOrdersTabsTitle",
    "onboardingOrdersTabsBody",
    { radius: 14, padding: 6, focusScale: 1 },
  ),
  "tasks.tabs": STEP(
    "tasks.tabs",
    '[data-onboard="tasks-tabs"]',
    "onboardingTasksTabsTitle",
    "onboardingTasksTabsBody",
    { radius: 14, padding: 6, focusScale: 1 },
  ),
  "profile.card": STEP(
    "profile.card",
    '[data-onboard="profile-card"]',
    "onboardingProfileCardTitle",
    "onboardingProfileCardBody",
    { radius: 14, padding: 8 },
  ),
  "profile.menu": STEP(
    "profile.menu",
    '[data-onboard="profile-menu"]',
    "onboardingProfileMenuTitle",
    "onboardingProfileMenuBody",
    { radius: 14, padding: 8 },
  ),
  "prompt.channel.body": STEP(
    "prompt.channel.body",
    '[data-onboard="channel-body"]',
    "onboardingChannelBodyTitle",
    "onboardingChannelBodyBody",
    { radius: 14, padding: 10, focusScale: 1, placement: "top" },
  ),
  "inventory.deposit.guide": STEP(
    "inventory.deposit.guide",
    '[data-onboard="inventory-deposit-guide"]',
    "onboardingInventoryDepositGuideTitle",
    "onboardingInventoryDepositGuideBody",
    { radius: 14, padding: 10, focusScale: 1, placement: "top", optional: true, waitTimeoutMs: 800 },
  ),
  "inventory.history.detail": STEP(
    "inventory.history.detail",
    '[data-onboard="inventory-history-detail"]',
    "onboardingInventoryHistoryDetailTitle",
    "onboardingInventoryHistoryDetailBody",
    { radius: 14, padding: 10, focusScale: 1, placement: "top", optional: true, waitTimeoutMs: 800 },
  ),
  "balance.ledger.detail": STEP(
    "balance.ledger.detail",
    '[data-onboard="balance-ledger-detail"]',
    "onboardingBalanceLedgerDetailTitle",
    "onboardingBalanceLedgerDetailBody",
    { radius: 14, padding: 10, focusScale: 1, placement: "top", optional: true, waitTimeoutMs: 800 },
  ),
  "nft.buy.confirm": STEP(
    "nft.buy.confirm",
    '[data-onboard="nft-buy-confirm"]',
    "onboardingNftBuyConfirmTitle",
    "onboardingNftBuyConfirmBody",
    { radius: 14, padding: 10, focusScale: 1, placement: "top", optional: true, waitTimeoutMs: 800 },
  ),
  "nft.sell.price": STEP(
    "nft.sell.price",
    '[data-onboard="nft-sell-price"]',
    "onboardingNftSellPriceTitle",
    "onboardingNftSellPriceBody",
    { radius: 14, padding: 10, focusScale: 1, placement: "top", optional: true, waitTimeoutMs: 800 },
  ),
  "nft.sell.confirm": STEP(
    "nft.sell.confirm",
    '[data-onboard="nft-sell-confirm"]',
    "onboardingNftSellConfirmTitle",
    "onboardingNftSellConfirmBody",
    { radius: 14, padding: 10, focusScale: 1, placement: "top", optional: true, waitTimeoutMs: 800 },
  ),
  "nft.withdraw.confirm": STEP(
    "nft.withdraw.confirm",
    '[data-onboard="nft-withdraw-confirm"]',
    "onboardingNftWithdrawConfirmTitle",
    "onboardingNftWithdrawConfirmBody",
    { radius: 14, padding: 10, focusScale: 1, placement: "top", optional: true, waitTimeoutMs: 800 },
  ),
  "nft.unlist.confirm": STEP(
    "nft.unlist.confirm",
    '[data-onboard="nft-unlist-confirm"]',
    "onboardingNftUnlistConfirmTitle",
    "onboardingNftUnlistConfirmBody",
    { radius: 14, padding: 10, focusScale: 1, placement: "top", optional: true, waitTimeoutMs: 800 },
  ),
  "profile.settings.language": STEP(
    "profile.settings.language",
    '[data-onboard="profile-settings-language"]',
    "onboardingProfileSettingsLanguageTitle",
    "onboardingProfileSettingsLanguageBody",
    { radius: 14, padding: 10, focusScale: 1, placement: "top", optional: true, waitTimeoutMs: 800 },
  ),
  "profile.settings.currency": STEP(
    "profile.settings.currency",
    '[data-onboard="profile-settings-currency"]',
    "onboardingProfileSettingsCurrencyTitle",
    "onboardingProfileSettingsCurrencyBody",
    { radius: 14, padding: 10, focusScale: 1, placement: "top", optional: true, waitTimeoutMs: 800 },
  ),
};

export const ONBOARDING_FLOWS: Record<string, OnboardingFlowDef> = {
  "/shop": {
    id: "/shop",
    pageMark: "/shop",
    stepIds: [
      "global.header.profile",
      "global.header.balance",
      "home.products",
      "home.referral",
      "global.nav.bar",
    ],
  },
  "/stars": {
    id: "/stars",
    pageMark: "/stars",
    stepIds: ["stars.recipient", "stars.amount", "global.page.cta"],
  },
  "/premium": {
    id: "/premium",
    pageMark: "/premium",
    stepIds: ["premium.recipient", "premium.plans", "global.page.cta"],
  },
  "/gifts": {
    id: "/gifts",
    pageMark: "/gifts",
    stepIds: ["global.catalog.tabs", "gifts.card"],
  },
  "/nfts": {
    id: "/nfts",
    pageMark: "/nfts",
    stepIds: ["global.catalog.tabs", "nfts.toolbar", "nfts.card"],
  },
  "/inventory/owned": {
    id: "/inventory/owned",
    pageMark: "/inventory/owned",
    stepIds: ["inventory.tabs", "inventory.deposit", "inventory.card"],
  },
  "/inventory/history": {
    id: "/inventory/history",
    pageMark: "/inventory/history",
    stepIds: ["inventory.tabs", "inventory.history.card"],
  },
  "/balance": {
    id: "/balance",
    pageMark: "/balance",
    stepIds: ["balance.total", "balance.actions", "balance.history"],
  },
  "/balance/topup": {
    id: "/balance/topup",
    pageMark: "/balance/topup",
    stepIds: ["balance.topup.amount", "balance.topup.numpad", "balance.topup.cta"],
  },
  "/orders/all": {
    id: "/orders/all",
    pageMark: "/orders/all",
    stepIds: ["orders.tabs", "orders.card"],
  },
  "/tasks/special": {
    id: "/tasks/special",
    pageMark: "/tasks/special",
    stepIds: ["tasks.tabs", "tasks.card"],
  },
  "/gifts/detail": {
    id: "/gifts/detail",
    pageMark: "/gifts/detail",
    stepIds: ["gift.detail.hero", "gift.detail.recipient", "global.page.cta"],
  },
  "/nfts/detail": {
    id: "/nfts/detail",
    pageMark: "/nfts/detail",
    stepIds: ["nft.detail.hero", "nft.detail.recipient", "nft.detail.attributes", "global.page.cta"],
  },
  "/inventory/detail": {
    id: "/inventory/detail",
    pageMark: "/inventory/detail",
    stepIds: ["inventory.detail.hero", "inventory.detail.attributes", "global.page.cta"],
  },
  "/profile": {
    id: "/profile",
    pageMark: "/profile",
    stepIds: ["profile.card", "profile.menu"],
  },
  "/subscriptions": {
    id: "/subscriptions",
    pageMark: "/subscriptions",
    stepIds: ["subscriptions.plans", "global.page.cta"],
  },
  "channel-subscribe": {
    id: "channel-subscribe",
    stepIds: ["prompt.channel.body"],
  },
  "inventory-deposit": {
    id: "inventory-deposit",
    stepIds: ["inventory.deposit.guide"],
  },
  "inventory-history-detail": {
    id: "inventory-history-detail",
    stepIds: ["inventory.history.detail"],
  },
  "balance-ledger-detail": {
    id: "balance-ledger-detail",
    stepIds: ["balance.ledger.detail"],
  },
  "nft-buy-confirm": {
    id: "nft-buy-confirm",
    stepIds: ["nft.buy.confirm"],
  },
  "nft-sell-price": {
    id: "nft-sell-price",
    stepIds: ["nft.sell.price"],
  },
  "nft-sell-confirm": {
    id: "nft-sell-confirm",
    stepIds: ["nft.sell.confirm"],
  },
  "nft-withdraw-confirm": {
    id: "nft-withdraw-confirm",
    stepIds: ["nft.withdraw.confirm"],
  },
  "nft-unlist-confirm": {
    id: "nft-unlist-confirm",
    stepIds: ["nft.unlist.confirm"],
  },
  "profile-settings-language": {
    id: "profile-settings-language",
    stepIds: ["profile.settings.language"],
  },
  "profile-settings-currency": {
    id: "profile-settings-currency",
    stepIds: ["profile.settings.currency"],
  },
};

export function resolveFlowSteps(
  flowId: string,
  seenElements: ReadonlySet<string>,
): OnboardingStepDef[] {
  const flow = ONBOARDING_FLOWS[flowId];
  if (!flow) return [];
  return flow.stepIds
    .map((id) => ONBOARDING_STEPS[id])
    .filter((step): step is OnboardingStepDef => Boolean(step) && !seenElements.has(step.id));
}

export function flowPlannedElementIds(flowId: string): string[] {
  return ONBOARDING_FLOWS[flowId]?.stepIds ?? [];
}

export function isPageOnboardingComplete(
  page: string,
  pagesVisited: ReadonlySet<string>,
): boolean {
  return pagesVisited.has(page);
}

/** Whether a page-marked flow is already stored as visited. */
export function isOnboardingFlowComplete(
  flowId: string,
  pagesVisited: ReadonlySet<string>,
): boolean {
  const flow = ONBOARDING_FLOWS[flowId];
  if (!flow?.pageMark) return false;
  return isPageOnboardingComplete(flow.pageMark, pagesVisited);
}
