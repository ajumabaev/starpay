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
const MOCK_RECIPIENT = "durov";

const MOCK_ME = {
  id: 1,
  telegram_id: 100001,
  telegram_username: "starpay_user",
  telegram_first_name: "Star",
  telegram_last_name: "Pay",
  locale: "ru",
  timezone: "Asia/Tashkent",
  preferred_currency: "UZS",
};

const MOCK_CONFIG = {
  maintenance_mode: false,
  ready: true,
  support_url: "https://t.me/starpay_support",
  bot_username: "starpay_bot",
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
  const amountFiat = partial.amount_fiat ?? String(Math.round(quantity * UZS_PER_STAR));
  const canPay = partial.status === "pending_payment";
  const number = partial.number ?? nextMockNumber++;
  const recipient = partial.recipient || partial.destination_address || MOCK_RECIPIENT;
  return {
    id: partial.id,
    number,
    status: partial.status,
    asset: "STARS",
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
  const qty = Number(body.quantity ?? body.amount_crypto ?? 0);
  if (!Number.isFinite(qty) || qty < 50 || qty > 3000) {
    throw new MockApiError("AMOUNT_OUT_OF_RANGE", "", 400);
  }
  const amountFiat = Math.round(qty * UZS_PER_STAR);
  return {
    quantity: qty,
    amount_crypto: String(qty),
    fiat_currency: "UZS",
    amount_fiat: String(amountFiat),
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

  return undefined as T;
}
