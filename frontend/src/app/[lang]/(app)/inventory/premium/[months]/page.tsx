"use client";

import { useParams } from "next/navigation";

import {
  InventoryPremiumWithdrawForm,
  parseInventoryPremiumMonthsParam,
} from "@/components/inventory/inventory-premium-withdraw-form";

export default function InventoryPremiumWithdrawPage() {
  const params = useParams<{ months: string }>();
  const months = parseInventoryPremiumMonthsParam(params?.months) ?? 0;
  return <InventoryPremiumWithdrawForm months={months} />;
}