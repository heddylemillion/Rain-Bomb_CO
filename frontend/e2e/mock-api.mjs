// A stand-in for the backend's public API, for the end-to-end tests: plain Node http, no
// database, no backend, no internet. It serves the typed fixtures in e2e/fixtures.mts
// (Node strips their types) and a blank map style.
//
//   node e2e/mock-api.mjs            # port 3101, or MOCK_API_PORT
//
// The GET endpoints the pages use answer with the backend's 404 texts. Alerts in force are
// served only to requests with the ALERTS_HEADER header (see fixtures.mts), so tests that do
// not ask for them see no alert banner. The push endpoints (subscribe, unsubscribe, test,
// VAPID key) and acknowledgements answer like the backend does (docs/API.md), statelessly;
// tests that need to see what was sent record it with Playwright's page.route.
// Anything under /hang/ never answers (a basemap tile server that hangs); any other unknown
// path is a 404 (a tile server that has no tiles).

import { createServer } from "node:http";

import {
  ACTIVE_ALERTS,
  ALERTS_HEADER,
  AREA_COLLECTION,
  AREA_DETAILS,
  BLANK_STYLE,
  E2E_VAPID_PUBLIC_KEY,
  FAILING_AREA_ID,
  NO_ACTIVE_ALERTS,
  NOW,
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

function invalid(field, message) {
  return [422, { detail: [{ loc: ["body", field], msg: message, type: "value_error" }] }];
}

function readArea(path) {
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

/** POST /push/subscribe, checked like the backend does, minus the key cryptography. */
function subscribe(body) {
  if (typeof body?.endpoint !== "string" || !body.endpoint.startsWith("https://")) {
    return invalid("endpoint", "endpoint must be an https URL on an allowed push service");
  }
  if (typeof body.keys?.p256dh !== "string" || typeof body.keys?.auth !== "string") {
    return invalid("keys", "keys.p256dh and keys.auth are required");
  }
  const ids = Array.isArray(body.area_ids) ? body.area_ids : [];
  if (ids.length === 0 || !ids.every((id) => Number.isInteger(id) && AREA_DETAILS[id])) {
    return invalid("area_ids", "unknown or missing area ids");
  }
  return [
    200,
    {
      area_ids: [...new Set(ids)].sort((a, b) => a - b),
      created: true,
      computed_at: NOW,
      is_simulated: false,
    },
  ];
}

function route(method, path, headers, body) {
  if (path === "/health" && method === "GET") return [200, { status: "ok" }];
  if (path === "/map-style.json" && method === "GET") return [200, BLANK_STYLE];

  if (path === "/api/v1/alerts/active") {
    if (method !== "GET") return [405, { detail: "Method Not Allowed" }];
    return [200, headers[ALERTS_HEADER] === "on" ? ACTIVE_ALERTS : NO_ACTIVE_ALERTS];
  }
  const ack = path.match(/^\/api\/v1\/alerts\/(\d+)\/ack$/);
  if (ack) {
    if (method !== "POST") return [405, { detail: "Method Not Allowed" }];
    const id = Number(ack[1]);
    if (!ACTIVE_ALERTS.items.some((alert) => alert.id === id)) return [404, { detail: `alert ${id} is not active` }];
    const alert = ACTIVE_ALERTS.items.find((item) => item.id === id);
    const recorded = typeof body?.endpoint === "string" && body.endpoint.length > 0;
    return [
      200,
      {
        alert_id: id,
        recorded,
        acked_at: recorded ? NOW : null,
        computed_at: alert.computed_at,
        is_simulated: alert.is_simulated,
      },
    ];
  }

  if (path === "/api/v1/push/vapid-public-key" && method === "GET") {
    return [
      200,
      {
        public_key: E2E_VAPID_PUBLIC_KEY,
        computed_at: NOW,
        is_simulated: false,
      },
    ];
  }
  if (path === "/api/v1/push/subscribe") {
    if (method === "POST") return subscribe(body);
    if (method === "DELETE") {
      return [
        200,
        {
          deleted: typeof body?.endpoint === "string",
          computed_at: NOW,
          is_simulated: false,
        },
      ];
    }
    return [405, { detail: "Method Not Allowed" }];
  }
  if (path === "/api/v1/push/test") {
    if (method !== "POST") return [405, { detail: "Method Not Allowed" }];
    if (typeof body?.endpoint !== "string") return invalid("endpoint", "Field required");
    return [200, { sent_at: NOW, computed_at: NOW, is_simulated: false }];
  }

  if (method !== "GET") return [405, { detail: "Method Not Allowed" }];
  if (path === "/api/v1/areas") return [200, AREA_COLLECTION];
  if (path === "/api/v1/risk/latest") return [200, RISK_LATEST];
  return readArea(path);
}

createServer((request, response) => {
  const { pathname } = new URL(request.url ?? "/", "http://localhost");
  if (pathname.startsWith("/hang/")) return; // the browser gives up when the page closes
  if (request.method === "OPTIONS") {
    // CORS preflight, for a cross-origin fetch of the map style with extra headers.
    response.writeHead(204, {
      "access-control-allow-origin": "*",
      "access-control-allow-headers": "*",
      "access-control-allow-methods": "GET, POST, DELETE",
    });
    response.end();
    return;
  }
  const chunks = [];
  request.on("data", (chunk) => chunks.push(chunk));
  request.on("end", () => {
    let body = null;
    if (chunks.length > 0) {
      try {
        body = JSON.parse(Buffer.concat(chunks).toString("utf8"));
      } catch {
        send(response, 422, { detail: "body is not JSON" });
        return;
      }
    }
    const [status, payload] = route(request.method, pathname, request.headers, body);
    send(response, status, payload);
  });
}).listen(port, "127.0.0.1", () => {
  console.log(`mock API on http://localhost:${port}`);
});
