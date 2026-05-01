import { cn } from '@/lib/utils';
import { useTranslation } from 'react-i18next';
import type { Order } from '@/hooks/useOrders';

interface StatusBadgeProps {
    status: Order['status'];
    className?: string;
}

export function StatusBadge({ status, className }: StatusBadgeProps) {
    const { t } = useTranslation();
    
    const STATUS_CONFIG: Record<
        Order['status'],
        { label: string; className: string }
    > = {
        pending: { label: t('statuses.pending'), className: 'bg-[#0A0D14] text-accent border-accent' },
        paid: { label: t('statuses.paid'), className: 'bg-[#083117] text-success border-success' },
        processing: { label: t('statuses.processing'), className: 'bg-[#0A0D14] text-accent border-accent' },
        completed: { label: t('statuses.completed'), className: 'bg-[#083117] text-success border-success' },
        cancelled: { label: t('statuses.cancelled'), className: 'bg-[#3A2821] text-error border-error' },
        expired: { label: t('statuses.expired'), className: 'bg-[#3A2821] text-error border-error' },
        failed: { label: t('statuses.failed'), className: 'bg-[#3A2821] text-error border-error' },
    };

    const config = STATUS_CONFIG[status] ?? {
        label: status,
        className: 'bg-secondary text-on-secondary border-[#FFFFFF0D]',
    };

    return (
        <div
            className={cn(
                'flex rounded-full justify-center items-center py-2 px-4.5 text-[11px] font-medium border',
                config.className,
                className
            )}
        >
            {config.label}
        </div>
    );
}
