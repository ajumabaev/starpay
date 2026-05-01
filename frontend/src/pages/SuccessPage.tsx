import { useEffect } from 'react';
import { useLocation, useNavigate } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import { Check } from 'lucide-react';
import { Header } from '@/components/layout/Header';
import { AppLayout } from '@/components/layout/AppLayout';
import { BottomNavbar } from '@/components/layout/BottomNavbar';
import { CountdownBadge } from '@/components/shared/CountdownBadge';
import { formatNumber } from '@/lib/utils';
import type { Order } from '@/hooks/useOrders';

export function SuccessPage() {
    const { t } = useTranslation();
    const location = useLocation();
    const navigate = useNavigate();
    const order: Order | undefined = (location.state as any)?.order;

    // Validate access: redirect if no order or invalid state
    useEffect(() => {
        if (!order) {
            navigate('/orders', { replace: true });
        }
    }, [order, navigate]);

    // If no valid order, don't render anything (will redirect)
    if (!order) {
        return null;
    }

    const expiresAtUnix = order.expires_at ? Math.floor(new Date(order.expires_at).getTime() / 1000) : 0;

    const formattedDate = new Date(order.created_at).toLocaleString('ru-RU', {
        day: '2-digit',
        month: 'long',
        year: 'numeric',
        hour: '2-digit',
        minute: '2-digit',
    });

    return (
        <AppLayout
            subNav={
                order && (
                    <BottomNavbar
                        onClick={() => navigate(`/orders/${order.id}/payment`)}
                    >
                        {t('pages.success.payButton')}
                    </BottomNavbar>
                )
            }
        >
            <Header title={t('pages.success.title')} rightUrl="/stars" rightIcon="x" />
            <main className="pb-24">
                <div className="space-y-4.5 py-5">
                    {/* Check icon + countdown */}
                    <div className="flex flex-col items-center justify-center py-6 gap-4.5 text-center">
                        <div className="bg-secondary p-6 rounded-full">
                            <Check className="w-12 h-12 text-success" />
                        </div>
                        <p className="text-on-primary font-medium text-base">{t('pages.success.orderPlaced')}</p>

                        <div className="flex flex-col items-center gap-2">
                            <CountdownBadge expiresAtTimestamp={expiresAtUnix} size="lg" />
                            <span className="text-[10px] text-on-secondary uppercase tracking-wider">{t('pages.success.timeToPay')}</span>
                        </div>
                    </div>

                    {/* Order details card */}
                    {order && (
                        <div className="flex flex-col py-5.5 gap-4.5 bg-secondary px-3.5 -mx-3.5">
                            <Row label={t('pages.success.orderId')} value={`№${order.id}`} />
                            <Divider />
                            <Row label={t('pages.success.registrationDate')} value={formattedDate} />
                            <Divider />
                            <Row label={t('pages.success.starAmount')} value={`${order.line.quantity} ${t('common.stars')}`} />
                            <Divider />
                            <Row label={t('pages.success.total')} value={`${formatNumber(order.payment_amount)} ${t('common.uzs')}`} />
                        </div>
                    )}
                </div>
            </main>
        </AppLayout >
    );
}

function Row({ label, value }: { label: string; value: string }) {
    return (
        <div className="flex justify-between py-1 px-1.5">
            <span className="text-[11px] text-on-secondary">{label}</span>
            <h2 className="text-xs text-on-primary font-medium">{value}</h2>
        </div>
    );
}

function Divider() {
    return <hr className="h-0 border-t border-[#7A7A7A33]" />;
}
