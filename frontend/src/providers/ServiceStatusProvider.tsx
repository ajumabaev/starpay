import { createContext, useContext, useEffect, useRef, useState, type ReactNode } from 'react';
import { useTranslation } from 'react-i18next';
import { useServiceHealth } from '@/hooks/useServiceHealth';
import { LoadingScreen } from '@/components/ui/LoadingScreen';

const ServiceStatusContext = createContext({ isReady: false, checkHealth: async () => false });

export function useServiceStatusContext() {
    return useContext(ServiceStatusContext);
}

interface ServiceStatusProviderProps {
    children: ReactNode;
    enabled?: boolean;
}

/**
 * Wraps the client app with REST-based health checks to /api/v1/health.
 *
 * - checking     → initial health check in progress (spinner shown in AppInner)
 * - healthy      → backend is responsive, render children
 * - unhealthy    → backend is down, show maintenance overlay
 *
 * On any API error, the health check function can be called to verify backend status.
 * Background health checks (from API errors) trigger maintenance without spinner.
 * Pass enabled=false to bypass entirely (mock / dev mode).
 */
export function ServiceStatusProvider({ children, enabled = true }: ServiceStatusProviderProps) {
    const { t } = useTranslation();
    const { isHealthy, isChecking, checkHealth } = useServiceHealth(enabled);
    const [showMaintenance, setShowMaintenance] = useState(false);
    const reloadedRef = useRef(false);

    // Update maintenance state based on initial health status
    useEffect(() => {
        if (!enabled) return;
        if (!isHealthy && !isChecking) {
            setShowMaintenance(true);
        } else {
            setShowMaintenance(false);
        }
    }, [isHealthy, isChecking, enabled]);

    // Listen for backend health changes from API errors
    useEffect(() => {
        if (!enabled) return;

        const handleBackendUnhealthy = () => {
            setShowMaintenance(true);
        };

        window.addEventListener('backend-unhealthy', handleBackendUnhealthy);
        return () => window.removeEventListener('backend-unhealthy', handleBackendUnhealthy);
    }, [enabled]);

    // On recovery from maintenance, reload the page for a fresh start
    useEffect(() => {
        if (!enabled) return;
        if (isHealthy && reloadedRef.current) {
            window.location.reload();
        }
        if (showMaintenance) {
            reloadedRef.current = true;
        }
    }, [isHealthy, showMaintenance, enabled]);

    return (
        <ServiceStatusContext.Provider value={{ isReady: isHealthy, checkHealth }}>
            {enabled && showMaintenance && (
                <LoadingScreen
                    title={t('maintenance.title')}
                    message={t('maintenance.waiting')}
                />
            )}
            {(!enabled || !showMaintenance) && children}
        </ServiceStatusContext.Provider>
    );
}
