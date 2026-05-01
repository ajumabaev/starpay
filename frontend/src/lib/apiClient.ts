import axios from 'axios';

// ?? (not ||) so an empty string from the Docker ARG is preserved as-is,
// enabling same-origin relative requests behind nginx. Falls back to
// localhost only in dev when the var is entirely absent (undefined).
export const BASE_URL = import.meta.env.VITE_API_URL ?? 'http://localhost:8000';
export const API_PREFIX = '/api/v1';

// Smart health check function for use in interceptors
let lastHealthCheckTime = 0;
let lastHealthResult = true;
const HEALTH_CHECK_COOLDOWN_MS = 3000; // Don't check more than once per 3 seconds

export async function checkBackendHealth(): Promise<boolean> {
    const now = Date.now();
    if (now - lastHealthCheckTime < HEALTH_CHECK_COOLDOWN_MS) {
        return lastHealthResult;
    }

    try {
        lastHealthCheckTime = now;
        const response = await fetch(`${BASE_URL}${API_PREFIX}/health`, {
            method: 'GET',
            signal: AbortSignal.timeout(5000),
        });
        lastHealthResult = response.ok;
        return lastHealthResult;
    } catch {
        lastHealthResult = false;
        lastHealthCheckTime = now;
        return false;
    }
}

// Event dispatcher for maintenance mode
export function triggerMaintenance() {
    window.dispatchEvent(new CustomEvent('backend-unhealthy'));
}

const apiClient = axios.create({
    baseURL: BASE_URL,
    withCredentials: true,
    headers: {
        'Content-Type': 'application/json',
    },
});

// Attach Telegram initData only for tg-login
apiClient.interceptors.request.use((config) => {
    if (config.url?.includes(`${API_PREFIX}/users/tg-login/`)) {
        const tg = (window as any).Telegram?.WebApp;
        if (tg?.initData) {
            config.headers['X-Telegram-Init-Data'] = tg.initData;
        }
    } else {
        delete config.headers['X-Telegram-Init-Data'];
    }

    return config;
});

let isRefreshing = false;
let failedQueue: Array<{
    resolve: (value?: unknown) => void;
    reject: (reason?: any) => void;
}> = [];

const processQueue = (error: any) => {
    failedQueue.forEach((prom) => {
        if (error) {
            prom.reject(error);
        } else {
            prom.resolve();
        }
    });
    failedQueue = [];
};

// Global error interceptor with smart health checking
apiClient.interceptors.response.use(
    (response) => response,
    async (error) => {
        const originalRequest = error.config;

        // Perform health check on ANY error (respecting 3s cooldown)
        const isHealthy = await checkBackendHealth();
        if (!isHealthy) {
            triggerMaintenance();
            return Promise.reject(error);
        }

        // If 401, intercept and refresh token via httpOnly cookie
        if (error.response?.status === 401 && !originalRequest._retry) {
            // Avoid retrying the refresh endpoint itself
            if (originalRequest.url?.includes(`${API_PREFIX}/users/refresh/`)) {
                window.dispatchEvent(new CustomEvent('auth-expired'));
                return Promise.reject(error);
            }

            if (isRefreshing) {
                return new Promise((resolve, reject) => {
                    failedQueue.push({ resolve, reject });
                })
                    .then(() => apiClient(originalRequest))
                    .catch((err) => Promise.reject(err));
            }

            originalRequest._retry = true;
            isRefreshing = true;

            try {
                // Refresh token is sent automatically via httpOnly cookie
                const { data } = await axios.post(
                    `${BASE_URL}${API_PREFIX}/users/refresh/`,
                    {},
                    { withCredentials: true },
                );

                if (data.success) {
                    processQueue(null);
                    return apiClient(originalRequest);
                } else {
                    throw new Error('Failed to refresh token');
                }
            } catch (err) {
                processQueue(err);
                window.dispatchEvent(new CustomEvent('auth-expired'));
                return Promise.reject(err);
            } finally {
                isRefreshing = false;
            }
        }

        return Promise.reject(error);
    }
);

export default apiClient;
