/**
 * "This server can be reached." components/AutoRefresh.tsx asks this before it refreshes an
 * open page: a refresh that cannot reach the server makes Next.js fall back to a full page
 * load, which replaces the warning page with the browser's offline error page. Tiny and
 * static, so checking costs nothing; the check itself asks with `cache: "no-store"`.
 * A service worker (Phase 6) must never answer this from its cache.
 */
export function GET() {
  return new Response(null, { status: 204, headers: { "cache-control": "no-store" } });
}
