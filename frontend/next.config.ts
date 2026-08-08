import type { NextConfig } from "next";

function devAllowedOrigins(): string[] | undefined {
  const raw = process.env.NEXT_PUBLIC_SITE_URL || process.env.PUBLIC_ORIGIN || "";
  if (!raw) return undefined;
  try {
    return [new URL(raw).hostname];
  } catch {
    return undefined;
  }
}

const designMode = process.env.NEXT_PUBLIC_DESIGN_MODE === "1";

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
    ];
  },
};

export default nextConfig;
