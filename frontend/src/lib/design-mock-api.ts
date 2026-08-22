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

const MOCK_ME = {
  id: 1,
  telegram_id: 100001,
  telegram_username: "starpay_user",
  telegram_first_name: "Star",
  telegram_last_name: "Pay",
  locale: "ru",
  timezone: "Asia/Tashkent",
  preferred_currency: "USD",
  referral_code: "STARDEMO",
  reward_stars: "125",
};

const MOCK_CONFIG = {
  maintenance_mode: false,
  ready: true,
  config_version: 1,
  support_url: "https://t.me/starpay_support",
  community_url: "https://t.me/starpay_news",
  bot_username: "starpay_bot",
  referral_enabled: true,
  reward_withdraw_enabled: true,
  usd_uzs_rate: "12500",
  usd_rub_rate: "90",
  stars_volume_discounts: [],
  premium_volume_discounts: [],
  payment_methods: [
    { id: "p2p_uz", available: true },
    { id: "click", available: false },
    { id: "payme", available: false },
    { id: "whop_card", available: false },
    { id: "prime_rub", available: false },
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
  if (pathname === "/me" && method === "GET") {
    return MOCK_ME as T;
  }
  if (pathname === "/me" && method === "PATCH") {
    if (typeof body.preferred_currency === "string") {
      MOCK_ME.preferred_currency = body.preferred_currency;
    }
    if (typeof body.locale === "string") {
      MOCK_ME.locale = body.locale;
    }
    return MOCK_ME as T;
  }
  if (pathname.match(/^\/orders\/[^/]+\/checkout$/) && method === "POST") {
    const methodId = String(body.method || "");
    if (methodId === "p2p_uz") {
      return { pay_url: "", mode: "p2p", payment_id: "mock-p2p" } as T;
    }
    throw new MockApiError("PAYMENT_UNAVAILABLE", "External payments unavailable in design mode", 400);
  }
  if (pathname.match(/^\/subscriptions\/orders\/[^/]+\/checkout$/) && method === "POST") {
    const methodId = String(body.method || "");
    if (methodId === "p2p_uz") {
      return { pay_url: "", mode: "p2p", payment_id: "mock-p2p" } as T;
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
  if (pathname === "/leaderboards" && method === "GET") {
    return {
      daily: [
        { user_id: 1, name: "Star Pay", total_spent: "125000.00" },
        { user_id: 2, name: "Alice Johnson", total_spent: "98000.00" },
        { user_id: 3, name: "Bob Smith", total_spent: "54000.00" },
      ],
      weekly: [
        { user_id: 2, name: "Alice Johnson", total_spent: "210000.00" },
        { user_id: 1, name: "Star Pay", total_spent: "180000.00" },
      ],
      monthly: [
        { user_id: 1, name: "Star Pay", total_spent: "920000.00" },
        { user_id: 2, name: "Alice Johnson", total_spent: "640000.00" },
        { user_id: 3, name: "Bob Smith", total_spent: "410000.00" },
        { user_id: 4, name: "Carol Nguyen", total_spent: "220000.00" },
        { user_id: 5, name: "Dave Lee", total_spent: "150000.00" },
      ],
      periods: {
        daily: { starts_at: iso(-86_400_000), ends_at: iso(86_400_000) },
        weekly: { starts_at: iso(-604_800_000), ends_at: iso(86_400_000) },
        monthly: { starts_at: iso(-2_592_000_000), ends_at: iso(86_400_000) },
      },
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

  if (pathname === "/rewards" && method === "GET") {
    return {
      asset_symbol: "STARS",
      available: MOCK_ME.reward_stars,
      lifetime_earned: "200",
      lifetime_withdrawn: "75",
      withdraw_enabled: true,
      withdraw_min: "50",
      withdraw_max: "3000",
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
