import { useQuery } from '@tanstack/react-query';
import apiClient from '@/lib/apiClient';

const USE_MOCK = import.meta.env.VITE_USE_MOCK === 'true';

export interface TonConfig {
    min_ton: number;
    max_ton: number;
    price_per_ton: number;
}

export async function fetchTonConfig(): Promise<TonConfig> {
    if (USE_MOCK) {
        return {
            min_ton: 0.1,
            max_ton: 100.0,
            price_per_ton: 60000,
        };
    }
    const res = await apiClient.get<TonConfig>('/api/v1/shop/ton/config/');
    return res.data;
}

export function useTonConfig() {
    return useQuery({
        queryKey: ['tonConfig'],
        queryFn: fetchTonConfig,
        staleTime: 5 * 60_000, // cache 5 minutes
        retry: 5, // max 5 requests for products
    });
}
