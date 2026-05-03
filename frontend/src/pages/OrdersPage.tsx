import { Header } from "@/components/layout/Header";
import { AppLayout } from "@/components/layout/AppLayout";
import { StatusBadge } from "@/components/shared/StatusBadge";
import { CountdownBadge } from "@/components/shared/CountdownBadge";
import { useOrders, useCancelOrder, type Order } from "@/hooks/useOrders";
import { useConfirmStore } from "@/store/confirmStore";
import { showToast } from "@/store/toastStore";
import { useTranslation } from "react-i18next";
import { Package } from "lucide-react";
import { Link } from "react-router-dom";
import { formatNumber } from "@/lib/utils";

function OrderItem({ order, t }: { order: Order; t: any }) {
  const cancelOrder = useCancelOrder();
  const { ask } = useConfirmStore();

  const handleCancel = async () => {
    const confirmed = await ask({
      title: t("pages.orders.cancelTitle"),
      message: t("pages.orders.cancelConfirm"),
    });
    if (!confirmed) return;
    try {
      await cancelOrder.mutateAsync(order.id);
    } catch (error: any) {
      const detail = error?.response?.data?.detail;
      showToast(detail || t("pages.orders.cancelError"), "error");
    }
  };

  const expiresAtUnix = order.expires_at
    ? Math.floor(new Date(order.expires_at).getTime() / 1000)
    : 0;

  const { i18n } = useTranslation();
  const currentLang = i18n.language || "en";
  const localeMap: Record<string, string> = {
    uz: "uz-UZ",
    ru: "ru-RU",
    en: "en-US",
  };
  const locale = localeMap[currentLang] || currentLang;

  const formattedDate = new Date(order.created_at).toLocaleString(locale, {
    day: "2-digit",
    month: "long",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });

  const formattedPrice =
    order.payment_amount != null
      ? formatNumber(order.payment_amount) + " UZS"
      : "—";

  const handleCopy = (text: string) => {
    navigator.clipboard.writeText(text);
    showToast(t("pages.exchange.addressCopied"), "success");
  };

  return (
    <div className="order-item px-1.5 bg-secondary">
      <div className="flex flex-col gap-3 pt-3 pb-4.5 px-3.5">
        {/* Header row */}
        <div className="flex justify-between py-1">
          <h2 className="text-sm font-medium flex items-center">№{order.id}</h2>
          <div className="flex items-center gap-2">
            {order.status === "pending" ? (
              <>
                <CountdownBadge expiresAtTimestamp={expiresAtUnix} size="sm" />
                <div className="flex gap-2">
                  <button
                    type="button"
                    onClick={handleCancel}
                    className="flex border-box border border-[#FFFFFF0D] bg-[#FFFFFF0D] rounded-full justify-center items-center py-2 px-4.5 text-white text-[11px] font-medium"
                  >
                    {t("pages.orders.cancel")}
                  </button>
                  <Link
                    to={`/orders/${order.id}/payment`}
                    className="flex bg-accent rounded-full justify-center items-center py-2 px-4.5 text-black text-[11px] font-medium"
                  >
                    {t("pages.orders.pay")}
                  </Link>
                </div>
              </>
            ) : (
              <StatusBadge status={order.status} />
            )}
          </div>
        </div>

        {/* Details */}
        <div className="flex flex-col gap-2 py-0.5">
          <div className="flex justify-between">
            <span className="text-on-secondary text-[11px]">
              {t("pages.orders.registrationDate")}
            </span>
            <h2 className="text-xs text-on-primary font-medium">
              {formattedDate}
            </h2>
          </div>
          <div className="flex justify-between">
            <span className="text-on-secondary text-[11px]">
              {t("pages.orders.recipient")}
            </span>
            {order.line?.recipient ? (
              order.line.product_type === "ton" ? (
                <button
                  type="button"
                  onClick={() => handleCopy(order.line.recipient)}
                  className="text-xs text-accent font-medium focus:outline-none"
                >
                  {order.line.recipient.length > 10
                    ? `${order.line.recipient.slice(0, 4)}...${order.line.recipient.slice(-4)}`
                    : order.line.recipient}
                </button>
              ) : (
                <a
                  href={`https://t.me/${order.line.recipient}`}
                  target="_blank"
                  rel="noreferrer"
                  className="text-xs text-accent font-medium"
                >
                  {order.line.recipient}
                </a>
              )
            ) : (
              <span className="text-xs text-on-primary font-medium">—</span>
            )}
          </div>
          <div className="flex justify-between">
            <span className="text-on-secondary text-[11px]">
              {t("pages.orders.quantity")}
            </span>
            <h2 className="text-xs text-on-primary font-medium">
              {order.line?.quantity != null
                ? formatNumber(order.line.quantity)
                : "—"}{" "}
              {order.line?.product_type === "ton" ? "TON" : t("common.stars")}
            </h2>
          </div>
          <div className="flex justify-between">
            <span className="text-on-secondary text-[11px]">
              {t("pages.orders.amount")}
            </span>
            <h2 className="text-xs text-on-primary font-medium">
              {formattedPrice}
            </h2>
          </div>
        </div>
      </div>
    </div>
  );
}

interface OrdersPageProps {
  activeOnly?: boolean;
  completedOnly?: boolean;
  cancelledOnly?: boolean;
}

export function OrdersPage({
  activeOnly,
  completedOnly,
  cancelledOnly,
}: OrdersPageProps) {
  const { t } = useTranslation();
  const { data: orders = [], isLoading } = useOrders();

  const filteredOrders = orders.filter((order) => {
    if (activeOnly)
      return ["pending", "paid", "processing"].includes(order.status);
    if (completedOnly) return order.status === "completed";
    if (cancelledOnly)
      return ["cancelled", "expired", "failed"].includes(order.status);
    return true;
  });

  const TABS = [
    { name: t("pages.orders.all"), url: "/orders" },
    { name: t("pages.orders.completed"), url: "/orders/completed" },
    { name: t("pages.orders.cancelled"), url: "/orders/cancelled" },
  ];

  const activeTab = activeOnly
    ? t("pages.orders.active")
    : completedOnly
      ? t("pages.orders.completed")
      : cancelledOnly
        ? t("pages.orders.cancelled")
        : t("pages.orders.all");

  return (
    <AppLayout hideNav={true}>
      <Header
        title={t("pages.orders.title")}
        backUrl="/profile"
        tabs={TABS}
        activeTab={activeTab}
      />
      <main className="pb-24">
        <div className="space-y-2.5 py-3.5 flex flex-col -mx-3.5">
          {isLoading ? null : filteredOrders.length === 0 ? (
            <div className="flex flex-col items-center justify-center py-10 gap-3 text-center min-h-[50vh]">
              <div className="bg-secondary p-6 rounded-full">
                <Package className="w-12 h-12 text-on-secondary" />
              </div>
              <p className="text-on-primary font-medium">
                {t("pages.orders.noOrders")}
              </p>
            </div>
          ) : (
            filteredOrders.map((order) => (
              <OrderItem key={order.id} order={order} t={t} />
            ))
          )}
        </div>
      </main>
    </AppLayout>
  );
}
