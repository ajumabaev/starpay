import { createContext, useContext, useEffect, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { useNotificationSocket } from "@/hooks/useNotificationSocket";
import { fetchOrders } from "@/hooks/useOrders";
import { fetchStarsConfig } from "@/hooks/useStarsConfig";
import { fetchTonConfig } from "@/hooks/useTonConfig";
import {
  /* fetchRanks, */ fetchReferral /* fetchRankings */,
} from "@/hooks/useRewards";
import { useAuth } from "@/providers/AuthProvider";
import { LoadingScreen } from "@/components/ui/LoadingScreen";

interface GlobalAppContextValue {
  ready: boolean;
}

const GlobalAppContext = createContext<GlobalAppContextValue>({ ready: false });
export function useGlobalApp() {
  return useContext(GlobalAppContext);
}

export function GlobalAppProvider({ children }: { children: React.ReactNode }) {
  const { user, isLoading, telegramState } = useAuth();
  const [socketReady, setSocketReady] = useState(false);
  const [dataReady, setDataReady] = useState(false);
  const queryClient = useQueryClient();

  // Subscribe to notification socket and track readiness
  const { status: socketStatus } = useNotificationSocket(!!user && !isLoading);
  useEffect(() => {
    setSocketReady(socketStatus === "connected");
  }, [socketStatus]);

  // Prefetch data and track readiness
  useEffect(() => {
    let cancelled = false;
    const canPrefetch = user && !isLoading;

    if (canPrefetch && !isLoading) {
      Promise.allSettled([
        queryClient.prefetchQuery({
          queryKey: ["orders"],
          queryFn: fetchOrders,
        }),
        queryClient.prefetchQuery({
          queryKey: ["starsConfig"],
          queryFn: fetchStarsConfig,
        }),
        queryClient.prefetchQuery({
          queryKey: ["tonConfig"],
          queryFn: fetchTonConfig,
        }),
        // queryClient.prefetchQuery({ queryKey: ['ranks'], queryFn: fetchRanks }),
        queryClient.prefetchQuery({
          queryKey: ["referral"],
          queryFn: fetchReferral,
        }),
        // queryClient.prefetchQuery({ queryKey: ['rankings'], queryFn: fetchRankings }),
      ]).then(() => {
        if (!cancelled) setDataReady(true);
      });
    } else if (!isLoading && !user) {
      // Not logged in and no token saved
      setDataReady(true);
    }
    return () => {
      cancelled = true;
    };
  }, [queryClient, user, isLoading]);

  const ready =
    (!!user && !isLoading && socketReady && dataReady) ||
    telegramState === "denied";

  return (
    <GlobalAppContext.Provider value={{ ready }}>
      {ready ? children : <LoadingScreen />}
    </GlobalAppContext.Provider>
  );
}
