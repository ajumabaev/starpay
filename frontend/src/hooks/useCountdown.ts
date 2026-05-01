import { useEffect, useRef, useState } from 'react';
import { formatTime } from '@/lib/utils';

type CountdownState = 'normal' | 'warning' | 'critical' | 'expired';

interface UseCountdownResult {
    display: string;         // formatted H:MM:SS
    remaining: number;       // seconds remaining
    state: CountdownState;
}

/**
 * Countdown hook that calculates countdown from expires_at timestamp.
 * @param expiresAtTimestamp - Unix timestamp (seconds) of order expiration
 */
export function useCountdown(
    expiresAtTimestamp: number
): UseCountdownResult {
    const [remaining, setRemaining] = useState(() => {
        const now = Math.floor(Date.now() / 1000);
        return Math.max(0, expiresAtTimestamp - now);
    });

    const intervalRef = useRef<ReturnType<typeof setInterval> | null>(null);

    useEffect(() => {
        if (remaining <= 0) return;

        intervalRef.current = setInterval(() => {
            const now = Math.floor(Date.now() / 1000);
            const next = Math.max(0, expiresAtTimestamp - now);
            setRemaining(next);
            if (next <= 0 && intervalRef.current) {
                clearInterval(intervalRef.current);
            }
        }, 1000);

        return () => {
            if (intervalRef.current) clearInterval(intervalRef.current);
        };
    }, [expiresAtTimestamp]);

    const state: CountdownState =
        remaining <= 0 ? 'expired' :
            remaining <= 300 ? 'critical' :
                remaining <= 900 ? 'warning' : 'normal';

    return {
        display: formatTime(remaining),
        remaining,
        state,
    };
}
