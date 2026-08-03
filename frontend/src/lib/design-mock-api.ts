import type { Asset, Order, OrderPayment, OrdersPage, Quote } from "@/lib/orders";

class MockApiError extends Error {
  constructor(
    public code: string,
    public clientMessage: string,
    public status: number,
  ) {
    super(clientMessage);
  }
}

const UZS_PER_TON = 12_500;
const MOCK_ADDRESS = "UQD2NmD_lH5f5u1Kj3KfGyTvhZSX0Eg6qp2a5IQUKXxOL67t";

const MOCK_ME = {
  id: 1,
  telegram_id: 100001,
  locale: "ru",
  timezone: "Asia/Tashkent",
  preferred_currency: "UZS",
};

const MOCK_CONFIG = {
  maintenance_mode: false,
  ready: true,
  support_url: "https://t.me/bitz_support",
  bot_username: "bitz_bot",
};

const MOCK_ASSETS: Asset[] = [
  {
    symbol: "GRAM",
    name: "Gram",
    decimals: 9,
    icon_url: "",
    min_buy_amount: "1.5",
    max_buy_amount: "500",
  },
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
      holder_name: "BITZ DESIGN",
      last4: "9012",
    },
    ...overrides,
  };
}

function makeOrder(partial: Partial<Order> & Pick<Order, "id" | "status">): Order {
  const amountCrypto = partial.amount_crypto ?? "1";
  const amountFiat = partial.amount_fiat ?? String(Math.round(Number(amountCrypto) * UZS_PER_TON));
  const canPay = partial.status === "pending_payment";
  const number = partial.number ?? nextMockNumber++;
  return {
    id: partial.id,
    number,
    status: partial.status,
    asset: "GRAM",
    amount_crypto: amountCrypto,
    destination_address: partial.destination_address ?? MOCK_ADDRESS,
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

/** In-memory catalog seeded for Orders tabs + detail/success/pay routes. */
function seedOrder(id: string, partial: Partial<Order> & Pick<Order, "status">) {
  const order = makeOrder({ id, ...partial });
  orders.set(id, order);
}

seedOrder("design-pending", {
  number: 391,
  status: "pending_payment",
  amount_crypto: "2.5",
  created_at: iso(-15 * 60_000),
});
seedOrder("design-paid", {
  number: 390,
  status: "paid",
  amount_crypto: "1",
  can_pay: false,
  payment: makePayment("12500"),
  created_at: iso(-2 * 3_600_000),
});
seedOrder("design-completed", {
  number: 389,
  status: "completed",
  amount_crypto: "5",
  can_pay: false,
  payment: makePayment("62500"),
  created_at: iso(-90_000_000),
});
seedOrder("design-cancelled", {
  number: 388,
  status: "cancelled",
  amount_crypto: "0.5",
  can_pay: false,
  payment: null,
  created_at: iso(-172_800_000),
});

// Keep mock sequence above seeded numbers.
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
  const modeCrypto = body.amount_crypto != null && String(body.amount_crypto) !== "";
  let amountCrypto: number;
  let amountFiat: number;
  if (modeCrypto) {
    amountCrypto = Number(body.amount_crypto);
    amountFiat = Math.round(amountCrypto * UZS_PER_TON);
  } else {
    amountFiat = Number(body.amount_fiat);
    amountCrypto = amountFiat / UZS_PER_TON;
  }
  if (!Number.isFinite(amountCrypto) || amountCrypto <= 0 || !Number.isFinite(amountFiat)) {
    throw new MockApiError("INVALID_AMOUNT", "", 400);
  }
  return {
    amount_crypto: amountCrypto.toFixed(9).replace(/\.?0+$/, ""),
    fiat_currency: "UZS",
    amount_fiat: String(Math.round(amountFiat)),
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
  // Only delay cold fetches — cached revisits should feel instant (no skeleton flash).
  // Skip delay when the same path was served recently in this session.
  const g = globalThis as typeof globalThis & { __bitzMockSeen?: Set<string> };
  if (!g.__bitzMockSeen) g.__bitzMockSeen = new Set();
  const method = (init.method || "GET").toUpperCase();
  const seenKey = `${method}:${path.split("?")[0]}`;
  if (!g.__bitzMockSeen.has(seenKey)) {
    g.__bitzMockSeen.add(seenKey);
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
  if (pathname === "/orders/quote" && method === "POST") {
    return buildQuote(body) as T;
  }
  if (pathname === "/orders" && method === "POST") {
    const quote = buildQuote(body);
    // Mirror backend: only one pending_payment order at a time.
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
    const order = makeOrder({
      id,
      status: "pending_payment",
      amount_crypto: quote.amount_crypto,
      amount_fiat: quote.amount_fiat,
      destination_address: String(body.destination_address || MOCK_ADDRESS),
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
  if (pathname === "/sse/ticket" && method === "GET") {
    return { ticket: "design-mock-ticket" } as T;
  }
  if (pathname === "/analytics/events" && method === "POST") {
    return undefined as T;
  }

  throw new MockApiError("NOT_FOUND", `No design mock for ${method} ${pathname}`, 404);
}
