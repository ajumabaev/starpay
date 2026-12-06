"use client";

import { HomeLeaderboardCard } from "@/components/home/home-leaderboard-card";
import { PageContainer } from "@/components/layout/page-section";

export default function RatingPage() {
  return (
    <PageContainer maxWidth="buy-form" className="flex flex-col gap-3 lg:gap-4">
      <HomeLeaderboardCard />
    </PageContainer>
  );
}
