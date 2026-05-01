import { useEffect, useRef, useState } from 'react';
import { showToast } from '@/store/toastStore';
import { useQueryClient } from '@tanstack/react-query';
import { API_PREFIX, BASE_URL } from '@/lib/apiClient';
import i18n from '@/i18n/config';

const USE_MOCK = import.meta.env.VITE_USE_MOCK === 'true';
const INITIAL_RECONNECT_DELAY_MS = 3000;
const MAX_RECONNECT_DELAY_MS = 30000; // Cap at 30 seconds
const MAX_RETRIES = 10; // Increased from 5 to 10 for server restart scenarios

import type { Order } from '@/hooks/useOrders';

interface NotifyMessage {
  type: string;
  order_id?: number;
  status?: string;
  message?: string;
  dispatch?: string;
  order?: Order;
  silent?: boolean;
}

export type SocketStatus = 'connecting' | 'connected' | 'error';

/**
 * Health check for backend availability
 */
async function checkBackendHealth(): Promise<boolean> {
  try {
    const response = await fetch(`${BASE_URL}${API_PREFIX}/health`, {
      method: 'GET',
      signal: AbortSignal.timeout(5000),
    });
    return response.ok;
  } catch {
    return false;
  }
}

/**
 * Refresh the access token using the httpOnly refresh cookie
 */
async function refreshAccessToken(): Promise<boolean> {
  try {
    const response = await fetch(`${BASE_URL}${API_PREFIX}/users/refresh/`, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
      },
      credentials: 'include',
      signal: AbortSignal.timeout(5000),
      body: '{}',
    });

    if (!response.ok) {
      return false;
    }

    const data = await response.json();
    return !!data.success;
  } catch {
    return false;
  }
}

/**
 * Recover from WebSocket connection failure by checking health and refreshing token if needed.
 * Tracks retry attempts and calls maintenance if health checks or token refresh exceed max retries.
 */
async function attemptRecovery(
  healthCheckRetries: { count: number; max: number },
  tokenRefreshRetries: { count: number; max: number },
  maintenanceMode: { current: boolean }
): Promise<void> {
  // Step 1: Check if backend is healthy
  const isHealthy = await checkBackendHealth();
  if (!isHealthy) {
    healthCheckRetries.count++;

    // If health checks exceed max retries, trigger maintenance mode
    if (healthCheckRetries.count >= healthCheckRetries.max) {
      maintenanceMode.current = true;
      window.dispatchEvent(new CustomEvent('backend-unhealthy'));
      window.dispatchEvent(new CustomEvent('trigger-maintenance'));
      return;
    }

    // Backend is down but still have retries left, just exit recovery
    window.dispatchEvent(new CustomEvent('backend-unhealthy'));
    return;
  }

  // Reset health check counter on success
  healthCheckRetries.count = 0;

  // Step 2: Try to refresh the token
  const refreshSuccess = await refreshAccessToken();
  if (!refreshSuccess) {
    tokenRefreshRetries.count++;

    // If token refresh exceeds max retries, trigger maintenance mode
    if (tokenRefreshRetries.count >= tokenRefreshRetries.max) {
      maintenanceMode.current = true;
      window.dispatchEvent(new CustomEvent('trigger-maintenance'));
      return;
    }
  } else {
    // Reset refresh counter on success
    tokenRefreshRetries.count = 0;
  }
}

/**
 * Connects to the backend WebSocket at ws[s]://host/ws/notify/
 * and listens for notification events.
 * Uses exponential backoff for reconnection on server restarts.
 * 
 * @param enabled If false, the socket will not connect and status will be 'connected'.
 * @returns The current connection status.
 */
export function useNotificationSocket(enabled: boolean = true) {
  const queryClient = useQueryClient();
  const wsRef = useRef<WebSocket | null>(null);
  const reconnectTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const retryCount = useRef(0);
  const shouldCloseRef = useRef(false);

  // Track retry attempts for health checks and token refresh
  const healthCheckRetries = useRef({ count: 0, max: 3 });
  const tokenRefreshRetries = useRef({ count: 0, max: 3 });
  const maintenanceMode = useRef(false);

  // If disabled, we consider it 'connected' (ready) so as not to block UI
  const [status, setStatus] = useState<SocketStatus>(
    (USE_MOCK || !enabled) ? 'connected' : 'connecting'
  );

  useEffect(() => {
    if (USE_MOCK || !enabled) {
      setStatus('connected');
      return;
    }

    shouldCloseRef.current = false;

    function scheduleReconnect() {
      // Do not attempt reconnection if maintenance mode is active
      if (maintenanceMode.current) {
        setStatus('error');
        return;
      }

      if (retryCount.current < MAX_RETRIES) {
        retryCount.current++;
        // Exponential backoff: initial 3s, cap at 30s
        const delayMs = Math.min(
          INITIAL_RECONNECT_DELAY_MS * Math.pow(1.5, retryCount.current - 1),
          MAX_RECONNECT_DELAY_MS
        );
        reconnectTimer.current = setTimeout(connect, delayMs);
      } else {
        setStatus('error');
      }
    }

    async function connect() {
      // Clear any pending reconnect attempts
      if (reconnectTimer.current) {
        clearTimeout(reconnectTimer.current);
        reconnectTimer.current = null;
      }

      // Obtain a one-time WS ticket via authenticated endpoint (cookie-based)
      // Use BASE_URL from apiClient (?? preserves empty string for same-origin)
      const baseUrl = BASE_URL.replace(/\/+$/, ''); // strip trailing slashes

      let ticketParam = '';
      try {
        const ticketRes = await fetch(`${baseUrl}${API_PREFIX}/users/ws-ticket/`, {
          credentials: 'include',
          signal: AbortSignal.timeout(5000),
        });
        if (ticketRes.ok) {
          const ticketData = await ticketRes.json();
          if (ticketData.ticket) {
            ticketParam = `?ticket=${ticketData.ticket}`;
          }
        }
      } catch {
        // If ticket fetch fails, still try connecting without it
      }

      const url = baseUrl.replace(/^http/, 'ws') + '/ws/notify/' + ticketParam;

      try {
        const ws = new WebSocket(url);
        wsRef.current = ws;

        // Singleton management if needed at window level, but fixed
        if (typeof window !== 'undefined') {
          (window as any).__NOTIFY_WS_SINGLETON = { ws };
        }

        ws.onopen = () => {
          if (shouldCloseRef.current) {
            ws.close();
            return;
          }
          setStatus('connected');
          retryCount.current = 0;
        };

        ws.onmessage = (event) => {
          if (shouldCloseRef.current) return;
          try {
            const data: NotifyMessage & { toast_type?: import('@/store/toastStore').ToastType } = JSON.parse(event.data);
            if (data.type === 'order_status') {
              const toastType: import('@/store/toastStore').ToastType = data.toast_type || (
                data.status === 'completed' ? 'success'
                  : data.status === 'failed' || data.status === 'cancelled' ? 'error'
                    : 'info'
              );
              showToast(data.message || i18n.t('orders.orderStatusUpdate', { id: data.order_id, status: i18n.t(`statuses.${data.status}`) }), toastType, 5000);
              if (data.order) {
                queryClient.setQueryData(['order', data.order_id], data.order);
                queryClient.setQueryData<Order[]>(['orders'], (old) => {
                  if (!old) return old;
                  return old.map(o => o.id === data.order_id ? data.order! : o);
                });
              } else if (data.order_id) {
                queryClient.invalidateQueries({ queryKey: ['orders'] });
                queryClient.invalidateQueries({ queryKey: ['order', data.order_id] });
              }
            } else if (data.type === 'new_order') {
              const toastType: import('@/store/toastStore').ToastType = data.toast_type || 'success';
              showToast(data.message || i18n.t('pages.stars.orderCreated'), toastType, 5000);
              if (data.order) {
                queryClient.setQueryData(['order', data.order_id], data.order);
                queryClient.setQueryData<Order[]>(['orders'], (old) => {
                  if (!old) return old;
                  if (old.find(o => o.id === data.order_id)) return old; // avoid duplicate
                  return [data.order!, ...old];
                });
              } else {
                queryClient.invalidateQueries({ queryKey: ['orders'] });
              }
            } else if (data.type === 'order_duplicate') {
              const toastType: import('@/store/toastStore').ToastType = data.toast_type || 'info';
              showToast(data.message || i18n.t('orders.pendingOrderExists'), toastType, 5000);
            } else if (data.dispatch === 'rewards_updated') {
              queryClient.invalidateQueries({ queryKey: ['ranks'] });
              queryClient.invalidateQueries({ queryKey: ['referral'] });
              queryClient.invalidateQueries({ queryKey: ['rankings'] });
              if (data.message && !data.silent) {
                showToast(data.message, 'success');
              }
            }
          } catch { }
        };

        ws.onclose = () => {
          wsRef.current = null;
          if (typeof window !== 'undefined' && (window as any).__NOTIFY_WS_SINGLETON?.ws === ws) {
            (window as any).__NOTIFY_WS_SINGLETON.ws = null;
          }
          if (shouldCloseRef.current) return;

          // Attempt recovery (health check + token refresh) before scheduling reconnect
          attemptRecovery(healthCheckRetries.current, tokenRefreshRetries.current, maintenanceMode).finally(() => {
            scheduleReconnect();
          });
        };

        ws.onerror = () => {
          ws.close();
        };
      } catch (e) {
        // Attempt recovery (health check + token refresh) before scheduling reconnect
        attemptRecovery(healthCheckRetries.current, tokenRefreshRetries.current, maintenanceMode).finally(() => {
          scheduleReconnect();
        });
      }
    }

    connect();

    return () => {
      shouldCloseRef.current = true;
      if (reconnectTimer.current) clearTimeout(reconnectTimer.current);

      if (wsRef.current && wsRef.current.readyState === WebSocket.OPEN) {
        wsRef.current.close();
      }
      wsRef.current = null;
    };
  }, [queryClient, enabled]);

  return { status };
}
