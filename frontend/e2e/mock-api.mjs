// A stand-in for the backend's public API, for the end-to-end tests: plain Node http, no
// database, no backend, no internet. It serves the typed fixtures in e2e/fixtures.mts
// (Node strips their types) and a blank map style.
//
//   node e2e/mock-api.mjs            # port 3101, or MOCK_API_PORT
//
// Only the GET endpoints the pages use are implemented, with the backend's 404 texts.
// Anything under /hang/ never answers (a basemap tile server that hangs); any other unknown
// path is a 404 (a tile server that has no tiles).

import { createServer } from "node:http";

import {
  AREA_COLLECTION,
  AREA_DETAILS,
  BLANK_STYLE,
  FAILING_AREA_ID,
  RISK_DETAILS,
  RISK_HISTORY,
  RISK_LATEST,
} from "./fixtures.mts";

const port = Number(process.env.MOCK_API_PORT) || 3101;

function send(response, status, body) {
  response.writeHead(status, {
    "content-type": "application/json",
    "cache-control": "no-store",
    // The browser fetches the map style from this origin.
    "access-control-allow-origin": "*",
  });
  response.end(JSON.stringify(body));
}

function route(method, path) {
  if (method !== "GET") return [405, { detail: "Method Not Allowed" }];
  if (path === "/health") return [200, { status: "ok" }];
  if (path === "/map-style.json") return [200, BLANK_STYLE];
  if (path === "/api/v1/areas") return [200, AREA_COLLECTION];
  if (path === "/api/v1/risk/latest") return [200, RISK_LATEST];

  const match = path.match(/^\/api\/v1\/(areas|risk)\/(\d+)(\/history)?$/);
  if (!match) return [404, { detail: "Not Found" }];
  const [, kind, rawId, history] = match;
  const id = Number(rawId);
  if (id === FAILING_AREA_ID) return [503, { detail: "database unavailable" }];
  if (!AREA_DETAILS[id]) return [404, { detail: `area ${id} not found` }];
  if (kind === "areas") return history ? [404, { detail: "Not Found" }] : [200, AREA_DETAILS[id]];
  if (history) return [200, RISK_HISTORY[id]];
  return RISK_DETAILS[id] ? [200, RISK_DETAILS[id]] : [404, { detail: `area ${id} has no risk score yet` }];
}

createServer((request, response) => {
  const { pathname } = new URL(request.url ?? "/", "http://localhost");
  if (pathname.startsWith("/hang/")) return; // the browser gives up when the page closes
  const [status, body] = route(request.method, pathname);
  send(response, status, body);
}).listen(port, "127.0.0.1", () => {
  console.log(`mock API on http://localhost:${port}`);
});
