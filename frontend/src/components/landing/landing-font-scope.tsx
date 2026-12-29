import type { ReactNode } from "react";

import { landingInter } from "@/lib/landing-font";

/** Applies Inter only on marketing / legal / offer surfaces, not Mini App shop. */
export function LandingFontScope({ children }: { children: ReactNode }) {
  return <div className={landingInter.variable}>{children}</div>;
}
