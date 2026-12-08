/** UI-only redeem until POST /promo-codes/redeem exists on the backend. */

export type PromocodeRedeemOutcome = "not_found";

const REDEEM_DELAY_MS = 400;

export async function redeemPromocodeClient(_code: string): Promise<PromocodeRedeemOutcome> {
  await new Promise<void>((resolve) => {
    window.setTimeout(resolve, REDEEM_DELAY_MS);
  });
  return "not_found";
}