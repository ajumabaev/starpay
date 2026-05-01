import { useQuery } from '@tanstack/react-query';
import apiClient from '@/lib/apiClient';

export interface AppConfig {
  // Define the expected config structure here
  [key: string]: any;
}

/**
 * Fetch /config and cache for the session (until tab is closed).
 */
export async function fetchAppConfig(): Promise<AppConfig> {
  const res = await apiClient.get<AppConfig>('/config');
  return res.data;
}

export function useAppConfig() {
  return useQuery({
    queryKey: ['appConfig'],
    queryFn: fetchAppConfig,
    gcTime: 0, // cache for session only (in-memory, not persisted)
    staleTime: Infinity, // never refetch unless manually invalidated
  });
}
