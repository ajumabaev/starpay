import { useQuery } from '@tanstack/react-query';
import apiClient from '@/lib/apiClient';
import { MOCK_PACKAGES, MOCK_STARS_CONFIG } from '@/lib/mockData';

const USE_MOCK = import.meta.env.VITE_USE_MOCK === 'true';

export interface Package {
    id: number;
    amount: number;
    price: number;
}

export interface StarsConfig {
    min_stars: number;
    max_stars: number;
    price_per_star: number;
    packages: Package[];
}

export async function fetchStarsConfig(): Promise<StarsConfig> {
    if (USE_MOCK) {
        return {
            ...MOCK_STARS_CONFIG,
            packages: MOCK_PACKAGES,
        };
    }
    const res = await apiClient.get<StarsConfig>('/api/v1/shop/stars/config/');
    return res.data;
}

export function useStarsConfig() {
    return useQuery({
        queryKey: ['starsConfig'],
        queryFn: fetchStarsConfig,
        staleTime: 5 * 60_000, // cache 5 minutes
        retry: 5, // max 5 requests for products
    });
}
