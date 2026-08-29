"use client";

import { PageContainer } from "@/components/layout/page-section";
import { ProfileNavPanels } from "@/components/profile/profile-nav-panels";
import { ProfileUserCard } from "@/components/profile/profile-user-card";
import { usePageOnboardingReady } from "@/lib/hooks/use-page-onboarding-ready";

export default function ProfilePage() {
  usePageOnboardingReady("/profile", true);

  return (
    <PageContainer className="flex flex-col gap-2">
      <ProfileUserCard />
      <ProfileNavPanels />
    </PageContainer>
  );
}
