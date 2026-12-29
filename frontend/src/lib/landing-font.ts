import { Inter } from "next/font/google";

/** Landing / browser marketing — Cyrillic + Latin (Poppins has no cyrillic subset). */
export const landingInter = Inter({
  subsets: ["latin", "cyrillic"],
  weight: ["400", "500", "600", "700", "800"],
  variable: "--font-landing",
  display: "swap",
});
