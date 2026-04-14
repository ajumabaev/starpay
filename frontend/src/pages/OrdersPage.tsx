import { Header } from '@/components/layout/Header';
import { AppLayout } from '@/components/layout/AppLayout';
import { StatusBadge } from '@/components/shared/StatusBadge';
import { CountdownBadge } from '@/components/shared/CountdownBadge';
import { useOrders, useCancelOrder, type Order } from '@/hooks/useOrders';
import { useConfirmStore } from '@/store/confirmStore';
import { showToast } from '@/store/toastStore';
import { useTranslation } from 'react-i18next';
import { Package } from 'lucide-react';
import { Link } from 'react-router-dom';
import { formatNumber } from '@/lib/utils';

function OrderItem({ order, t }: { order: Order; t: any }) {
    const cancelOrder = useCancelOrder();
    const { ask } = useConfirmStore();

    const handleCancel = async () => {
        const confirmed = await ask({ title: t('pages.orders.cancelTitle'), message: t('pages.orders.cancelConfirm') });
        if (!confirmed) return;
        try {
            await cancelOrder.mutateAsync(order.id);
        } catch (error: any) {
            const detail = error?.response?.data?.detail;
            showToast(detail || t('pages.orders.cancelError'), 'error');
        }
    };

    const expiresAtUnix = order.expires_at ? Math.floor(new Date(order.expires_at).getTime() / 1000) : 0;

    const formattedDate = new Date(order.created_at).toLocaleString('ru-RU', {
        day: '2-digit',
        month: 'long',
        year: 'numeric',
        hour: '2-digit',
        minute: '2-digit',
    });

    const formattedPrice = order.payment_amount != null ? formatNumber(order.payment_amount) + ' UZS' : '—';

    return (
        <div className="order-item px-1.5 bg-secondary">
            <div className="flex flex-col gap-3 pt-3 pb-4.5 px-3.5">
                {/* Header row */}
                <div className="flex justify-between py-1">
                    <h2 className="text-sm font-medium flex items-center">
                        №{order.id}
                    </h2>
                    <div className="flex items-center gap-2">
                        {order.status === 'pending' ? (
                            <>
                                <CountdownBadge 
                                    expiresAtTimestamp={expiresAtUnix} 
                                    size="sm"
                                />
                                <div className="flex gap-2">
                                    <button
                                        type="button"
                                        onClick={handleCancel}
                                        className="flex border-box border border-[#FFFFFF0D] bg-[#FFFFFF0D] rounded-full justify-center items-center py-2 px-4.5 text-white text-[11px] font-medium"
                                    >
                                        {t('pages.orders.cancel')}
                                    </button>
                                    <Link
                                        to={`/orders/${order.id}/payment`}
                                        className="flex bg-accent rounded-full justify-center items-center py-2 px-4.5 text-black text-[11px] font-medium"
                                    >
                                        {t('pages.orders.pay')}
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
                        <span className="text-on-secondary text-[11px]">{t('pages.orders.registrationDate')}</span>
                        <h2 className="text-xs text-on-primary font-medium">{formattedDate}</h2>
                    </div>
                    <div className="flex justify-between">
                        <span className="text-on-secondary text-[11px]">{t('pages.orders.recipient')}</span>
                        {order.line?.recipient ? (
                            <a
                                href={`https://t.me/${order.line.recipient}`}
                                target="_blank"
                                rel="noreferrer"
                                className="text-xs text-accent font-medium"
                            >
                                {order.line.recipient}
                            </a>
                        ) : (
                            <span className="text-xs text-on-primary font-medium">—</span>
                        )}
                    </div>
                    <div className="flex justify-between">
                        <span className="text-on-secondary text-[11px]">{t('pages.orders.quantity')}</span>
                        <h2 className="text-xs text-on-primary font-medium">
                            {order.line?.quantity != null ? formatNumber(order.line.quantity) : '—'} {t('common.stars')}
                        </h2>
                    </div>
                    <div className="flex justify-between">
                        <span className="text-on-secondary text-[11px]">{t('pages.orders.amount')}</span>
                        <h2 className="text-xs text-on-primary font-medium">{formattedPrice}</h2>
                    </div>
                </div>
            </div>
        </div>
    );
}

export function OrdersPage() {
    const { t } = useTranslation();
    const { data: orders = [], isLoading } = useOrders();

    const TABS = [
        { name: t('pages.stars.title'), url: '/stars' },
        { name: t('pages.orders.tabName'), url: '/orders' },
    ];

    return (
        <AppLayout>
            <Header tabs={TABS} activeTab={t('pages.orders.tabName')} />
            <main className="pb-24">
                <div className="space-y-2.5 py-3.5 flex flex-col -mx-3.5">
                    {isLoading ? null : orders.length === 0 ? (
                        <div className="flex flex-col items-center justify-center py-10 gap-3 text-center min-h-[50vh]">
                            <div className="bg-secondary p-6 rounded-full">
                                <Package className="w-12 h-12 text-on-secondary" />
                            </div>
                            <p className="text-on-primary font-medium">{t('pages.orders.noOrders')}</p>
                        </div>
                    ) : (
                        orders.map((order) => <OrderItem key={order.id} order={order} t={t} />)
                    )}
                </div>
            </main>
        </AppLayout>
    );
}
