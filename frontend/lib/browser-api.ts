/**
 * The API client for Client Components (push, alerts). It calls /api/v1/... on the app's own
 * origin, which next.config.ts forwards to the backend, so the browser needs no CORS and
 * never learns the backend's address (docs/adr/006-frontend-data-and-map.md). The server
 * side has its own client in lib/backend.ts.
 */

import { type ApiClient, createApiClient } from "@/lib/api";

/** Give up on a request that hangs (weak signal), so the page can say so and retry. */
const REQUEST_TIMEOUT_MS = 10_000;

let client: ApiClient | null = null;

export function browserApi(): ApiClient {
  client ??= createApiClient({
    baseUrl: window.location.origin,
    // Alerts and push state must never come from the browser's HTTP cache.
    init: { cache: "no-store" },
    fetch: (input, init) =>
      fetch(input, { ...init, signal: init?.signal ?? AbortSignal.timeout(REQUEST_TIMEOUT_MS) }),
  });
  return client;
}
