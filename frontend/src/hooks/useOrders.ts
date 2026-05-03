import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import apiClient from '@/lib/apiClient';
import { showToast } from '@/store/toastStore';
import { MOCK_ORDERS } from '@/lib/mockData';
import { useAuth } from '@/providers/AuthProvider';
import i18n from '@/i18n/config';

const USE_MOCK = import.meta.env.VITE_USE_MOCK === 'true';

export interface OrderLine {
    recipient: string;
    quantity: number;
    price: number;
    product_type?: 'star' | 'ton';
}

export interface Order {
    id: number;
    status: 'pending' | 'paid' | 'processing' | 'completed' | 'cancelled' | 'expired' | 'failed';
    created_at: string;
    created_at_fmt: string;
    expires_at: string | null;
    expires_at_fmt: string | null;
    line: OrderLine;
    payment_amount: number;
    payment_card_number?: string;
    payment_card_holder?: string;
    total?: number;
}

async function fetchOrders(): Promise<Order[]> {
    if (USE_MOCK) return MOCK_ORDERS as Order[];
    const res = await apiClient.get<Order[]>('/api/v1/orders/');
    return res.data;
}

/** List of all orders for the authenticated user */
export function useOrders() {
    const { user } = useAuth();

    const query = useQuery({
        queryKey: ['orders'],
        queryFn: fetchOrders,
        staleTime: 60_000, // cache for 1 minute
        enabled: !!user,
    });

    return query;
}

/** Single order by ID */
export function useOrder(id: number) {
    const { user } = useAuth();
    const queryClient = useQueryClient();

    return useQuery({
        queryKey: ['order', id],
        queryFn: async () => {
            if (USE_MOCK) return MOCK_ORDERS.find((o) => o.id === id) as Order;
            const res = await apiClient.get<Order>(`/api/v1/orders/${id}/`);
            return res.data;
        },
        staleTime: 30_000,
        enabled: !!id && !!user,
        initialData: () => {
            return queryClient
                .getQueryData<Order[]>(['orders'])
                ?.find((o) => o.id === id);
        },
    });
}

interface CreateOrderPayload {
    recipient: string;
    quantity: number;
    category?: 'stars';
    product_type?: 'star' | 'ton';
    product_id?: number;
}

/** Create a new order */
export function useCreateOrder() {
    const queryClient = useQueryClient();
    return useMutation({
        mutationFn: async (payload: CreateOrderPayload) => {
            if (USE_MOCK) {
                const { MOCK_ORDER_CREATED } = await import('@/lib/mockData');
                return MOCK_ORDER_CREATED as Order;
            }
            const res = await apiClient.post<Order | { detail?: string }>('/api/v1/orders/create/', {
                recipient: payload.recipient,
                quantity: payload.quantity,
                ...(payload.product_type ? { product_type: payload.product_type } : {}),
                ...(payload.product_id ? { product_id: payload.product_id } : {}),
            });
            return res.data;
        },
        onSuccess: (data) => {
            if (!data || !(data as Order).id) {
                showToast(i18n.t('orders.failedToCreate'), 'error');
                return;
            }
            const order = data as Order;
            queryClient.setQueryData(['order', order.id], order);
            queryClient.setQueryData<Order[]>(['orders'], (old) => {
                if (!old) return undefined;
                if (old.find((o) => o.id === order.id)) return old;
                return [order, ...old];
            });
            // Invalidate orders query to ensure fresh data when component mounts
            // This fixes the issue where stale cache isn't properly refreshed after page switches
            queryClient.invalidateQueries({ queryKey: ['orders'] });
        },
    });
}

/** Cancel an order */
export function useCancelOrder() {
    const queryClient = useQueryClient();
    return useMutation({
        mutationFn: async (orderId: number) => {
            if (USE_MOCK) return { success: true };
            const res = await apiClient.post(`/api/v1/orders/${orderId}/cancel/`);
            return res.data;
        },
        onSuccess: (data) => {
            queryClient.setQueryData(['order', data.id], data);
            queryClient.setQueryData<Order[]>(['orders'], (old) => {
                if (!old) return old;
                return old.map((o) => o.id === data.id ? data : o);
            });
            // Invalidate to ensure fresh data if component remounts
            queryClient.invalidateQueries({ queryKey: ['orders'] });
        },
    });
}

// Re-export fetchOrders for prefetching in GlobalAppProvider
export { fetchOrders };
