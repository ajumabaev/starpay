import { cn } from '@/lib/utils';
import { useCountdown } from '@/hooks/useCountdown';

interface CountdownBadgeProps {
    expiresAtTimestamp: number;
    size?: 'sm' | 'lg';
    className?: string;
}

export function CountdownBadge({
    expiresAtTimestamp,
    size = 'sm',
    className,
}: CountdownBadgeProps) {
    const { display, state } = useCountdown(expiresAtTimestamp);

    if (!display || display === '0:00:00') return;

    return (
        <div
            className={cn(
                'flex items-center justify-center rounded-full border-2 font-medium transition-all duration-300',
                size === 'sm'
                    ? 'w-16 h-8 text-[11px] border-accent bg-[#F9A42F1A] text-accent'
                    : 'w-24 h-10 text-sm font-bold border-accent bg-[#F9A42F1A] text-accent',
                state === 'critical' && 'countdown-critical',
                state === 'warning' && 'countdown-warning',
                className
            )}
        >
            {display}
        </div>
    );
}
