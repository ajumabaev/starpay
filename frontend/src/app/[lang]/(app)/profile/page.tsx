"use client";

import { PageContainer } from "@/components/layout/page-section";
import { ProfileNavPanels } from "@/components/profile/profile-nav-panels";
import { ProfileSignOutButton } from "@/components/profile/profile-sign-out-button";
import { ProfileUserCard } from "@/components/profile/profile-user-card";
import { usePageOnboardingReady } from "@/lib/hooks/use-page-onboarding-ready";

export default function ProfilePage() {
  usePageOnboardingReady("/profile", true);

  return (
    <PageContainer className="flex flex-col gap-2 pb-4">
      <ProfileUserCard />
      <ProfileNavPanels />
      <div className="mt-4">
        <ProfileSignOutButton />
      </div>
    </PageContainer>
  );
}
