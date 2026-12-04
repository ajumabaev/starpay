import { buildLlmsFullTxt } from "@/lib/llms";
import { getLandingServerData } from "@/lib/landing-server-data";

/** Prices are live (public API, cached 10 min per fetch), so this cannot be prerendered. */
export const dynamic = "force-dynamic";

export async function GET() {
  const data = await getLandingServerData("en");
  return new Response(buildLlmsFullTxt(data), {
    headers: {
      "Content-Type": "text/plain; charset=utf-8",
      "Cache-Control": "public, max-age=600, stale-while-revalidate=3600",
    },
  });
}
