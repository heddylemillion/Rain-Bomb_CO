/**
 * The API client for Server Components. It calls the backend directly at
 * BACKEND_INTERNAL_URL (server-only; docker compose sets http://backend:8000). Browsers never
 * see that address: Client Components call same-origin /api/v1/..., which next.config.ts
 * rewrites to the same backend.
 *
 * Responses are never cached: a warning page must show the newest score and its stale
 * flag (iron rule 3). See docs/adr/006-frontend-data-and-map.md.
 */

import "server-only";

import { type ApiClient, createApiClient } from "@/lib/api";

/** Same default as next.config.ts: the backend started with `uv run uvicorn` on this machine. */
const DEFAULT_BACKEND_INTERNAL_URL = "http://localhost:8000";

/** Give up on a backend that does not answer, and show the "unavailable" state instead. */
const REQUEST_TIMEOUT_MS = 8_000;

export function backendInternalUrl(): string {
  return process.env.BACKEND_INTERNAL_URL?.trim() || DEFAULT_BACKEND_INTERNAL_URL;
}

export function serverApi(): ApiClient {
  return createApiClient({
    baseUrl: backendInternalUrl(),
    init: { cache: "no-store" },
    // A fresh timeout per request; one shared signal would expire for every later call.
    fetch: (input, init) => fetch(input, { ...init, signal: AbortSignal.timeout(REQUEST_TIMEOUT_MS) }),
  });
}
