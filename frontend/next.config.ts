import type { NextConfig } from "next";

function devAllowedOrigins(): string[] {
  // Next 16 blocks cross-origin HMR by default — opening http://127.0.0.1 while
  // the server advertises "localhost" (or the reverse) kills the websocket.
  const hosts = new Set(["127.0.0.1", "localhost"]);
  for (const raw of [process.env.NEXT_PUBLIC_SITE_URL, process.env.PUBLIC_ORIGIN]) {
    if (!raw) continue;
    try {
      hosts.add(new URL(raw).hostname);
    } catch {
      // ignore invalid origins
    }
  }
  return [...hosts];
}

const mediaCdnHost = (process.env.NEXT_PUBLIC_MEDIA_CDN_HOST || "")
  .trim()
  .replace(/^https?:\/\//, "")
  .split("/")[0];

const devImageHosts = ["127.0.0.1", "localhost"] as const;

const designMode = process.env.NEXT_PUBLIC_DESIGN_MODE === "1";

// Canonical / hreflang / sitemap / JSON-LD all derive from this value at build time.
// A non-https or localhost origin in a production build silently ships wrong SEO URLs.
if (process.env.NEXT_PHASE === "phase-production-build" && !process.env.CI) {
  const siteUrl = process.env.NEXT_PUBLIC_SITE_URL ?? "";
  if (!/^https:\/\/(?!localhost|127\.0\.0\.1)/.test(siteUrl)) {
    console.warn(
      `[seo] NEXT_PUBLIC_SITE_URL="${siteUrl}" is not a public https origin — canonical, sitemap and JSON-LD URLs will be wrong in production.`,
    );
  }
}

const nextConfig: NextConfig = {
  output: "standalone",
  // Isolate caches: `npm run dev:ui` must not poison `up:dev` (shared ./frontend volume).
  distDir: designMode ? ".next-design" : ".next",
  allowedDevOrigins: devAllowedOrigins(),
  // CI `frontend` job already runs a full `next build` (incl. tsc). Skipping typecheck
  // inside the image build avoids Docker/buildx hangs on "Running TypeScript ...".
  typescript: {
    ignoreBuildErrors: process.env.DOCKER_BUILD === "1",
  },
  // Client router cache — keep navigated segments so Home ↔ Orders feels like an SPA.
  experimental: {
    optimizePackageImports: ["@phosphor-icons/react"],
    staleTimes: {
      dynamic: 60,
      static: 300,
    },
  },
  images: {
    formats: ["image/avif", "image/webp"],
    // 75 stays the default for catalog art. 90 keeps text on wide banners from going soft.
    qualities: [75, 90],
    remotePatterns: [
      ...devImageHosts.flatMap((hostname) => [
        { protocol: "http" as const, hostname, pathname: "/media/**" },
        { protocol: "http" as const, hostname, port: "8000", pathname: "/media/**" },
        { protocol: "http" as const, hostname, port: "3000", pathname: "/media/**" },
      ]),
      ...(mediaCdnHost
        ? [
            { protocol: "https" as const, hostname: mediaCdnHost, pathname: "/**" },
            { protocol: "http" as const, hostname: mediaCdnHost, pathname: "/**" },
          ]
        : []),
    ],
  },
  async headers() {
    // Static marketing art never changes under the same filename's lifetime in practice;
    // a day of browser cache + a week of stale-while-revalidate keeps repeat LCP fast.
    const cache = "public, max-age=86400, stale-while-revalidate=604800";
    return [
      { source: "/landing/:path*", headers: [{ key: "Cache-Control", value: cache }] },
      { source: "/offer/:path*", headers: [{ key: "Cache-Control", value: cache }] },
      { source: "/og/:path*", headers: [{ key: "Cache-Control", value: cache }] },
      { source: "/images/:path*", headers: [{ key: "Cache-Control", value: cache }] },
    ];
  },
  async rewrites() {
    // Dev convenience when opening frontend:3000 directly (Caddy still preferred via PUBLIC_ORIGIN).
    const internal = process.env.API_INTERNAL_URL || "http://backend:8000/api";
    const backendOrigin = internal.replace(/\/api\/?$/, "");
    return [
      {
        source: "/api/:path*",
        destination: `${internal}/:path*`,
      },
      {
        source: "/media/:path*",
        destination: `${backendOrigin}/media/:path*`,
      },
      ...(mediaCdnHost
        ? [
            {
              source: "/cdn-media/:path*",
              destination: `https://${mediaCdnHost}/:path*`,
            },
          ]
        : []),
    ];
  },
};

export default nextConfig;
