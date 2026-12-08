import type { NextConfig } from "next";

// Inside docker compose the source tree is bind-mounted from the host, and on macOS file
// events do not reliably cross that mount, so the dev server has to poll for changes.
// docker-compose.yml sets this variable; a native `pnpm dev` leaves it unset (no polling).
// 0 or anything that is not a positive number turns polling off; values below 100 ms are
// raised to 100 so that a typo cannot make the dev server spin.
const requestedPollMs = Number(process.env.FRONTEND_WATCH_POLL_MS) || 0;
const watchPollMs = requestedPollMs > 0 ? Math.max(requestedPollMs, 100) : 0;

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
