import { useEffect, useState } from 'react';
import { API_PREFIX, BASE_URL } from '@/lib/apiClient';

export type HealthState = 'checking' | 'healthy' | 'unhealthy';

interface UseServiceHealthResult {
    state: HealthState;
    isHealthy: boolean;
    isChecking: boolean;
    retryCount: number;
    checkHealth: () => Promise<boolean>;
}

const HEALTH_URL = `${BASE_URL}${API_PREFIX}/health`;
const MAX_RETRIES = 5;
const RETRY_DELAY_MS = 1000;

/**
 * Check backend health using REST API (GET /api/v1/health).
 * On mount: checks health with up to 5 retries.
 * Returns isHealthy state and a manual checkHealth function for on-demand checks.
 *
 * States:
 *   checking  → initial health check in progress
 *   healthy   → backend is responsive
 *   unhealthy → backend is down or not responding after retries
 */
export function useServiceHealth(enabled = true): UseServiceHealthResult {
    const [state, setState] = useState<HealthState>('checking');
    const [retryCount, setRetryCount] = useState(0);

    // Manual health check (for on-demand, background checks)
    const checkHealth = async (): Promise<boolean> => {
        try {
            const response = await fetch(HEALTH_URL, {
                method: 'GET',
                signal: AbortSignal.timeout(5000), // 5 second timeout
            });
            return response.ok;
        } catch {
            return false;
        }
    };

    // Initial health check with retries on component mount
    useEffect(() => {
        if (!enabled) {
            setState('healthy');
            return;
        }

        let isMounted = true;
        let currentRetry = 0;

        async function performInitialCheck() {
            while (currentRetry < MAX_RETRIES && isMounted) {
                try {
                    const response = await fetch(HEALTH_URL, {
                        method: 'GET',
                        signal: AbortSignal.timeout(5000),
                    });

                    if (response.ok) {
                        if (isMounted) {
                            setState('healthy');
                            setRetryCount(currentRetry);
                        }
                        return;
                    }
                } catch {
                    // Connection error, network error, or timeout
                }

                currentRetry++;
                if (isMounted) {
                    setRetryCount(currentRetry);
                }

                // Wait before retrying
                if (currentRetry < MAX_RETRIES) {
                    await new Promise((resolve) => setTimeout(resolve, RETRY_DELAY_MS));
                }
            }

            // Failed after all retries
            if (isMounted) {
                setState('unhealthy');
            }
        }

        performInitialCheck();

        return () => {
            isMounted = false;
        };
    }, [enabled]);

    return {
        state,
        isHealthy: state === 'healthy',
        isChecking: state === 'checking',
        retryCount,
        checkHealth,
    };
}
