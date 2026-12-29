import type { Asset, Order, OrderPayment, OrdersPage, Quote, StarsPackage } from "@/lib/orders";

class MockApiError extends Error {
  constructor(
    public code: string,
    public clientMessage: string,
    public status: number,
  ) {
    super(clientMessage);
  }
}

/** ~ UZS per star (design-mode only). */
const UZS_PER_STAR = 180;
/** Rough UZS for Premium months in design mode. */
const UZS_PER_PREMIUM_MONTH = 45_000;
const MOCK_RECIPIENT = "durov";
const MOCK_BASIC_PLAN = {
  code: "basic",
  title: "Basic",
  description: "5% off every purchase",
  discount_percent: "5",
  price_uzs: "20000",
  duration_days: 30,
};

const MOCK_VIEWER_TZ =
  (typeof Intl !== "undefined" && Intl.DateTimeFormat().resolvedOptions().timeZone) || "UTC";

const MOCK_ME = {
  id: 1,
  telegram_id: 100001,
  telegram_username: "starpay_user",
  telegram_first_name: "Star",
  telegram_last_name: "Pay",
  locale: "en",
  // Mini App / market dates follow the viewer's local TZ; only prize week is Tashkent.
  timezone: MOCK_VIEWER_TZ,
  preferred_currency: "USD",
  theme_mode: "system",
  privacy_transparent: true,
  privacy_show_channel: true,
  privacy_show_leaderboard: true,
  privacy_show_purchases_stars: true,
  privacy_show_purchases_premium: true,
  privacy_show_purchases_gifts: true,
  privacy_show_purchases_nft: true,
  referral_code: "STARDEMO",
  reward_stars: "125",
  inventory_premium_unlocked: true,
  avatar_url: "/api/users/1/avatar?v=demo",
  onboarding_pages_visited: [] as string[],
  onboarding_elements_seen: [] as string[],
};

type MockBalanceTopup = {
  id: string;
  number: number;
  op_type: "balance_topup";
  status: "pending" | "completed" | "cancelled";
  asset_symbol: "STARS";
  amount: string;
  quantity: number;
  fiat_currency: "UZS";
  amount_fiat: string;
  created_at: string;
  completed_at: string | null;
  can_pay: boolean;
  can_cancel: boolean;
  payment_expires_at: string | null;
  payment: {
    amount_to_pay: string;
    fiat_currency: "UZS";
    card: { number: string; holder_name: string; last4: string };
  } | null;
};

let MOCK_PENDING_TOPUP: MockBalanceTopup | null = null;
/** Spend-gift tiers claimed in this design-mode session. */
const MOCK_SPEND_GIFT_CLAIMED = new Set<string>();
let MOCK_SPEND_GIFT_LAST_CLAIM: Record<string, unknown> | null = null;

function mockTopupExpiresAt(): string {
  return new Date(Date.now() + 30 * 60_000).toISOString();
}

function refreshMockPendingTopup(): MockBalanceTopup | null {
  if (!MOCK_PENDING_TOPUP || MOCK_PENDING_TOPUP.status !== "pending") {
    return MOCK_PENDING_TOPUP;
  }
  const expiresMs = MOCK_PENDING_TOPUP.payment_expires_at
    ? new Date(MOCK_PENDING_TOPUP.payment_expires_at).getTime()
    : NaN;
  if (Number.isFinite(expiresMs) && expiresMs <= Date.now()) {
    MOCK_PENDING_TOPUP = {
      ...MOCK_PENDING_TOPUP,
      status: "cancelled",
      can_pay: false,
      can_cancel: false,
    };
  }
  return MOCK_PENDING_TOPUP;
}

const MOCK_CONFIG = {
  maintenance_mode: false,
  ready: true,
  config_version: 1,
  support_url: "https://t.me/starpay_support",
  community_url: "https://t.me/starpay_news",
  bot_username: "starpay_bot",
  referral_enabled: true,
  prize_leaderboard_enabled: true,
  referral_prize_leaderboard_enabled: true,
  spend_gifts_enabled: true,
  giveaway_tickets_enabled: true,
  giveaway_ticket_spend_uzs: "5000.00",
  reward_withdraw_enabled: true,
  nft_inventory_enabled: true,
  nft_list_min_stars: 1,
  nft_list_max_stars: 1_000_000,
  nft_withdraw_fee_stars: 25,
  nft_sale_fee_percent: "1",
  nft_sale_fee_min_stars: 1,
  usd_uzs_rate: "12500",
  usd_rub_rate: "90",
  stars_volume_discounts: [
    { min_qty: 1000, percent: "3" },
    { min_qty: 2500, percent: "5" },
    { min_qty: 5000, percent: "8" },
  ],
  premium_volume_discounts: [{ min_qty: 6, percent: "5" }],
  // Design/dev: show the payment-method sheet (Click + Payme available).
  // Production availability still comes from the real /config payload.
  payment_methods: [
    { id: "p2p_uz", available: true, fee_percent: "0" },
    { id: "click", available: true, fee_percent: "5" },
    { id: "payme", available: true, fee_percent: "5" },
  ],
};

const MOCK_ASSETS: Asset[] = [
  {
    symbol: "STARS",
    name: "Telegram Stars",
    decimals: 0,
    icon_url: "",
    min_buy_amount: "50",
    max_buy_amount: "3000",
    product_type: "stars",
  },
  {
    symbol: "PREMIUM",
    name: "Telegram Premium",
    decimals: 0,
    icon_url: "",
    min_buy_amount: "3",
    max_buy_amount: "12",
    product_type: "premium",
  },
];

const MOCK_PACKAGES: StarsPackage[] = [
  { quantity: 50, is_default: true, sort_order: 0 },
  { quantity: 100, is_default: false, sort_order: 1 },
  { quantity: 250, is_default: false, sort_order: 2 },
  { quantity: 500, is_default: false, sort_order: 3 },
  { quantity: 1000, is_default: false, sort_order: 4 },
  { quantity: 1500, is_default: false, sort_order: 5 },
  { quantity: 2000, is_default: false, sort_order: 6 },
  { quantity: 2500, is_default: false, sort_order: 7 },
  { quantity: 3000, is_default: false, sort_order: 8 },
];

const MOCK_NFT_COLLECTION = {
  address: "demo-collection",
  name: "Demo Gifts",
};

const MOCK_CATALOG_NFTS = [
  {
    slug: "demo-lunar-snake",
    address: "demo-lunar-snake",
    name: "Lunar Snake",
    title: "Lunar Snake",
    collection_address: MOCK_NFT_COLLECTION.address,
    collection_name: MOCK_NFT_COLLECTION.name,
    display_number: 42,
    stars_price: 250,
    amount_fiat: "45000",
    fiat_currency: "UZS",
    model: "Albino",
    backdrop: "Midnight",
    symbol: "Snake",
    purchase_available: true,
    verified: true,
    telegram_url: "https://t.me/nft/demo-lunar-snake",
  },
  {
    slug: "demo-jelly-bunny",
    address: "demo-jelly-bunny",
    name: "Jelly Bunny",
    title: "Jelly Bunny",
    collection_address: MOCK_NFT_COLLECTION.address,
    collection_name: MOCK_NFT_COLLECTION.name,
    display_number: 7,
    stars_price: 180,
    amount_fiat: "32400",
    fiat_currency: "UZS",
    model: "Grape",
    backdrop: "Sky",
    symbol: "Bunny",
    purchase_available: true,
    verified: true,
    telegram_url: "https://t.me/nft/demo-jelly-bunny",
  },
  {
    slug: "demo-crystal-ball",
    address: "demo-crystal-ball",
    name: "Crystal Ball",
    title: "Crystal Ball",
    collection_address: MOCK_NFT_COLLECTION.address,
    collection_name: MOCK_NFT_COLLECTION.name,
    display_number: 101,
    stars_price: 320,
    amount_fiat: "57600",
    fiat_currency: "UZS",
    model: "Aurora",
    backdrop: "Violet",
    symbol: "Orb",
    purchase_available: true,
    verified: true,
    telegram_url: "https://t.me/nft/demo-crystal-ball",
  },
];

const MOCK_OWNED_NFTS = [
  {
    slug: "demo-owned-star",
    address: "demo-owned-star",
    name: "Owned Star",
    title: "Owned Star",
    collection_address: MOCK_NFT_COLLECTION.address,
    collection_name: MOCK_NFT_COLLECTION.name,
    display_number: 3,
    stars_price: 0,
    list_price_stars: 0,
    status: "in_inventory",
    is_owner: true,
    purchase_available: false,
    verified: true,
    model: "Gold",
    backdrop: "Black",
    symbol: "Star",
    telegram_url: "https://t.me/nft/demo-owned-star",
  },
];

function findOwnedNft(slug: string) {
  return MOCK_OWNED_NFTS.find((row) => row.slug === slug);
}

function updateOwnedNftListing(
  slug: string,
  patch: Partial<(typeof MOCK_OWNED_NFTS)[number]>,
) {
  const item = findOwnedNft(slug);
  if (!item) throw new MockApiError("NOT_FOUND", "NFT not found", 404);
  Object.assign(item, patch);
  return { ...item };
}

function mockNftFacets() {
  const models = [...new Set([...MOCK_CATALOG_NFTS, ...MOCK_OWNED_NFTS].map((n) => n.model).filter(Boolean))] as string[];
  const backdrops = [...new Set([...MOCK_CATALOG_NFTS, ...MOCK_OWNED_NFTS].map((n) => n.backdrop).filter(Boolean))] as string[];
  const symbols = [...new Set([...MOCK_CATALOG_NFTS, ...MOCK_OWNED_NFTS].map((n) => n.symbol).filter(Boolean))] as string[];
  return {
    collections: [MOCK_NFT_COLLECTION],
    models,
    backdrops,
    symbols,
  };
}

function paginate<T>(items: T[], page: number, pageSize: number) {
  const start = (page - 1) * pageSize;
  return {
    page,
    page_size: pageSize,
    total: items.length,
    items: items.slice(start, start + pageSize),
  };
}

function iso(offsetMs = 0): string {
  return new Date(Date.now() + offsetMs).toISOString();
}

let nextMockNumber = 391;
const orders = new Map<string, Order>();

function nextUniqueAmountToPay(base: number): string {
  const used = new Set<number>();
  for (const order of orders.values()) {
    if (order.status === "pending_payment" && order.payment) {
      used.add(Math.round(Number(order.payment.amount_to_pay)));
    }
  }
  for (let suffix = 0; suffix <= 99; suffix += 1) {
    const candidate = base + suffix;
    if (!used.has(candidate)) {
      return String(candidate);
    }
  }
  return String(base);
}

function makePayment(amountFiat: string, overrides: Partial<OrderPayment> = {}): OrderPayment {
  const base = Math.ceil(Number(amountFiat));
  return {
    amount_to_pay: overrides.amount_to_pay ?? nextUniqueAmountToPay(base),
    fiat_currency: "UZS",
    card: {
      number: "8600123456789012",
      holder_name: "STARPAY DESIGN",
      last4: "9012",
    },
    ...overrides,
  };
}

function makeOrder(partial: Partial<Order> & Pick<Order, "id" | "status">): Order {
  const quantity = Number(partial.quantity ?? partial.amount_crypto ?? 50);
  const asset = (partial.asset || "STARS").toUpperCase();
  const amountFiat =
    partial.amount_fiat ??
    String(
      Math.round(
        asset === "PREMIUM" ? quantity * UZS_PER_PREMIUM_MONTH : quantity * UZS_PER_STAR,
      ),
    );
  const canPay = partial.status === "pending_payment";
  const number = partial.number ?? nextMockNumber++;
  const recipient = partial.recipient || partial.destination_address || MOCK_RECIPIENT;
  return {
    id: partial.id,
    number,
    status: partial.status,
    asset,
    quantity,
    amount_crypto: String(quantity),
    recipient,
    destination_address: recipient,
    fiat_currency: "UZS",
    amount_fiat: amountFiat,
    failure_reason: partial.failure_reason ?? "",
    failure_code: partial.failure_code ?? "",
    created_at: partial.created_at ?? iso(-3_600_000),
    can_pay: partial.can_pay ?? canPay,
    can_cancel: partial.can_cancel ?? canPay,
    payment:
      partial.payment === undefined
        ? canPay
          ? makePayment(amountFiat)
          : null
        : partial.payment,
  };
}

function seedOrder(id: string, partial: Partial<Order> & Pick<Order, "status">) {
  const order = makeOrder({ id, ...partial });
  orders.set(id, order);
}

seedOrder("design-pending", {
  number: 391,
  status: "pending_payment",
  quantity: 100,
  amount_crypto: "100",
  recipient: "starpay_user",
  created_at: iso(-15 * 60_000),
});
seedOrder("design-paid", {
  number: 390,
  status: "paid",
  quantity: 50,
  amount_crypto: "50",
  can_pay: false,
  payment: makePayment("9000"),
  created_at: iso(-2 * 3_600_000),
});
seedOrder("design-completed", {
  number: 389,
  status: "completed",
  quantity: 500,
  amount_crypto: "500",
  can_pay: false,
  payment: makePayment("90000"),
  created_at: iso(-90_000_000),
});
seedOrder("design-cancelled", {
  number: 388,
  status: "cancelled",
  quantity: 50,
  amount_crypto: "50",
  can_pay: false,
  payment: null,
  created_at: iso(-172_800_000),
});

nextMockNumber = 392;

function parseBody(init?: RequestInit): Record<string, unknown> {
  if (!init?.body || typeof init.body !== "string") return {};
  try {
    return JSON.parse(init.body) as Record<string, unknown>;
  } catch {
    return {};
  }
}

function pathOnly(path: string): string {
  return path.split("?")[0] || path;
}

function queryOf(path: string): URLSearchParams {
  const q = path.includes("?") ? path.slice(path.indexOf("?") + 1) : "";
  return new URLSearchParams(q);
}

function buildQuote(body: Record<string, unknown>): Quote {
  const asset = String(body.asset || "STARS").toUpperCase();
  const qty = Number(body.quantity ?? body.amount_crypto ?? 0);
  if (asset === "PREMIUM") {
    if (![3, 6, 12].includes(qty)) {
      throw new MockApiError("AMOUNT_OUT_OF_RANGE", "", 400);
    }
  } else if (!Number.isFinite(qty) || qty < 50 || qty > 3000) {
    throw new MockApiError("AMOUNT_OUT_OF_RANGE", "", 400);
  }
  const unit = asset === "PREMIUM" ? UZS_PER_PREMIUM_MONTH : UZS_PER_STAR;
  const before = Math.round(qty * unit);
  const discountPct = Number(MOCK_BASIC_PLAN.discount_percent);
  const amountFiat = Math.round((before * (100 - discountPct)) / 100);
  return {
    quantity: qty,
    amount_crypto: String(qty),
    fiat_currency: "UZS",
    amount_fiat: String(amountFiat),
    amount_fiat_before_discount: String(before),
    subscription_discount_percent: MOCK_BASIC_PLAN.discount_percent,
    subscription_plan_code: MOCK_BASIC_PLAN.code,
    expires_at: iso(60_000),
  };
}

function listOrders(statusCsv: string, page: number, pageSize: number): OrdersPage {
  const statuses = statusCsv
    .split(",")
    .map((s) => s.trim())
    .filter(Boolean);
  let items = Array.from(orders.values()).sort(
    (a, b) => new Date(b.created_at).getTime() - new Date(a.created_at).getTime(),
  );
  if (statuses.length) {
    items = items.filter((o) => statuses.includes(String(o.status)));
  }
  const total = items.length;
  const start = (page - 1) * pageSize;
  return {
    page,
    page_size: pageSize,
    total,
    items: items.slice(start, start + pageSize),
  };
}

function mockStarsVolumePct(qty: number): number {
  const tiers = MOCK_CONFIG.stars_volume_discounts;
  let best = 0;
  for (const tier of tiers) {
    if (qty >= tier.min_qty) {
      const pct = Number(tier.percent);
      if (Number.isFinite(pct) && pct > best) best = pct;
    }
  }
  return best;
}

function mockLandingStarsRow(quantity: number) {
  const retail = UZS_PER_STAR * quantity;
  const pct = mockStarsVolumePct(quantity);
  const sale = Math.round(retail * (1 - pct / 100));
  return {
    quantity,
    amount_fiat: String(sale),
    amount_fiat_before_discount: String(retail),
    ...(pct > 0 ? { volume_discount_percent: String(pct) } : {}),
  };
}

/** User inventory → Gifts tab (design / dev mock). */
const MOCK_INVENTORY_GIFTS = [
  {
    id: "inv-gift-1",
    gift_id: "DeliciousCake-12345",
    title: "Delicious Cake",
    star_count: 50,
    source: "giveaway",
    status: "in_inventory",
    is_animated: true,
    thumb_url: "/api/gifts/5170233102089322756/thumb",
    preview_url: "/api/nfts/demo-jelly-bunny/preview-image",
    created_at: iso(-2_592_000_000),
  },
  {
    id: "inv-gift-2",
    gift_id: "GreenStar-12345",
    title: "Green Star",
    star_count: 100,
    source: "spend_gift",
    status: "in_inventory",
    is_animated: false,
    thumb_url: "/api/gifts/5170233102089322756/thumb",
    preview_url: "/api/nfts/demo-owned-star/preview-image",
    created_at: iso(-1_728_000_000),
  },
  {
    id: "inv-gift-3",
    gift_id: "BlueBerry-12345",
    title: "Blueberry",
    star_count: 150,
    source: "giveaway",
    status: "in_inventory",
    is_animated: true,
    thumb_url: "/api/nfts/demo-crystal-ball/preview-image",
    preview_url: "/api/nfts/demo-crystal-ball/preview-image",
    created_at: iso(-864_000_000),
  },
  {
    id: "inv-gift-4",
    gift_id: "Rocket-12345",
    title: "Rocket",
    star_count: 200,
    source: "admin",
    status: "in_inventory",
    is_animated: true,
    thumb_url: "/api/nfts/demo-jelly-bunny/preview-image",
    preview_url: "/api/nfts/demo-jelly-bunny/preview-image",
    created_at: iso(-432_000_000),
  },
  {
    id: "inv-gift-5",
    gift_id: "LunarSnake-mock",
    title: "Lunar Snake",
    star_count: 80,
    source: "giveaway",
    status: "in_inventory",
    is_animated: false,
    preview_url: "/api/nfts/demo-owned-star/preview-image",
    created_at: iso(-172_800_000),
  },
  {
    id: "inv-gift-6",
    gift_id: "PoolFloat-mock",
    title: "Pool Float",
    star_count: 120,
    source: "purchase",
    status: "in_inventory",
    is_animated: false,
    preview_url: "/api/nfts/demo-crystal-ball/preview-image",
    created_at: iso(-86_400_000),
  },
] as const;

function mockInventoryGiftsPage(page: number, pageSize: number) {
  const total = MOCK_INVENTORY_GIFTS.length;
  const start = Math.max(0, (page - 1) * pageSize);
  const items = MOCK_INVENTORY_GIFTS.slice(start, start + pageSize);
  return {
    page,
    page_size: pageSize,
    total,
    items: [...items],
    has_more: start + items.length < total,
  };
}

function findMockInventoryGift(id: string) {
  return MOCK_INVENTORY_GIFTS.find((row) => row.id === id) ?? null;
}

let mockInventoryExtraHistorySeq = 10_500;
/** Premium / other events appended at runtime (design redeem flow). */
const MOCK_INVENTORY_EXTRA_HISTORY: Array<Record<string, unknown>> = [];

/** User inventory → Premium tab (design / dev mock). */
const MOCK_INVENTORY_PREMIUM = [
  {
    id: "inv-prem-1",
    premium_months: 12,
    source: "prize",
    status: "in_inventory",
    metadata: { board: "weekly", rank: 1 },
    created_at: iso(-2_592_000_000),
    updated_at: iso(-2_592_000_000),
  },
  {
    id: "inv-prem-2",
    premium_months: 6,
    source: "prize",
    status: "in_inventory",
    metadata: { board: "referral", rank: 3 },
    created_at: iso(-1_728_000_000),
    updated_at: iso(-1_728_000_000),
  },
  {
    id: "inv-prem-3",
    premium_months: 3,
    source: "admin",
    status: "in_inventory",
    metadata: { note: "Support compensation" },
    created_at: iso(-864_000_000),
    updated_at: iso(-864_000_000),
  },
  {
    id: "inv-prem-4",
    premium_months: 12,
    source: "prize",
    status: "redeeming",
    metadata: {},
    created_at: iso(-432_000_000),
    updated_at: iso(-3_600_000),
  },
  {
    id: "inv-prem-5",
    premium_months: 6,
    source: "admin",
    status: "in_inventory",
    metadata: {},
    created_at: iso(-172_800_000),
    updated_at: iso(-172_800_000),
  },
  {
    id: "inv-prem-6",
    premium_months: 3,
    source: "prize",
    status: "in_inventory",
    metadata: { board: "weekly", rank: 10 },
    created_at: iso(-86_400_000),
    updated_at: iso(-86_400_000),
  },
] as const;

const MOCK_INVENTORY_PREMIUM_LIST = MOCK_INVENTORY_PREMIUM.filter(
  (row) => row.status === "in_inventory",
);

function mockInventoryPremiumPage(page: number, pageSize: number) {
  const total = MOCK_INVENTORY_PREMIUM_LIST.length;
  const start = Math.max(0, (page - 1) * pageSize);
  const items = MOCK_INVENTORY_PREMIUM_LIST.slice(start, start + pageSize);
  return {
    page,
    page_size: pageSize,
    total,
    items: [...items],
    has_more: start + items.length < total,
    unlocked: MOCK_ME.inventory_premium_unlocked,
  };
}

const MOCK_LANDING_GIFTS = [
  {
    id: "mock-gift-1",
    gift_id: "DeliciousCake-12345",
    star_count: 50,
    is_animated: true,
    title: "Delicious Cake",
    title_en: "Delicious Cake",
    title_ru: "Вкусный торт",
    amount_fiat: "89000",
    fiat_currency: "UZS",
  },
  {
    id: "mock-gift-2",
    gift_id: "GreenStar-12345",
    star_count: 100,
    is_animated: false,
    title: "Green Star",
    title_en: "Green Star",
    title_ru: "Зелёная звезда",
    amount_fiat: "165000",
    fiat_currency: "UZS",
  },
  {
    id: "mock-gift-3",
    gift_id: "BlueBerry-12345",
    star_count: 150,
    is_animated: true,
    title: "Blueberry",
    title_en: "Blueberry",
    title_ru: "Черника",
    amount_fiat: "249000",
    fiat_currency: "UZS",
  },
  {
    id: "mock-gift-4",
    gift_id: "Rocket-12345",
    star_count: 200,
    is_animated: true,
    title: "Rocket",
    title_en: "Rocket",
    title_ru: "Ракета",
    amount_fiat: "320000",
    fiat_currency: "UZS",
  },
];

/**
 * Client-side mock API for `NEXT_PUBLIC_DESIGN_MODE=1`.
 * Returns `undefined` when the path is unknown (caller should fail).
 */
export async function designMockFetch<T>(path: string, init: RequestInit = {}): Promise<T> {
  const g = globalThis as typeof globalThis & { __starpayMockSeen?: Set<string> };
  if (!g.__starpayMockSeen) g.__starpayMockSeen = new Set();
  const method = (init.method || "GET").toUpperCase();
  const seenKey = `${method}:${path.split("?")[0]}`;
  if (!g.__starpayMockSeen.has(seenKey)) {
    g.__starpayMockSeen.add(seenKey);
    await new Promise((r) => setTimeout(r, 120));
  }

  const pathname = pathOnly(path);
  const query = queryOf(path);
  const body = parseBody(init);

  if (pathname === "/public/config" && method === "GET") {
    return MOCK_CONFIG as T;
  }
  if (pathname === "/public/shop-announcements" && method === "GET") {
    const cryptoBanner = "/images/shop/announcement.jpg";
    return {
      items: [
        {
          id: "design-crypto-1",
          href: "https://t.me/bitz_exchange_bot",
          href_type: "external",
          image_url: cryptoBanner,
          image_light_url: cryptoBanner,
          image_dark_url: cryptoBanner,
        },
        {
          id: "design-crypto-2",
          href: "https://t.me/bitz_exchange_bot",
          href_type: "external",
          image_url: cryptoBanner,
          image_light_url: cryptoBanner,
          image_dark_url: cryptoBanner,
        },
      ],
    } as T;
  }
  if (pathname === "/public/stars-pricing" && method === "GET") {
    const quantities = [500, 1000, 2500, 5000];
    return {
      items: quantities.map((q) => mockLandingStarsRow(q)),
      volume_discounts: MOCK_CONFIG.stars_volume_discounts,
      uzs_per_star: String(UZS_PER_STAR),
      min_quantity: 50,
      max_quantity: 3000,
    } as T;
  }
  if (pathname === "/public/stars-quote" && method === "GET") {
    const qty = Math.max(1, Math.floor(Number(query.get("quantity")) || 1000));
    return {
      ...mockLandingStarsRow(qty),
      volume_discounts: MOCK_CONFIG.stars_volume_discounts,
    } as T;
  }
  if (pathname === "/public/premium-pricing" && method === "GET") {
    const months = [3, 6, 12];
    return {
      items: months.map((m) => ({
        quantity: m,
        amount_fiat: String(UZS_PER_PREMIUM_MONTH * m),
        amount_fiat_before_discount: String(UZS_PER_PREMIUM_MONTH * m),
      })),
      volume_discounts: MOCK_CONFIG.premium_volume_discounts,
    } as T;
  }
  if (pathname === "/public/gifts-pricing" && method === "GET") {
    return { items: MOCK_LANDING_GIFTS } as T;
  }
  if (pathname === "/me" && method === "GET") {
    return MOCK_ME as T;
  }
  if (pathname === "/me/prize-week-win" && method === "GET") {
    return { pending: false } as T;
  }
  if (pathname === "/me/prize-week-win/ack" && method === "POST") {
    return { ok: true } as T;
  }
  if (pathname === "/me" && method === "PATCH") {
    if (typeof body.preferred_currency === "string") {
      MOCK_ME.preferred_currency = body.preferred_currency;
    }
    if (typeof body.locale === "string") {
      MOCK_ME.locale = body.locale;
    }
    if (typeof body.theme_mode === "string") {
      MOCK_ME.theme_mode = body.theme_mode;
    }
    if (typeof body.privacy_transparent === "boolean") {
      MOCK_ME.privacy_transparent = body.privacy_transparent;
    }
    if (typeof body.privacy_show_channel === "boolean") {
      MOCK_ME.privacy_show_channel = body.privacy_show_channel;
    }
    for (const field of [
      "privacy_show_leaderboard",
      "privacy_show_purchases_stars",
      "privacy_show_purchases_premium",
      "privacy_show_purchases_gifts",
      "privacy_show_purchases_nft",
    ] as const) {
      if (typeof body[field] === "boolean") {
        MOCK_ME[field] = body[field];
      }
    }
    return MOCK_ME as T;
  }
  if (pathname === "/me/onboarding" && method === "PATCH") {
    const pages = Array.isArray(body.pages) ? body.pages.map(String) : [];
    const elements = Array.isArray(body.elements) ? body.elements.map(String) : [];
    for (const p of pages) {
      if (p && !MOCK_ME.onboarding_pages_visited.includes(p)) {
        MOCK_ME.onboarding_pages_visited.push(p);
      }
    }
    for (const e of elements) {
      if (e && !MOCK_ME.onboarding_elements_seen.includes(e)) {
        MOCK_ME.onboarding_elements_seen.push(e);
      }
    }
    return {
      pages: MOCK_ME.onboarding_pages_visited,
      elements: MOCK_ME.onboarding_elements_seen,
    } as T;
  }
  if (pathname.match(/^\/orders\/[^/]+\/checkout$/) && method === "POST") {
    const methodId = String(body.method || "");
    if (methodId === "p2p_uz") {
      return { pay_url: "", mode: "p2p", payment_id: "mock-p2p" } as T;
    }
    if (methodId === "click" || methodId === "payme") {
      return {
        pay_url: `https://example.com/mock-${methodId}`,
        mode: "redirect",
        payment_id: `mock-${methodId}`,
      } as T;
    }
    throw new MockApiError("PAYMENT_UNAVAILABLE", "External payments unavailable in design mode", 400);
  }
  if (pathname.match(/^\/subscriptions\/orders\/[^/]+\/checkout$/) && method === "POST") {
    const methodId = String(body.method || "");
    if (methodId === "p2p_uz") {
      return { pay_url: "", mode: "p2p", payment_id: "mock-p2p" } as T;
    }
    if (methodId === "click" || methodId === "payme") {
      return {
        pay_url: `https://example.com/mock-${methodId}`,
        mode: "redirect",
        payment_id: `mock-${methodId}`,
      } as T;
    }
    throw new MockApiError("PAYMENT_UNAVAILABLE", "External payments unavailable in design mode", 400);
  }
  if (pathname.match(/^\/balance\/topup\/[^/]+\/checkout$/) && method === "POST") {
    const methodId = String(body.method || "");
    if (methodId === "p2p_uz") {
      return { pay_url: "", mode: "p2p", payment_id: "mock-p2p" } as T;
    }
    if (methodId === "click" || methodId === "payme") {
      return {
        pay_url: `https://example.com/mock-${methodId}`,
        mode: "redirect",
        payment_id: `mock-${methodId}`,
      } as T;
    }
    throw new MockApiError("PAYMENT_UNAVAILABLE", "External payments unavailable in design mode", 400);
  }
  if (pathname === "/auth/telegram" && method === "POST") {
    return { user: MOCK_ME } as T;
  }
  if ((pathname === "/auth/refresh" || pathname === "/auth/logout") && method === "POST") {
    return undefined as T;
  }
  if (pathname === "/assets" && method === "GET") {
    return { items: MOCK_ASSETS } as T;
  }
  if (pathname === "/packages" && method === "GET") {
    return { items: MOCK_PACKAGES } as T;
  }
  if (pathname === "/recipients/validate" && method === "POST") {
    const username = String(body.username || "").replace(/^@/, "").trim();
    if (username.length < 5) throw new MockApiError("INVALID_RECIPIENT", "", 400);
    return { ok: true, username, name: "Pavel Durov", photo_url: null } as T;
  }
  if (pathname === "/recipients/warm-gift" && method === "POST") {
    return { ok: true } as T;
  }
  if (pathname === "/me/profile-photo-flush" && method === "POST") {
    return { ok: true, scheduled: false } as T;
  }
  if (pathname === "/orders/quote" && method === "POST") {
    return buildQuote(body) as T;
  }
  if (pathname === "/orders" && method === "POST") {
    const quote = buildQuote(body);
    for (const [oid, existing] of orders) {
      if (existing.status === "pending_payment") {
        orders.set(
          oid,
          makeOrder({
            ...existing,
            status: "cancelled",
            can_pay: false,
            can_cancel: false,
            payment: null,
          }),
        );
      }
    }
    const id =
      typeof crypto !== "undefined" && crypto.randomUUID
        ? crypto.randomUUID()
        : `design-${Date.now()}`;
    const recipient = String(body.recipient || MOCK_RECIPIENT).replace(/^@/, "");
    const order = makeOrder({
      id,
      status: "pending_payment",
      asset: String(body.asset || "STARS").toUpperCase(),
      quantity: quote.quantity,
      amount_crypto: quote.amount_crypto,
      amount_fiat: quote.amount_fiat,
      recipient,
      destination_address: recipient,
      created_at: iso(),
    });
    orders.set(id, order);
    return order as T;
  }
  if (
    (pathname === "/leaderboards" || pathname === "/leaderboards/referrals") &&
    method === "GET"
  ) {
    const referralBoard = pathname === "/leaderboards/referrals";
    const mockBuyerNames = [
      "Star Pay",
      "Alice Johnson",
      "Bob Smith",
      "Carol Nguyen",
      "Dave Lee",
      "Elena Petrova",
      "Farid Karimov",
      "Gina Park",
      "Hassan Ali",
      "Inna Volkova",
      "Jasur Rakhimov",
      "Kate Brown",
      "Leo Martins",
      "Maya Chen",
      "Nigora Saidova",
      "Omar Hassan",
      "Paula Reed",
      "Qobil Tursunov",
      "Rita Gomez",
      "Sam Wilson",
      "Tina Ortega",
      "Ulugbek Yusupov",
      "Vera Sokolova",
      "Wade Cole",
      "Xena Wright",
      "Yuri Ivanov",
      "Zara Ahmed",
      "Alex Kim",
      "Bella Cruz",
      "Chris Ng",
    ];
    const mockReferrerNames = [
      "Referral Hero",
      "Invite King",
      "Share Master",
      "Network Pro",
      "Friends Hub",
      "Link Builder",
      "Community Star",
      "Partner One",
      "Grow Team",
      "Ambassador",
      "Connector",
      "Spread Star",
      "Circle Lead",
      "Boost Agent",
      "Channel Fan",
      "Crew Captain",
      "Squad Lead",
      "Team Driver",
      "Viral Ace",
      "Word Mouth",
      "Trust Guide",
      "Buddy Boss",
      "Pal Partner",
      "Crew Star",
      "Invite Wave",
      "Share Wave",
      "Ref Champion",
      "Link Star",
      "Net Builder",
      "Club Host",
    ];
    const mockNames = referralBoard ? mockReferrerNames : mockBuyerNames;
    const meName = `${MOCK_ME.telegram_first_name} ${MOCK_ME.telegram_last_name}`.trim();
    const board = (base: number, withPrizes = false) => {
      const step = Math.max(1_500, Math.floor(base / 40));
      const mockUserId = (i: number) => {
        if (i === 3) return MOCK_ME.id;
        if (i < 3) return i + 2;
        return i + 2;
      };
      const displayName = (i: number, fallback: string) => (i === 3 ? meName : fallback);
      const prizeLabels = referralBoard
        ? (["+200", "2m", "5%", "+100"] as const)
        : (["+500", "3m", "+1", "+1"] as const);
      const prizeKinds = referralBoard
        ? (["stars", "premium", "stars", "stars"] as const)
        : (["stars", "premium", "stars", "stars"] as const);
      const prizeImages = referralBoard
        ? [null, null, null, null]
        : [null, null, "/api/gifts/5170233102089322756/thumb", null];
      return mockNames.map((name, i) => {
        const points = Math.max(1, Math.floor((base - i * step) / 10_000));
        return {
        user_id: mockUserId(i),
        name: displayName(i, name),
        total_spent: referralBoard ? String(points) : (base - i * step).toFixed(2),
        ...(referralBoard ? { points } : {}),
        photo_url:
          mockUserId(i) === MOCK_ME.id
            ? "/api/users/1/avatar?v=demo"
            : (null as string | null),
        prize_label: withPrizes ? (prizeLabels[i] ?? null) : null,
        prize_kind: withPrizes ? (prizeKinds[i] ?? null) : null,
        prize_image_url: withPrizes ? (prizeImages[i] ?? null) : null,
      };
      });
    };
    const serverNow = iso(0);
    const withCycle = (startsDelta: number, endsDelta: number, timezone: string) => ({
      starts_at: iso(startsDelta),
      ends_at: iso(endsDelta),
      timezone,
      remaining_ms: Math.max(0, endsDelta),
    });
    const periods = {
      daily: withCycle(-12 * 3_600_000, 12 * 3_600_000, MOCK_VIEWER_TZ),
      weekly: withCycle(-3 * 86_400_000, 4 * 86_400_000, MOCK_VIEWER_TZ),
      monthly: withCycle(-10 * 86_400_000, 20 * 86_400_000, MOCK_VIEWER_TZ),
    };
    const prizeOn = process.env.NEXT_PUBLIC_DESIGN_LEADERBOARD_PRIZE !== "0";
    const spendBase = referralBoard ? 210_000 : 640_000;
    const prizeEntries = board(spendBase, true);
    return {
      mode: prizeOn ? "prize" : "periodic",
      server_now: serverNow,
      daily: board(referralBoard ? 48_000 : 125_000),
      weekly: board(referralBoard ? 132_000 : 410_000),
      monthly: board(referralBoard ? 280_000 : 920_000),
      periods,
      prize: prizeOn
        ? {
            ...withCycle(-5 * 86_400_000, 12 * 3_600_000, "Asia/Tashkent"),
            week_key: referralBoard ? "2026-W10-ref" : "2026-W10",
            entries: prizeEntries,
          }
        : null,
    } as T;
  }
  if (pathname === "/orders" && method === "GET") {
    const page = Number(query.get("page") || 1);
    const pageSize = Number(query.get("page_size") || 20);
    return listOrders(query.get("status") || "", page, pageSize) as T;
  }
  if (method === "GET") {
    const detail = pathname.match(/^\/orders\/([^/]+)$/);
    if (detail) {
      const order = orders.get(detail[1]);
      if (!order) throw new MockApiError("ORDER_NOT_FOUND", "", 404);
      return order as T;
    }
  }
  if (pathname.match(/^\/orders\/[^/]+\/pay\/mock$/) && method === "POST") {
    const id = pathname.split("/")[2];
    const order = orders.get(id);
    if (!order) throw new MockApiError("ORDER_NOT_FOUND", "", 404);
    const next = makeOrder({
      ...order,
      status: "paid",
      can_pay: false,
      can_cancel: false,
      payment: order.payment ?? makePayment(order.amount_fiat),
    });
    orders.set(id, next);
    return next as T;
  }
  if (pathname.match(/^\/orders\/[^/]+\/cancel$/) && method === "POST") {
    const id = pathname.split("/")[2];
    const order = orders.get(id);
    if (!order) throw new MockApiError("ORDER_NOT_FOUND", "", 404);
    if (order.status !== "pending_payment") {
      throw new MockApiError("ORDER_NOT_CANCELLABLE", "", 400);
    }
    const next = makeOrder({
      ...order,
      status: "cancelled",
      can_pay: false,
      can_cancel: false,
      payment: null,
    });
    orders.set(id, next);
    return next as T;
  }

  if (pathname === "/me/channel-subscription" && method === "GET") {
    return {
      subscribed: false,
      checkable: true,
      channel_url: MOCK_CONFIG.community_url,
      channel_title: "StarPay News",
      channel_photo_url: "",
    } as T;
  }

  if (pathname === "/promo-codes/redeem" && method === "POST") {
    const credited = "50";
    const next = String(Number(MOCK_ME.reward_stars) + Number(credited));
    MOCK_ME.reward_stars = next;
    return {
      outcome: "credited",
      stars_credited: credited,
      reward_stars_available: next,
    } as T;
  }

  if (pathname === "/referral" && method === "GET") {
    return {
      code: "STARDEMO",
      deep_link: `https://t.me/${MOCK_CONFIG.bot_username}?start=STARDEMO`,
      referral_enabled: true,
      referrer_percent: "5",
      invitee_count: 2,
      lifetime_referrer_earned_stars: "45",
      reward_stars_available: MOCK_ME.reward_stars,
      invitee_bonus: {
        is_invitee: true,
        stages_total: 3,
        stages_completed: 1,
        percents: ["1", "2", "3"],
        earned_stars: "5",
      },
    } as T;
  }

  if (pathname === "/referral/invitees" && method === "GET") {
    const page = Math.max(1, Number(query.get("page") || 1));
    const pageSize = Math.max(1, Math.min(Number(query.get("page_size") || 20), 50));
    const all = [
      {
        first_name: "Alice",
        last_name: "Johnson",
        display_name: "Alice Johnson",
        completed_orders: 2,
        earned_stars: "20",
      },
      {
        first_name: "Bob",
        last_name: "Smith",
        display_name: "Bob Smith",
        completed_orders: 1,
        earned_stars: "10",
      },
      {
        first_name: "Carla",
        last_name: "Nguyen",
        display_name: "Carla Nguyen",
        completed_orders: 3,
        earned_stars: "15",
      },
    ];
    const start = (page - 1) * pageSize;
    return {
      page,
      page_size: pageSize,
      total: all.length,
      items: all.slice(start, start + pageSize),
    } as T;
  }

  if (pathname === "/giveaway/tickets" && method === "GET") {
    return {
      available: 0,
      lifetime_earned: 24,
      spend_remainder_uzs: "1200.00",
      threshold_uzs: "5000.00",
      enabled: true,
    } as T;
  }

  if (pathname === "/giveaways" && method === "GET") {
    const status = String(query.get("status") || "active");
    const scope = String(query.get("scope") || "all");
    const sort = String(query.get("sort") || "date");
    const activeItems = [
      {
        id: "gw-all-gifts",
        prize_count: 12,
        prizes_preview: [
          { id: "p1", title: "Pool Float", pattern_color: "#E8953D" },
          { id: "p2", title: "Lunar Snake", pattern_color: "#7EC8E8" },
          { id: "p3", title: "Pool Float", pattern_color: "#B8845E" },
        ],
        ticket_pool_total: 135_245,
        ends_at: new Date(Date.now() + 105 * 60_000).toISOString(),
        status: "active",
        joined: true,
        your_tickets: 5,
        entry_open: true,
        drawing_pending: false,
      },
      {
        id: "gw-stars-burst",
        prize_count: 5,
        prizes_preview: [
          {
            id: "p4",
            title: "Jelly Bunny",
            pattern_color: "#9B7BFF",
            thumb_url: "/api/nfts/demo-jelly-bunny/preview-image",
          },
          {
            id: "p5",
            title: "Crystal Ball",
            pattern_color: "#4C6FFF",
            thumb_url: "/api/nfts/demo-crystal-ball/preview-image",
          },
          {
            id: "p6",
            title: "Owned Star",
            pattern_color: "#F5C542",
            thumb_url: "/api/nfts/demo-owned-star/preview-image",
          },
        ],
        ticket_pool_total: 42_800,
        ends_at: new Date(Date.now() + 2 * 86_400_000 + 3 * 3_600_000).toISOString(),
        status: "active",
        joined: false,
        your_tickets: 0,
        entry_open: true,
        drawing_pending: false,
      },
    ];
    const completedItems = [
      {
        id: "gw-feb-draw",
        prize_count: 3,
        prizes_preview: activeItems[0]!.prizes_preview,
        ticket_pool_total: 210_004,
        ends_at: iso(-86_400_000),
        status: "completed",
        joined: true,
        your_tickets: 12,
        entry_open: false,
        drawing_pending: false,
      },
      {
        id: "gw-cancelled-draw",
        prize_count: 3,
        prizes_preview: activeItems[0]!.prizes_preview,
        ticket_pool_total: 0,
        ends_at: iso(-172_800_000),
        status: "cancelled",
        joined: false,
        your_tickets: 0,
        entry_open: false,
        drawing_pending: false,
      },
    ];
    let items = status === "completed" ? completedItems : activeItems;
    if (scope === "mine") items = items.filter((row) => row.joined);
    items = [...items];
    if (sort === "pool") {
      items.sort((a, b) => b.ticket_pool_total - a.ticket_pool_total);
    } else if (status === "completed") {
      items.sort(
        (a, b) => new Date(b.ends_at).getTime() - new Date(a.ends_at).getTime(),
      );
    } else {
      items.sort(
        (a, b) => new Date(a.ends_at).getTime() - new Date(b.ends_at).getTime(),
      );
    }
    return { items } as T;
  }

  if (pathname.startsWith("/giveaways/") && method === "GET") {
    const id = decodeURIComponent(pathname.replace(/^\/giveaways\//, ""));
    const mockMeParticipantName =
      `${MOCK_ME.telegram_first_name} ${MOCK_ME.telegram_last_name}`.trim() ||
      MOCK_ME.telegram_username;
    const mockTopParticipants = (total: number) => {
      const cap = Math.max(0, Math.min(total, 100));
      const base = [
        {
          rank: 1,
          user_id: MOCK_ME.id,
          name: mockMeParticipantName,
          tickets: 15_400,
          photo_url: MOCK_ME.avatar_url,
        },
        { rank: 2, name: "Lunar Sphinx", tickets: 13_700, photo_url: "" },
        { rank: 3, name: "Opal Nomad 346", tickets: 8_300, photo_url: "" },
        { rank: 4, name: "Fancy Badger", tickets: 6_700, photo_url: "" },
        { rank: 5, name: "ik***v6", tickets: 5_200, photo_url: "" },
        { rank: 6, name: "ph***sd", tickets: 4_900, photo_url: "" },
        { rank: 7, name: "Nova Rider", tickets: 4_400, photo_url: "" },
        { rank: 8, name: "Mint Cloud", tickets: 3_900, photo_url: "" },
        { rank: 9, name: "tg***88", tickets: 3_500, photo_url: "" },
        { rank: 10, name: "Star Hopper", tickets: 3_100, photo_url: "" },
        { rank: 11, name: "Zen Fox", tickets: 2_800, photo_url: "" },
      ];
      if (cap <= base.length) return base.slice(0, cap);
      const out = [...base];
      for (let rank = base.length + 1; rank <= cap; rank += 1) {
        out.push({
          rank,
          name: rank % 4 === 0 ? `tg***${String(rank).slice(-2)}` : `Player ${rank}`,
          tickets: Math.max(50, Math.round(2_750 - rank * 24)),
          photo_url: "",
        });
      }
      return out;
    };
    const prizeCatalog = [
      {
        id: "p1",
        title: "Pool Float",
        pattern_color: "#E8953D",
        thumb_url: "/api/nfts/demo-owned-star/preview-image",
      },
      { id: "p2", title: "Lunar Snake", pattern_color: "#7EC8E8" },
      { id: "p3", title: "Pool Float", pattern_color: "#B8845E" },
      { id: "p4", title: "Lunar Snake", pattern_color: "#6B9AC4" },
      { id: "p5", title: "Lunar Snake", pattern_color: "#8B6F47" },
      { id: "p6", title: "Lunar Snake", pattern_color: "#2E8B6E" },
      { id: "p7", title: "Jelly Bunny", pattern_color: "#9B7BFF", thumb_url: "/api/nfts/demo-jelly-bunny/preview-image" },
      { id: "p8", title: "Crystal Ball", pattern_color: "#4C6FFF", thumb_url: "/api/nfts/demo-crystal-ball/preview-image" },
      { id: "p9", title: "Owned Star", pattern_color: "#F5C542", thumb_url: "/api/nfts/demo-owned-star/preview-image" },
      { id: "p10", title: "Pool Float", pattern_color: "#D08030" },
      { id: "p11", title: "Lunar Snake", pattern_color: "#5A7FB8" },
      { id: "p12", title: "Pool Float", pattern_color: "#A06840" },
    ];
    const activeDetail = {
      id: "gw-all-gifts",
      prize_count: 12,
      prizes_preview: prizeCatalog.slice(0, 3),
      ticket_pool_total: 165_344,
      ends_at: new Date(Date.now() + 88 * 60_000).toISOString(),
      status: "active" as const,
      joined: true,
      your_tickets: 5,
      participant_count: 631,
      prizes: prizeCatalog,
      top_participants: mockTopParticipants(100),
      top_participants_total: 100,
      min_tickets_per_entry: 1,
      entry_open: true,
      drawing_pending: false,
    };
    const completedDetail = {
      ...activeDetail,
      id: "gw-feb-draw",
      prize_count: 3,
      prizes_preview: prizeCatalog.slice(0, 3),
      prizes: prizeCatalog.slice(0, 3),
      ticket_pool_total: 210_004,
      ends_at: iso(-86_400_000),
      status: "completed" as const,
      entry_open: false,
      drawing_pending: false,
      participant_count: 412,
      winners: [
        {
          id: "w1",
          place: 1,
          user_id: MOCK_ME.id,
          name: mockMeParticipantName,
          photo_url: MOCK_ME.avatar_url,
          prize_title: "Pool Float",
          prize_thumb_url: prizeCatalog[0].thumb_url,
          prize_preview_url: prizeCatalog[0].thumb_url,
        },
        {
          id: "w2",
          place: 2,
          user_id: 90210,
          name: "Opal Nomad 346",
          photo_url: "",
          prize_title: "Lunar Snake",
          prize_thumb_url: prizeCatalog[1].thumb_url ?? null,
          prize_preview_url: prizeCatalog[1].thumb_url ?? null,
        },
        {
          id: "w3",
          place: 3,
          user_id: 77102,
          name: "Lunar Sphinx",
          photo_url: "",
          prize_title: "Jelly Bunny",
          prize_thumb_url: prizeCatalog[6].thumb_url ?? null,
          prize_preview_url: prizeCatalog[6].thumb_url ?? null,
        },
      ],
    };
    const cancelledDetail = {
      ...activeDetail,
      id: "gw-cancelled-draw",
      prize_count: 3,
      prizes_preview: prizeCatalog.slice(0, 3),
      prizes: prizeCatalog.slice(0, 3),
      ticket_pool_total: 0,
      ends_at: iso(-172_800_000),
      status: "cancelled" as const,
      joined: false,
      your_tickets: 0,
      entry_open: false,
      drawing_pending: false,
      participant_count: 0,
      top_participants: mockTopParticipants(0),
      top_participants_total: 0,
    };
    const lookup: Record<string, typeof activeDetail | typeof completedDetail | typeof cancelledDetail> = {
      "gw-all-gifts": activeDetail,
      "gw-stars-burst": {
        ...activeDetail,
        id: "gw-stars-burst",
        prize_count: 5,
        prizes: prizeCatalog.slice(6, 11),
        prizes_preview: prizeCatalog.slice(6, 9),
        ticket_pool_total: 42_800,
        participant_count: 188,
        top_participants: mockTopParticipants(48),
        top_participants_total: 48,
      },
      "gw-feb-draw": completedDetail,
      "gw-cancelled-draw": cancelledDetail,
    };
    const row = lookup[id];
    if (!row) throw new MockApiError("NOT_FOUND", "Giveaway not found", 404);
    return row as T;
  }

  if (pathname === "/rewards" && method === "GET") {
    return {
      asset_symbol: "STARS",
      available: MOCK_ME.reward_stars,
      lifetime_earned: "200",
      lifetime_withdrawn: "75",
      withdraw_enabled: true,
      withdraw_min: "50",
      withdraw_max: "3000",
      pending_topup: (() => {
        const row = refreshMockPendingTopup();
        return row && row.status === "pending" && row.can_pay ? row : null;
      })(),
    } as T;
  }

  if (pathname === "/rewards/ledger" && method === "GET") {
    const entryType = String(query.get("entry_type") || "");
    const all = [
      {
        id: 1,
        entry_type: "credit",
        asset_symbol: "STARS",
        amount: "500",
        reason: "balance_topup",
        created_at: iso(-3_600_000),
        status: "completed",
        metadata: { amount_fiat: "125000", fiat_currency: "UZS" },
      },
      {
        id: 2,
        entry_type: "debit",
        asset_symbol: "STARS",
        amount: "120",
        reason: "order_payment",
        created_at: iso(-5_400_000),
        status: "completed",
        metadata: { order_id: "1042", product_type: "NFT", product: "Plush Pepe #7" },
      },
      {
        id: 3,
        entry_type: "debit",
        asset_symbol: "STARS",
        amount: "75",
        reason: "order_nft",
        created_at: iso(-6_000_000),
        status: "completed",
        metadata: { order_id: "1038", slug: "Plush Pepe" },
      },
      {
        id: 4,
        entry_type: "debit",
        asset_symbol: "STARS",
        amount: "200",
        reason: "reward_withdraw",
        created_at: iso(-7_200_000),
        status: "failed",
        failure_code: "fragment_error",
        failure_reason: "Recipient not found on Fragment",
        metadata: { destination_address: "@unknown_user" },
      },
      {
        id: 5,
        entry_type: "credit",
        asset_symbol: "STARS",
        amount: "10",
        reason: "referral_referrer",
        created_at: iso(-86_400_000),
        status: "completed",
      },
      {
        id: 6,
        entry_type: "credit",
        asset_symbol: "STARS",
        amount: "15",
        reason: "claim",
        created_at: iso(-172_800_000),
        status: "completed",
      },
      {
        id: 7,
        entry_type: "credit",
        asset_symbol: "STARS",
        amount: "250",
        reason: "nft_sale",
        created_at: iso(-259_200_000),
        status: "completed",
        metadata: { slug: "Plush Pepe #42", order_id: "990" },
      },
      {
        id: 8,
        entry_type: "credit",
        asset_symbol: "STARS",
        amount: "5",
        reason: "reward_withdraw_refund",
        created_at: iso(-345_600_000),
        status: "completed",
      },
      {
        id: 9,
        entry_type: "debit",
        asset_symbol: "STARS",
        amount: "50",
        reason: "order_premium",
        created_at: iso(-432_000_000),
        status: "completed",
        metadata: { order_id: "1011", quantity: 12 },
      },
      {
        id: 10,
        entry_type: "debit",
        asset_symbol: "STARS",
        amount: "150",
        reason: "reward_withdraw",
        created_at: iso(-518_400_000),
        status: "pending",
        metadata: { destination_address: "@carla_ng" },
      },
    ].filter((row) => !entryType || row.entry_type === entryType);
    const page = Math.max(1, Number(query.get("page") || 1));
    const pageSize = Math.max(1, Number(query.get("page_size") || 20));
    const start = (page - 1) * pageSize;
    return {
      page,
      page_size: pageSize,
      total: all.length,
      items: all.slice(start, start + pageSize),
    } as T;
  }

  if (pathname === "/balance/topup/quote" && method === "GET") {
    const qty = Math.max(50, Number(query.get("quantity") || 50));
    return {
      quantity: qty,
      asset_symbol: "STARS",
      fiat_currency: "UZS",
      amount_fiat: String(qty * 250),
      amount_usdt_charged: String((qty * 0.015).toFixed(4)),
      min_quantity: 50,
      max_quantity: 3000,
    } as T;
  }

  if (pathname === "/balance/topup" && method === "POST") {
    const qty = Math.max(50, Number(body.quantity || 50));
    const id = `bt-${Date.now()}`;
    MOCK_PENDING_TOPUP = {
      id,
      number: 9001,
      op_type: "balance_topup",
      status: "pending",
      asset_symbol: "STARS",
      amount: String(qty),
      quantity: qty,
      fiat_currency: "UZS",
      amount_fiat: String(qty * 250),
      created_at: new Date().toISOString(),
      completed_at: null,
      can_pay: true,
      can_cancel: true,
      payment_expires_at: mockTopupExpiresAt(),
      payment: {
        amount_to_pay: String(qty * 250),
        fiat_currency: "UZS",
        card: {
          number: "8600123412345678",
          holder_name: "STARPAY",
          last4: "5678",
        },
      },
    };
    return MOCK_PENDING_TOPUP as T;
  }

  const topupCancelMatch = pathname.match(/^\/balance\/topup\/([^/]+)\/cancel$/);
  if (topupCancelMatch && method === "POST") {
    const id = decodeURIComponent(topupCancelMatch[1]);
    if (!MOCK_PENDING_TOPUP || MOCK_PENDING_TOPUP.id !== id) {
      throw new MockApiError("OPERATION_NOT_FOUND", "Top-up not found", 404);
    }
    MOCK_PENDING_TOPUP = {
      ...MOCK_PENDING_TOPUP,
      status: "cancelled",
      can_pay: false,
      can_cancel: false,
      payment_expires_at: null,
    };
    return MOCK_PENDING_TOPUP as T;
  }

  if (pathname.startsWith("/balance/topup/") && method === "GET") {
    const id = pathname.split("/").pop() || "";
    refreshMockPendingTopup();
    if (MOCK_PENDING_TOPUP && MOCK_PENDING_TOPUP.id === id) {
      return MOCK_PENDING_TOPUP as T;
    }
    return {
      id,
      number: 9001,
      op_type: "balance_topup",
      status: "pending",
      asset_symbol: "STARS",
      amount: "50",
      quantity: 50,
      fiat_currency: "UZS",
      amount_fiat: "12500",
      created_at: new Date().toISOString(),
      completed_at: null,
      can_pay: true,
      can_cancel: true,
      payment_expires_at: mockTopupExpiresAt(),
      payment: {
        amount_to_pay: "12500",
        fiat_currency: "UZS",
        card: {
          number: "8600123412345678",
          holder_name: "STARPAY",
          last4: "5678",
        },
      },
    } as T;
  }

  if (pathname === "/rewards/withdraw" && method === "POST") {
    const amount = String(body.amount || "0");
    const amountNum = Number(amount);
    const availableNum = Number(MOCK_ME.reward_stars);
    if (!Number.isFinite(amountNum) || amountNum <= 0) {
      throw new MockApiError("INVALID_AMOUNT", "Invalid amount", 400);
    }
    if (amountNum > availableNum) {
      throw new MockApiError("INSUFFICIENT_BALANCE", "Insufficient balance", 400);
    }
    MOCK_ME.reward_stars = String(Math.max(0, availableNum - amountNum));
    const destination = String(body.destination_address || MOCK_RECIPIENT).replace(/^@/, "");
    return {
      id: `op-${Date.now()}`,
      number: 1001,
      op_type: "reward_withdraw",
      status: "pending",
      asset_symbol: "STARS",
      amount,
      destination_address: destination,
      failure_code: null,
      created_at: iso(),
      completed_at: null,
    } as T;
  }

  if (pathname === "/tasks" && method === "GET") {
    const page = Number(query.get("page") || 1);
    const pageSize = Number(query.get("page_size") || 20);
    const tab = (query.get("tab") || "").toLowerCase();
    const all = [
      {
        code: "bot_open_daily",
        title: "Open the app",
        description: "",
        cadence: "daily",
        metric: "bot_open",
        target_count: 1,
        reward_amount: "1",
        reward_asset: "STARS",
        period_key: "2026-08-07",
        progress: 0,
        status: "active",
        requires_proof: false,
        claimable_id: null,
        metadata: {},
      },
      {
        code: "channel_join_1",
        title: "Join news channel",
        description: "Stay updated with StarPay news",
        cadence: "once",
        metric: "channel_join",
        target_count: 1,
        reward_amount: "3",
        reward_asset: "STARS",
        period_key: "",
        progress: 0,
        status: "active",
        requires_proof: false,
        claimable_id: null,
        metadata: { channel_username: "starpay_news" },
      },
      {
        code: "invite_1",
        title: "Invite 1 friend",
        description: "Share your referral link",
        cadence: "once",
        metric: "invite_count",
        target_count: 1,
        reward_amount: "2",
        reward_asset: "STARS",
        period_key: "",
        progress: 0,
        status: "active",
        requires_proof: false,
        claimable_id: null,
        metadata: {},
      },
      {
        code: "invite_2",
        title: "Invite 2 friends",
        description: "",
        cadence: "once",
        metric: "invite_count",
        target_count: 2,
        reward_amount: "4",
        reward_asset: "STARS",
        period_key: "",
        progress: 1,
        status: "active",
        requires_proof: false,
        claimable_id: null,
        metadata: {},
      },
      {
        code: "invite_3",
        title: "Invite 3 friends",
        description: "",
        cadence: "once",
        metric: "invite_count",
        target_count: 3,
        reward_amount: "8",
        reward_asset: "STARS",
        period_key: "",
        progress: 1,
        status: "active",
        requires_proof: false,
        claimable_id: null,
        metadata: {},
      },
      {
        code: "buy_daily_1",
        title: "Complete 1 buy today",
        description: "",
        cadence: "daily",
        metric: "buy_count",
        target_count: 1,
        reward_amount: "4",
        reward_asset: "STARS",
        period_key: "2026-08-07",
        progress: 0,
        status: "active",
        requires_proof: false,
        claimable_id: null,
        metadata: {},
      },
      {
        code: "buy_daily_2",
        title: "Complete 2 buys today",
        description: "",
        cadence: "daily",
        metric: "buy_count",
        target_count: 2,
        reward_amount: "8",
        reward_asset: "STARS",
        period_key: "2026-08-07",
        progress: 0,
        status: "active",
        requires_proof: false,
        claimable_id: null,
        metadata: {},
      },
      {
        code: "buy_daily_3",
        title: "Complete 3 buys today",
        description: "",
        cadence: "daily",
        metric: "buy_count",
        target_count: 3,
        reward_amount: "16",
        reward_asset: "STARS",
        period_key: "2026-08-07",
        progress: 0,
        status: "active",
        requires_proof: false,
        claimable_id: null,
        metadata: {},
      },
    ];
    const specialOrder: Record<string, number> = { bot_open: 0, channel_join: 1 };
    const filtered =
      tab === "special"
        ? all
            .filter((row) => row.metric in specialOrder)
            .sort((a, b) => specialOrder[a.metric] - specialOrder[b.metric])
        : tab === "buys"
          ? all.filter((row) => row.metric === "buy_count")
          : tab === "referrals"
            ? all.filter((row) => row.metric === "invite_count")
            : all;
    const start = (page - 1) * pageSize;
    return {
      page,
      page_size: pageSize,
      total: filtered.length,
      items: filtered.slice(start, start + pageSize),
    } as T;
  }

  if (pathname === "/tasks/bot-open" && method === "POST") {
    return { ok: true, touched: 1, claimable_ids: [] } as T;
  }

  if (pathname.match(/^\/tasks\/[^/]+\/verify$/) && method === "POST") {
    return { ok: true, status: "completed", progress: 1, claimable_id: null } as T;
  }

  if (pathname === "/rewards/claimable" && method === "GET") {
    const page = Number(query.get("page") || 1);
    const pageSize = Number(query.get("page_size") || 20);
    const items = [
      {
        id: 1,
        amount: "10",
        asset_symbol: "STARS",
        source_type: "task",
        title: "Invite 2 friends",
        created_at: iso(-60_000),
      },
    ];
    return {
      page,
      page_size: pageSize,
      total: items.length,
      total_amount: "10",
      items: items.slice((page - 1) * pageSize, page * pageSize),
    } as T;
  }

  if (pathname === "/rewards/claim" && method === "POST") {
    const claimed = 10;
    MOCK_ME.reward_stars = String(Number(MOCK_ME.reward_stars) + claimed);
    return {
      claimed_count: 1,
      claimed_total: String(claimed),
      available: MOCK_ME.reward_stars,
      items: [],
    } as T;
  }

  if (pathname === "/subscriptions/plans" && method === "GET") {
    return {
      items: [
        {
          code: "basic",
          title: "Basic",
          description: "5% off every purchase",
          discount_percent: "5",
          price_uzs: "20000",
          duration_days: 30,
        },
        {
          code: "plus",
          title: "Plus",
          description: "10% off every purchase",
          discount_percent: "10",
          price_uzs: "35000",
          duration_days: 30,
        },
        {
          code: "pro",
          title: "Pro",
          description: "15% off every purchase",
          discount_percent: "15",
          price_uzs: "45000",
          duration_days: 30,
        },
      ],
    } as T;
  }

  if (pathname === "/subscriptions/me" && method === "GET") {
    return {
      active: {
        plan: MOCK_BASIC_PLAN,
        starts_at: iso(-3 * 24 * 3_600_000),
        ends_at: iso(27 * 24 * 3_600_000),
        status: "active",
      },
      pending_order: null,
    } as T;
  }

  if (pathname === "/subscriptions/orders" && method === "POST") {
    throw new MockApiError("ALREADY_SUBSCRIBED", "An active subscription already exists", 409);
  }

  if (pathname === "/nfts/facets" && method === "GET") {
    return mockNftFacets() as T;
  }

  if (pathname === "/nfts" && method === "GET") {
    const page = Number(query.get("page") || 1);
    const pageSize = Number(query.get("page_size") || 12);
    const facets = mockNftFacets();
    return {
      ...paginate(MOCK_CATALOG_NFTS, page, pageSize),
      collections: facets.collections,
      facets,
      purchase_available: true,
    } as T;
  }

  const nftSlugMatch = pathname.match(/^\/nfts\/([^/]+)$/);
  if (nftSlugMatch && method === "GET") {
    const slug = decodeURIComponent(nftSlugMatch[1]);
    const catalog = MOCK_CATALOG_NFTS.find((row) => row.slug === slug);
    if (catalog) return catalog as T;
    // Marketplace only exposes actively listed inventory rows (same as backend).
    const owned = findOwnedNft(slug);
    if (owned?.status === "listed") {
      return {
        ...owned,
        purchase_available: !owned.is_owner,
      } as T;
    }
    throw new MockApiError("NFT_UNAVAILABLE", "NFT not found", 404);
  }

  if (pathname === "/inventory/facets" && method === "GET") {
    return mockNftFacets() as T;
  }

  if (pathname === "/inventory/deposit-info" && method === "GET") {
    return {
      username: MOCK_ME.telegram_username || "starpay_user",
      gift_guide_images: [
        "/inventory/deposit-guide/step-1.jpg",
        "/inventory/deposit-guide/step-2.jpg",
        "/inventory/deposit-guide/step-3.jpg",
        "/inventory/deposit-guide/step-4.jpg",
      ],
      instructions: ["Send a gift to @starpay_bot to deposit into your inventory."],
    } as T;
  }

  if (pathname === "/inventory/gifts" && method === "GET") {
    const page = Number(query.get("page") || 1);
    const pageSize = Number(query.get("page_size") || 24);
    return mockInventoryGiftsPage(page, pageSize) as T;
  }

  const inventoryGiftMatch = pathname.match(/^\/inventory\/gifts\/([^/]+)$/);
  if (inventoryGiftMatch && method === "GET") {
    const giftId = decodeURIComponent(inventoryGiftMatch[1]);
    const row = findMockInventoryGift(giftId);
    if (!row) {
      throw new MockApiError("NOT_FOUND", "Gift not found", 404);
    }
    return { ...row } as T;
  }

  const inventoryGiftWithdrawMatch = pathname.match(/^\/inventory\/gifts\/([^/]+)\/withdraw$/);
  if (inventoryGiftWithdrawMatch && method === "POST") {
    const giftId = decodeURIComponent(inventoryGiftWithdrawMatch[1]);
    const row = findMockInventoryGift(giftId);
    if (!row) {
      throw new MockApiError("NOT_FOUND", "Gift not found", 404);
    }
    return {
      ...row,
      status: "withdraw_pending",
      recipient: String(body.recipient || "").replace(/^@/, ""),
      anonymous: Boolean(body.anonymous),
      message: String(body.message || ""),
    } as T;
  }

  if (pathname === "/spend-gifts" && method === "GET") {
    const baseGift = {
      star_count: 50,
      is_animated: false,
      preview_url: "",
      thumb_url: "",
      animated_url: "",
    };
    const items = [
      {
        id: "tier-1",
        threshold_usd: "10.00",
        threshold_uzs: "125000",
        spent_usd: "4.50",
        progress: 0.45,
        unlocked: false,
        claimed_today: MOCK_SPEND_GIFT_CLAIMED.has("tier-1"),
        sort_order: 0,
        gift: {
          ...baseGift,
          id: "mock-gift-1",
          gift_id: "mock-gift-1",
          title: "Rose",
          title_en: "Rose",
          title_ru: "Роза",
          title_uz: "Atirgul",
        },
      },
      {
        id: "tier-2",
        threshold_usd: "5.00",
        threshold_uzs: "62500",
        spent_usd: "4.50",
        progress: 0.9,
        unlocked: false,
        claimed_today: MOCK_SPEND_GIFT_CLAIMED.has("tier-2"),
        sort_order: 1,
        gift: {
          ...baseGift,
          id: "mock-gift-2",
          gift_id: "mock-gift-2",
          title: "Heart",
          title_en: "Heart",
          title_ru: "Сердце",
          title_uz: "Yurak",
        },
      },
      {
        id: "tier-3",
        threshold_usd: "3.00",
        threshold_uzs: "37500",
        spent_usd: "4.50",
        progress: 1,
        unlocked: true,
        claimed_today: true,
        sort_order: 2,
        gift: {
          ...baseGift,
          id: "mock-gift-3",
          gift_id: "mock-gift-3",
          title: "Bear",
          title_en: "Bear",
          title_ru: "Мишка",
          title_uz: "Ayiq",
        },
      },
      {
        id: "tier-claimable",
        threshold_usd: "2.00",
        threshold_uzs: "100000",
        spent_usd: "4.50",
        progress: 1,
        unlocked: true,
        claimed_today: MOCK_SPEND_GIFT_CLAIMED.has("tier-claimable"),
        sort_order: 3,
        gift: {
          ...baseGift,
          id: "mock-gift-claimable",
          gift_id: "mock-gift-claimable",
          title: "Gift box",
          title_en: "Gift box",
          title_ru: "Подарок",
          title_uz: "Sovg‘a",
        },
      },
    ];
    items.sort(
      (a, b) =>
        Number(a.threshold_usd) - Number(b.threshold_usd) ||
        (a.sort_order ?? 0) - (b.sort_order ?? 0),
    );
    return {
      enabled: true,
      spent_usd: "4.50",
      resets_at: new Date(Date.now() + 86_400_000).toISOString(),
      items,
    } as T;
  }

  if (pathname.startsWith("/spend-gifts/tiers/") && method === "GET") {
    const tierId = pathname.split("/").pop() || "tier-1";
    const claimable = tierId === "tier-claimable" || tierId === "tier-3";
    const claimed =
      tierId === "tier-3" || MOCK_SPEND_GIFT_CLAIMED.has(tierId);
    return {
      id: tierId,
      threshold_usd: claimable ? (tierId === "tier-claimable" ? "2.00" : "3.00") : "5.00",
      spent_usd: "4.50",
      progress: claimable ? 1 : 0.45,
      unlocked: claimable,
      claimed_today: claimed,
      sort_order: 0,
      resets_at: new Date(Date.now() + 86_400_000).toISOString(),
      gift: {
        id: `mock-gift-${tierId}`,
        gift_id: `mock-gift-${tierId}`,
        star_count: 50,
        is_animated: false,
        title: tierId === "tier-claimable" ? "Gift box" : "Rose",
        title_en: tierId === "tier-claimable" ? "Gift box" : "Rose",
        title_ru: tierId === "tier-claimable" ? "Подарок" : "Роза",
        title_uz: tierId === "tier-claimable" ? "Sovg‘a" : "Atirgul",
        preview_url: "",
        thumb_url: "",
        animated_url: "",
      },
    } as T;
  }

  if (pathname === "/spend-gifts/claim" && method === "POST") {
    const tierId = String(body.tier_id || "tier-claimable");
    if (tierId === "tier-3" || MOCK_SPEND_GIFT_CLAIMED.has(tierId)) {
      throw new MockApiError("SPEND_GIFT_CLAIMED", "Already claimed today", 409);
    }
    if (tierId !== "tier-claimable") {
      throw new MockApiError("SPEND_GIFT_LOCKED", "Spend more today to unlock this gift", 400);
    }
    MOCK_SPEND_GIFT_CLAIMED.add(tierId);
    const claim = {
      id: `claim-mock-${tierId}`,
      number: 1001 + MOCK_SPEND_GIFT_CLAIMED.size,
      status: "pending",
      claim_date: new Date().toISOString().slice(0, 10),
      recipient: String(body.recipient || "friend").replace(/^@/, ""),
      anonymous: Boolean(body.anonymous),
      message: String(body.message || ""),
      spent_usd: "4.50",
      threshold_usd: "2.00",
      tier_id: tierId,
      gift: {
        id: "mock-gift-claimable",
        gift_id: "mock-gift-claimable",
        star_count: 50,
        is_animated: false,
        title: "Gift box",
        title_en: "Gift box",
        title_ru: "Подарок",
        title_uz: "Sovg‘a",
        preview_url: "",
        thumb_url: "",
        animated_url: "",
      },
      completed_at: null,
      created_at: new Date().toISOString(),
    };
    MOCK_SPEND_GIFT_LAST_CLAIM = claim;
    // Design mode: treat pending as claimed for list (optimistic slot).
    return claim as T;
  }

  if (pathname.startsWith("/spend-gifts/claims/") && method === "GET") {
    const claimId = pathname.split("/").pop() || "claim-mock-1";
    if (MOCK_SPEND_GIFT_LAST_CLAIM && String(MOCK_SPEND_GIFT_LAST_CLAIM.id) === claimId) {
      return MOCK_SPEND_GIFT_LAST_CLAIM as T;
    }
    return {
      id: claimId,
      number: 1001,
      status: "completed",
      claim_date: new Date().toISOString().slice(0, 10),
      recipient: "friend",
      anonymous: false,
      message: "",
      spent_usd: "4.50",
      threshold_usd: "2.00",
      tier_id: "tier-claimable",
      gift: {
        id: "mock-gift-claimable",
        gift_id: "mock-gift-claimable",
        star_count: 50,
        is_animated: false,
        title: "Gift box",
        title_en: "Gift box",
        title_ru: "Подарок",
        title_uz: "Sovg‘a",
        preview_url: "",
        thumb_url: "",
        animated_url: "",
      },
      completed_at: new Date().toISOString(),
      created_at: new Date().toISOString(),
    } as T;
  }

  if (pathname === "/inventory/premium/unlocked" && method === "GET") {
    return { unlocked: MOCK_ME.inventory_premium_unlocked } as T;
  }

  if (pathname === "/inventory/premium" && method === "GET") {
    const page = Number(query.get("page") || 1);
    const pageSize = Number(query.get("page_size") || 24);
    return mockInventoryPremiumPage(page, pageSize) as T;
  }

  if (pathname === "/inventory/premium/redeem" && method === "POST") {
    const body = (init?.body ? JSON.parse(String(init.body)) : {}) as {
      premium_months?: number;
      quantity?: number;
      recipient?: string;
    };
    const months = Number(body.premium_months);
    const qty = Math.max(1, Math.floor(Number(body.quantity) || 1));
    if (![3, 6, 12].includes(months)) {
      throw new MockApiError("INVALID_AMOUNT", "Unsupported premium period", 400);
    }
    if (!(body.recipient || "").trim()) {
      throw new MockApiError("INVALID_RECIPIENT", "Recipient is required", 400);
    }
    let left = qty;
    for (const row of MOCK_INVENTORY_PREMIUM) {
      if (left <= 0) break;
      if (row.premium_months === months && row.status === "in_inventory") {
        (row as { status: string }).status = "redeeming";
        left -= 1;
      }
    }
    if (left > 0) {
      throw new MockApiError("INSUFFICIENT_INVENTORY", "Not enough Premium in inventory", 400);
    }
    const recipient = String(body.recipient || "").trim();
    MOCK_INVENTORY_EXTRA_HISTORY.unshift({
      id: `evt-premium-${Date.now()}`,
      number: mockInventoryExtraHistorySeq++,
      item_type: "premium",
      ref_id: "inv-prem-1",
      slug: `${months}m`,
      kind: "redeem_started",
      status: "pending",
      payload: {
        status: "pending",
        premium_months: months,
        recipient,
      },
      created_at: new Date().toISOString(),
      title: `${months}m`,
      name: `${months}m`,
      preview_url: "",
    });
    return { ok: true, quantity: qty } as T;
  }

  if (pathname === "/inventory/history" && method === "GET") {
    const page = Number(query.get("page") || 1);
    const pageSize = Number(query.get("page_size") || 20);
    const owned = MOCK_OWNED_NFTS[0];
    const events = [
      {
        id: "evt-1",
        number: 10_401,
        slug: owned.slug,
        kind: "deposited",
        status: "completed",
        payload: {},
        created_at: iso(-86_400_000 * 3),
        title: owned.title,
        name: owned.name,
        preview_url: `/api/nfts/${owned.slug}/preview-image`,
      },
      {
        id: "evt-2",
        number: 10_402,
        slug: owned.slug,
        kind: "listed",
        status: "completed",
        payload: { price_stars: 12_500 },
        created_at: iso(-86_400_000 * 2),
        title: owned.title,
        name: owned.name,
        preview_url: `/api/nfts/${owned.slug}/preview-image`,
      },
      {
        id: "evt-3",
        number: 10_403,
        slug: owned.slug,
        kind: "sold",
        status: "completed",
        payload: { price_stars: 12_500, order_id: "ord-demo-1", order_number: 88_201 },
        created_at: iso(-86_400_000),
        title: owned.title,
        name: owned.name,
        preview_url: `/api/nfts/${owned.slug}/preview-image`,
      },
      {
        id: "evt-4",
        number: 10_404,
        slug: "demo-catalog-star",
        kind: "bought",
        status: "completed",
        payload: { price_stars: 9800, order_id: "ord-demo-2", order_number: 88_202 },
        created_at: iso(-43_200_000),
        title: "Demo Star",
        name: "Demo Star #1",
        preview_url: "/api/nfts/demo-catalog-star/preview-image",
      },
      {
        id: "evt-5",
        number: 10_405,
        slug: owned.slug,
        kind: "sold",
        status: "failed",
        payload: {
          status: "failed",
          price_stars: 12_500,
          order_id: "ord-demo-fail",
          order_number: 88_299,
        },
        created_at: iso(-21_600_000),
        title: owned.title,
        name: owned.name,
        preview_url: `/api/nfts/${owned.slug}/preview-image`,
      },
      {
        id: "evt-6",
        number: 10_406,
        slug: owned.slug,
        kind: "missing",
        status: "failed",
        payload: { status: "failed" },
        created_at: iso(-10_800_000),
        title: owned.title,
        name: owned.name,
        preview_url: `/api/nfts/${owned.slug}/preview-image`,
      },
    ];
    const merged = [...MOCK_INVENTORY_EXTRA_HISTORY, ...events].sort(
      (a, b) =>
        new Date(String(b.created_at || 0)).getTime() -
        new Date(String(a.created_at || 0)).getTime(),
    );
    return paginate(merged, page, pageSize) as T;
  }

  if (pathname === "/inventory" && method === "GET") {
    const page = Number(query.get("page") || 1);
    const pageSize = Number(query.get("page_size") || 12);
    const tab = (query.get("tab") || "owned").toLowerCase();
    const items = tab === "history" ? [] : MOCK_OWNED_NFTS;
    const facets = mockNftFacets();
    return {
      ...paginate(items, page, pageSize),
      collections: facets.collections,
      facets,
    } as T;
  }

  const inventorySlugMatch = pathname.match(/^\/inventory\/([^/]+)$/);
  if (inventorySlugMatch && method === "GET") {
    const slug = decodeURIComponent(inventorySlugMatch[1]);
    const item = findOwnedNft(slug);
    if (!item) throw new MockApiError("NOT_FOUND", "NFT not found", 404);
    return { ...item } as T;
  }

  const inventoryListMatch = pathname.match(/^\/inventory\/([^/]+)\/list$/);
  if (inventoryListMatch && method === "POST") {
    const slug = decodeURIComponent(inventoryListMatch[1]);
    const price = Math.max(1, Number(body.price_stars || 0));
    return updateOwnedNftListing(slug, {
      status: "listed",
      list_price_stars: price,
      stars_price: price,
      purchase_available: false,
    }) as T;
  }

  const inventoryUnlistMatch = pathname.match(/^\/inventory\/([^/]+)\/unlist$/);
  if (inventoryUnlistMatch && method === "POST") {
    const slug = decodeURIComponent(inventoryUnlistMatch[1]);
    return updateOwnedNftListing(slug, {
      status: "in_inventory",
      list_price_stars: 0,
      stars_price: 0,
      purchase_available: false,
    }) as T;
  }

  const inventoryPriceMatch = pathname.match(/^\/inventory\/([^/]+)\/price$/);
  if (inventoryPriceMatch && method === "PATCH") {
    const slug = decodeURIComponent(inventoryPriceMatch[1]);
    const price = Math.max(1, Number(body.price_stars || 0));
    return updateOwnedNftListing(slug, {
      status: "listed",
      list_price_stars: price,
      stars_price: price,
      purchase_available: false,
    }) as T;
  }

  if (pathname.match(/^\/inventory\/[^/]+\/withdraw$/) && method === "POST") {
    return { ok: true, status: "withdraw_pending" } as T;
  }

  const subOrderMatch = pathname.match(/^\/subscriptions\/orders\/([^/]+)$/);
  if (subOrderMatch && method === "GET") {
    return {
      id: subOrderMatch[1],
      number: 501,
      status: "pending_payment",
      plan_code: "basic",
      discount_percent: "5",
      amount_fiat: "20000",
      fiat_currency: "UZS",
      duration_days: 30,
      paid_at: null,
      created_at: iso(),
      payment: makePayment("20000", {
        card: {
          number: "8600123412345678",
          holder_name: "STARPAY DEMO",
          last4: "5678",
        },
      }),
    } as T;
  }

  if (pathname === "/sse/ticket" && method === "GET") {
    return { ticket: "design-mock-ticket" } as T;
  }

  return undefined as T;
}
