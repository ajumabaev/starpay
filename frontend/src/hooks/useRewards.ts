import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import axios from 'axios';
import apiClient from '@/lib/apiClient';
import { useAuth } from '@/providers/AuthProvider';

export interface RanksData {
    completed_orders_count: number;
    current_percentage: number;
    next_percentage: number;
    claimable_self_stars: number;
}

export interface FriendItem {
    id: number;
    telegram_id: string;
    username?: string;
    first_name?: string;
    completed_orders: number;
    claimable_stars: number;
    activeness_level: number;
}

export interface ReferrerItem {
    id: number;
    telegram_id: string;
    username?: string;
    first_name?: string;
    claimable_stars: number;
    completed_orders: number;
    max_orders: number;
}

export interface ReferralData {
    referral_code: string;
    bot_username: string;
    referrer_max_pct: number;
    claimable_invited_stars: number;
    referred_by?: ReferrerItem;
    summary: {
        percentage: number;
        level: string;
        active_friends_count: number;
        days_since_last_newbie?: number;
    };
    friends: FriendItem[];
}

export interface RankCategoryItem {
    id: number;
    telegram_id: string;
    score: number;
}

export interface LeaderboardsData {
    buyers: RankCategoryItem[];
    referrers: RankCategoryItem[];
    earners: RankCategoryItem[];
    weekly: RankCategoryItem[];
    me: unknown;
}

export interface ClaimPayload {
    types: string[];
    invited_ids?: number[];
    username: string;
}

export interface ClaimResponse {
    total_claimed: number;
    claimed: Record<string, number>;
    payout_order_id: number | null;
    error: string | null;
}

// Ensure prefetching uses the exact same fetch function references if desired,
// but usually Query clients map directly by URL via anonymous fetchers.
const USE_MOCK = import.meta.env.VITE_USE_MOCK === 'true';

export async function fetchRanks(): Promise<RanksData> {
    if (USE_MOCK) return { completed_orders_count: 5, current_percentage: 3.0, next_percentage: 4.0, claimable_self_stars: 45 };
    const res = await apiClient.get<RanksData>('/api/v1/users/ranks/');
    return res.data;
}

export async function fetchReferral(): Promise<ReferralData> {
    if (USE_MOCK) return {
        referral_code: 'MOCK123',
        bot_username: 'premiumbot',
        referrer_max_pct: 10.0,
        claimable_invited_stars: 25,
        summary: {
            percentage: 5.5,
            level: 'GOLD',
            active_friends_count: 2,
            days_since_last_newbie: 12,
        },
        referred_by: {
            id: 99,
            telegram_id: '@some_referrer',
            first_name: 'BigBoss',
            claimable_stars: 75,
            completed_orders: 2,
            max_orders: 8
        },
        friends: [
            {
                id: 1,
                telegram_id: '@john_doe',
                username: 'John Doe',
                first_name: 'John',
                completed_orders: 3,
                claimable_stars: 75,
                activeness_level: 2
            },
            {
                id: 2,
                telegram_id: '@alice_smith',
                username: 'Alice Smith',
                first_name: 'Alice',
                completed_orders: 1,
                claimable_stars: 25,
                activeness_level: 0
            },
            {
                id: 3,
                telegram_id: '@bob_wilson',
                username: 'Bob Wilson',
                first_name: 'Bob',
                completed_orders: 5,
                claimable_stars: 125,
                activeness_level: 3
            },
            {
                id: 4,
                telegram_id: '@charlie_brown',
                username: 'Charlie Brown',
                first_name: 'Charlie',
                completed_orders: 0,
                claimable_stars: 0,
                activeness_level: 0
            },
            {
                id: 5,
                telegram_id: '@diana_prince',
                username: 'Diana Prince',
                first_name: 'Diana',
                completed_orders: 2,
                claimable_stars: 50,
                activeness_level: 1
            }
        ]
    };
    const res = await apiClient.get<ReferralData>('/api/v1/users/referral/');
    return res.data;
}

export async function fetchRankings(): Promise<LeaderboardsData> {
    if (USE_MOCK) return { buyers: [], referrers: [], earners: [], weekly: [], me: {} };
    const res = await apiClient.get<LeaderboardsData>('/api/v1/users/rankings/');
    return res.data;
}

export function useRanks() {
    const { user } = useAuth();
    return useQuery({
        queryKey: ['ranks'],
        queryFn: fetchRanks,
        staleTime: 60_000,
        enabled: !!user,
    });
}

export function useReferral() {
    const { user } = useAuth();
    return useQuery({
        queryKey: ['referral'],
        queryFn: fetchReferral,
        staleTime: 60_000,
        enabled: !!user,
    });
}

export function useRankings() {
    return useQuery({
        queryKey: ['rankings'],
        queryFn: fetchRankings,
        staleTime: 60_000,
    });
}

function parseClaimError(error: unknown): string {
    if (axios.isAxiosError(error)) {
        const status = error.response?.status;
        const data = error.response?.data as Record<string, unknown> | string | undefined;

        if (typeof data === 'object' && data !== null) {
            const errorValue = data.error ?? data.detail ?? data.message;
            if (typeof errorValue === 'string') return errorValue;
            if (typeof errorValue === 'object') return JSON.stringify(errorValue);
        }

        if (status && status >= 500) {
            return '';
        }

        if (typeof data === 'string') {
            try {
                const parsed = JSON.parse(data);
                if (parsed && typeof parsed === 'object') {
                    const errorValue = parsed.error ?? parsed.detail ?? parsed.message;
                    if (typeof errorValue === 'string') return errorValue;
                }
            } catch {
                // Ignore JSON parse failure and fall back to raw string.
            }
            return '';
        }

        return error.message || '';
    }
    if (error instanceof Error) return error.message;
    return 'Claim failed.';
}

export function useClaimRewards() {
    const queryClient = useQueryClient();
    return useMutation({
        mutationFn: async (payload: ClaimPayload) => {
            try {
                const res = await apiClient.post<ClaimResponse>('/api/v1/users/rewards/claim/', payload);
                if (res.data.error) {
                    throw new Error(res.data.error);
                }
                return res.data;
            } catch (error: unknown) {
                throw new Error(parseClaimError(error));
            }
        },
        onSuccess: () => {
            // Invalidate orders to refresh the list in real-time
            queryClient.invalidateQueries({ queryKey: ['orders'] });
        },
    });
}
