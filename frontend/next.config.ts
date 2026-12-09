import type { NextConfig } from "next";

// Inside docker compose the source tree is bind-mounted from the host, and on macOS file
// events do not reliably cross that mount, so the dev server has to poll for changes.
// docker-compose.yml sets this variable; a native `pnpm dev` leaves it unset (no polling).
// 0 or anything that is not a positive number turns polling off; values below 100 ms are
// raised to 100 so that a typo cannot make the dev server spin.
const requestedPollMs = Number(process.env.FRONTEND_WATCH_POLL_MS) || 0;
const watchPollMs = requestedPollMs > 0 ? Math.max(requestedPollMs, 100) : 0;

// Where the backend is, seen from this server (server-only; never sent to browsers).
// lib/backend.ts uses the same variable and default for Server Components. Rewrites are
// read when the dev server starts or the app is built, so a production build bakes it in.
const backendUrl = (process.env.BACKEND_INTERNAL_URL?.trim() || "http://localhost:8000").replace(/\/+$/, "");

// Hostnames, besides localhost, that may use the dev server: the HTTPS tunnel used to test
// push on a real phone (README, the real-phone test steps), e.g. "*.trycloudflare.com".
// Comma-separated; empty by default, so only localhost is allowed.
const allowedDevOrigins = (process.env.FRONTEND_ALLOWED_DEV_ORIGINS ?? "")
  .split(",")
  .map((host) => host.trim())
  .filter(Boolean);

const nextConfig: NextConfig = {
  cacheComponents: true,
  partialPrefetching: true,
  ...(allowedDevOrigins.length > 0 ? { allowedDevOrigins } : {}),
  // The end-to-end tests run their own dev server in a separate directory, so they do not
  // collide with a `pnpm dev` already running in this project (playwright.config.ts).
  ...(process.env.NEXT_DIST_DIR ? { distDir: process.env.NEXT_DIST_DIR } : {}),
  ...(watchPollMs > 0 ? { watchOptions: { pollIntervalMs: watchPollMs } } : {}),
  // Client Components call same-origin /api/v1/...; this forwards them to the backend, so the
  // browser needs no CORS and never learns the internal address.
  async rewrites() {
    return [{ source: "/api/v1/:path*", destination: `${backendUrl}/api/v1/:path*` }];
  },
  // The service worker (public/sw.js) must never be cached, or phones keep an old one; it
  // only ever loads its own scripts. docs/adr/007-alerts-and-push.md ("PWA").
  async headers() {
    return [
      {
        source: "/sw.js",
        headers: [
          { key: "Content-Type", value: "application/javascript; charset=utf-8" },
          { key: "Cache-Control", value: "no-cache, no-store, must-revalidate" },
          { key: "Content-Security-Policy", value: "default-src 'self'; script-src 'self'" },
        ],
      },
      {
        source: "/manifest.json",
        headers: [
          { key: "Content-Type", value: "application/manifest+json; charset=utf-8" },
          { key: "Cache-Control", value: "no-cache" },
        ],
      },
    ];
  },
  turbopack: {
    rules: {
      "*.css": {
        loaders: ["@tailwindcss/turbopack"],
        as: "*.css",
      },
    },
  },
};

export default nextConfig;
