import type { PublicConfig } from "@/components/auth-provider";

const DEFAULT_SALE_FEE_PERCENT = 1;
const DEFAULT_SALE_FEE_MIN_STARS = 1;

export type NftSaleFeeBreakdown = {
  gross: number;
  fee: number;
  net: number;
};

export function nftSaleFeePercent(
  config?: Pick<PublicConfig, "nft_sale_fee_percent"> | null,
): number {
  const raw = Number(config?.nft_sale_fee_percent ?? DEFAULT_SALE_FEE_PERCENT);
  return Number.isFinite(raw) && raw >= 0 ? raw : DEFAULT_SALE_FEE_PERCENT;
}

export function nftSaleFeeMinStars(
  config?: Pick<PublicConfig, "nft_sale_fee_min_stars"> | null,
): number {
  const raw = Number(config?.nft_sale_fee_min_stars ?? DEFAULT_SALE_FEE_MIN_STARS);
  return Number.isFinite(raw) && raw >= 0 ? Math.trunc(raw) : DEFAULT_SALE_FEE_MIN_STARS;
}

/** Mirror backend compute_nft_sale_fee_stars (ceil %, min floor, cap at gross). */
export function computeNftSaleFeeBreakdown(
  priceStars: number,
  config?: Pick<PublicConfig, "nft_sale_fee_percent" | "nft_sale_fee_min_stars"> | null,
): NftSaleFeeBreakdown {
  const gross = Math.max(0, Math.trunc(priceStars));
  if (gross <= 0) return { gross: 0, fee: 0, net: 0 };

  const percent = nftSaleFeePercent(config);
  const minFee = nftSaleFeeMinStars(config);

  if (percent <= 0 && minFee <= 0) {
    return { gross, fee: 0, net: gross };
  }

  const pctFee = Math.ceil((gross * percent) / 100);
  const fee = Math.min(gross, Math.max(minFee, pctFee));
  return { gross, fee, net: gross - fee };
}
