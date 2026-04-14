import { useEffect } from 'react';
import { useParams, useNavigate } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import { Copy } from 'lucide-react';
import { Header } from '@/components/layout/Header';
import { AppLayout } from '@/components/layout/AppLayout';
import { BottomNavbar } from '@/components/layout/BottomNavbar';
import { PaymentCard } from '@/components/shared/PaymentCard';
// ...existing code...
import { useOrder } from '@/hooks/useOrders';
import { showToast } from '@/store/toastStore';
import { copyToClipboard, formatNumber } from '@/lib/utils';

export function PaymentPage() {
    const { t } = useTranslation();
    const { id } = useParams<{ id: string }>();
    const navigate = useNavigate();
    const orderId = parseInt(id ?? '0');
    const { data: order, isLoading } = useOrder(orderId);

    // Validate access: redirect if order not found, is loading, or status is not pending
    useEffect(() => {
        if (!isLoading && (!order || order.status !== 'pending')) {
            navigate('/orders', { replace: true });
        }
    }, [order, isLoading, navigate]);

    // SSE: redirect if order status changes from pending
    useEffect(() => {
        const handleStatusChange = (e: Event) => {
            const detail = (e as CustomEvent).detail;
            if (detail && String(detail.order_id) === String(orderId)) {
                if (detail.status !== 'pending') navigate('/orders');
            }
        };
        window.addEventListener('order-updated', handleStatusChange);
        window.addEventListener('order-completed', handleStatusChange);
        return () => {
            window.removeEventListener('order-updated', handleStatusChange);
            window.removeEventListener('order-completed', handleStatusChange);
        };
    }, [orderId, navigate]);

    const handleCopyAmount = async () => {
        if (!order?.payment_amount) return;
        const ok = await copyToClipboard(String(order.payment_amount));
        showToast(ok ? t('pages.payment.amountCopied') : t('pages.payment.copyFailed'), ok ? 'success' : 'error');
    };

    const handleCopyCard = async () => {
        if (!order?.payment_card_number) return;
        const ok = await copyToClipboard(order.payment_card_number);
        showToast(ok ? t('pages.payment.cardNumberCopied') : t('pages.payment.copyFailed'), ok ? 'success' : 'error');
    };

    // If validation fails, return null (will redirect)
    if (!isLoading && (!order || order.status !== 'pending')) {
        return null;
    }

    return (
        <AppLayout
            subNav={
                <BottomNavbar
                    onClick={handleCopyCard}
                    disabled={isLoading || !order}
                >
                    {t('pages.payment.copyButton')}
                </BottomNavbar>
            }
        >
            <Header title={t('pages.payment.title')} rightUrl="/orders" rightIcon="x" />
            <main className="pb-24">
                {isLoading || !order ? null : (
                    <div className="space-y-4.5 pb-5">
                        {/* Amount header */}
                        <div className="flex flex-col gap-3 pt-12 pb-9">
                            <span className="text-sm text-gray-400 text-center font-medium">{t('pages.payment.amount')}</span>
                            <div className="flex items-center justify-center gap-2.5">
                                <h2 className="text-[32px] text-on-primary text-center font-medium">
                                    {formatNumber(order.payment_amount)} {t('common.uzs')}
                                </h2>
                                <button
                                    onClick={handleCopyAmount}
                                    className="text-gray-400 hover:text-white transition-colors p-1"
                                    title={t('pages.payment.copyTooltip')}
                                >
                                    <Copy className="w-6 h-6 text-gray-400" strokeWidth={2} />
                                </button>
                            </div>
                        </div>

                        {/* Payment Card */}
                        <PaymentCard
                            number={order.payment_card_number ?? '•••• •••• •••• ••••'}
                            holderName={order.payment_card_holder ?? ''}
                        />

                        {/* Caution banner */}
                        <div className="flex justify-center items-center pt-7 pb-3">
                            <div className="flex justify-center items-center bg-[#180707] border border-error box-border rounded-full px-9 py-6">
                                <span className="text-base text-center text-error">{t('pages.payment.warning')}</span>
                            </div>
                        </div>
                    </div>
                )}
            </main>
        </AppLayout>
    );
}
