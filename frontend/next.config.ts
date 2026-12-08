import type { NextConfig } from "next";

// Inside docker compose the source tree is bind-mounted from the host, and on macOS file
// events do not reliably cross that mount, so the dev server has to poll for changes.
// docker-compose.yml sets this variable; a native `pnpm dev` leaves it unset (no polling).
const watchPollMs = Number(process.env.FRONTEND_WATCH_POLL_MS) || 0;

const nextConfig: NextConfig = {
  cacheComponents: true,
  partialPrefetching: true,
  ...(watchPollMs > 0 ? { watchOptions: { pollIntervalMs: watchPollMs } } : {}),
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
