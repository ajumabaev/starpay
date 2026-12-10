"use client";

import { useParams } from "next/navigation";

import { GiveawayDetailPage } from "@/components/tasks/giveaway-detail-page";

export default function GiveawayDetailRoutePage() {
  const params = useParams();
  const id = typeof params?.id === "string" ? params.id : "";
  return <GiveawayDetailPage giveawayId={id} />;
}