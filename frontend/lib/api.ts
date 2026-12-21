/**
 * Typed client for the backend's public API (docs/API.md).
 *
 * Types come from lib/api-schema.d.ts, generated from the backend's OpenAPI document:
 *   cd backend && uv run python -m app.scripts.export_openapi ../frontend/lib/openapi.json
 *   cd frontend && pnpm gen:api
 * Every method's return type, path parameters, query parameters and JSON request body are
 * looked up in the generated `paths` by method and URL, so a path, parameter or body that
 * changes or disappears in the backend breaks `pnpm typecheck` here.
 *
 * Risk numbers are only ever read from the API, never computed here (CLAUDE.md iron rule 1).
 * Timestamps stay ISO 8601 strings in UTC, as the API sends them.
 */

import type { components, paths } from "./api-schema";

type Schemas = components["schemas"];

export type AreaCollection = Schemas["AreaCollection"];
export type AreaFeature = Schemas["AreaFeature"];
export type AreaDetail = Schemas["AreaDetail"];
export type RiskLatestResponse = Schemas["RiskLatestResponse"];
export type RiskSummary = Schemas["RiskSummary"];
export type RiskDetail = Schemas["RiskDetail"];
export type RiskComponents = Schemas["RiskComponents"];
export type RiskHistory = Schemas["RiskHistory"];
export type RiskHistoryItem = Schemas["RiskHistoryItem"];
export type ActiveAlerts = Schemas["ActiveAlerts"];
export type ActiveAlert = Schemas["ActiveAlert"];
export type StatusResponse = Schemas["StatusResponse"];
export type Tier = RiskSummary["tier"];
export type VapidPublicKey = Schemas["VapidPublicKey"];
export type PushSubscribeRequest = Schemas["PushSubscribeRequest"];
export type PushSubscribeResponse = Schemas["PushSubscribeResponse"];
export type PushEndpointRequest = Schemas["PushEndpointRequest"];
export type PushUnsubscribeResponse = Schemas["PushUnsubscribeResponse"];
export type PushTestResponse = Schemas["PushTestResponse"];
export type AckRequest = Schemas["AckRequest"];
export type AckResponse = Schemas["AckResponse"];
export type ChatRequest = Schemas["ChatRequest"];
export type CommunityReportResponse = Schemas["CommunityReportResponse"];
export type AdminLoginRequest = Schemas["AdminLoginRequest"];
export type AdminLoginResponse = Schemas["AdminLoginResponse"];
export type AdminPendingAlerts = Schemas["AdminPendingAlerts"];
export type AdminReportList = Schemas["AdminReportList"];
export type AdminMetrics = Schemas["AdminMetrics"];

type Method = "get" | "post" | "delete";

/** The paths that have an operation for method M. */
type PathWith<M extends Method> = {
  [K in keyof paths]: paths[K] extends { [X in M]: object } ? K : never;
}[keyof paths];

type Operation<M extends Method, P extends PathWith<M>> = paths[P][M];

/** The JSON body of an operation's 200 response, from the generated types. */
type Ok<Op> = Op extends { responses: { 200: { content: { "application/json": infer Body } } } }
  ? Body
  : never;

/** The JSON request body of an operation: required, optional, or none. */
type RequestBody<Op> = Op extends { requestBody: { content: { "application/json": infer Body } } }
  ? Body
  : Op extends { requestBody?: { content: { "application/json": infer Body } } }
    ? Body | undefined
    : undefined;

/** Path and query parameters and the JSON body of an operation, from the generated types. */
type Params<Op> = Op extends { parameters: { path?: infer Path; query?: infer Query } }
  ? { path?: Path; query?: Query; body?: RequestBody<Op> }
  : never;

type QueryValue = string | number | boolean | null | undefined;
const CHAT_STREAM_TIMEOUT_MS = 120_000;

/** A request the API answered with an error status. Network failures are not wrapped. */
export class ApiError extends Error {
  readonly status: number;
  /** The backend's `detail`, as text; null when the body had none (e.g. a proxy's HTML page). */
  readonly detail: string | null;
  readonly url: string;
  /** The HTTP method, upper case (GET, POST, DELETE). */
  readonly method: string;

  constructor(
    status: number,
    statusText: string,
    detail: string | null,
    url: string,
    method: string = "GET",
  ) {
    const reason = detail ?? statusText;
    super(`${method} ${url} failed: ${status}${reason ? ` ${reason}` : ""}`);
    this.name = "ApiError";
    this.status = status;
    this.detail = detail;
    this.url = url;
    this.method = method;
  }
}

export interface ApiClientOptions {
  /** Where the backend is, e.g. "http://localhost:8000". A trailing slash is ignored. */
  baseUrl: string;
  /** fetch implementation; the global one by default. */
  fetch?: typeof globalThis.fetch;
  /** Options for every request (cache, Next's `next: { revalidate }`, headers, ...). */
  init?: RequestInit;
}

async function errorDetail(response: Response): Promise<string | null> {
  try {
    const body: unknown = await response.json();
    if (body && typeof body === "object" && "detail" in body) {
      const { detail } = body as { detail: unknown };
      if (detail === null || detail === undefined) return null;
      return typeof detail === "string" ? detail : JSON.stringify(detail);
    }
  } catch {
    // Not JSON: fall back to the status text.
  }
  return null;
}

export function createApiClient(options: ApiClientOptions) {
  const base = options.baseUrl.replace(/\/+$/, "");
  if (!base) throw new Error("createApiClient: baseUrl is required");
  const doFetch = options.fetch ?? globalThis.fetch;

  async function call<M extends Method, P extends PathWith<M>>(
    method: M,
    path: P,
    params: Params<Operation<M, P>>,
    init?: RequestInit,
    acceptedStatuses: readonly number[] = [],
  ): Promise<Ok<Operation<M, P>>> {
    const verb = method.toUpperCase();
    const pathParams = (params.path ?? {}) as Record<string, string | number | undefined>;
    const filled = String(path).replace(/\{(\w+)\}/g, (_, name: string) => {
      const value = pathParams[name];
      if (value === undefined) throw new Error(`missing path parameter ${name} for ${path}`);
      return encodeURIComponent(String(value));
    });
    const query = new URLSearchParams();
    const queryParams = (params.query ?? {}) as Record<string, QueryValue>;
    for (const [key, value] of Object.entries(queryParams)) {
      if (value !== undefined && value !== null) query.set(key, String(value));
    }
    // toString(), not .size: URLSearchParams.size is missing in Safari < 17.
    const search = query.toString();
    const url = `${base}${filled}${search ? `?${search}` : ""}`;

    const headers = new Headers(options.init?.headers);
    new Headers(init?.headers).forEach((value, key) => headers.set(key, value));
    headers.set("accept", "application/json");
    const body = params.body === undefined ? undefined : JSON.stringify(params.body);
    if (body !== undefined) headers.set("content-type", "application/json");

    const response = await doFetch(url, {
      ...options.init,
      ...init,
      method: verb,
      headers,
      ...(body === undefined ? {} : { body }),
    });
    if (!response.ok && !acceptedStatuses.includes(response.status)) {
      const detail = await errorDetail(response);
      throw new ApiError(response.status, response.statusText, detail, url, verb);
    }
    try {
      return (await response.json()) as Ok<Operation<M, P>>;
    } catch {
      // e.g. a captive portal's login page served with 200
      throw new ApiError(response.status, response.statusText, "response is not JSON", url, verb);
    }
  }

  const get = <P extends PathWith<"get">>(
    path: P,
    params: Params<Operation<"get", P>> = {} as Params<Operation<"get", P>>,
    init?: RequestInit,
  ) => call("get", path, params, init);

  async function streamChat(body: ChatRequest, init?: RequestInit): Promise<Response> {
    const url = `${base}/api/v1/chat`;
    const headers = new Headers(options.init?.headers);
    new Headers(init?.headers).forEach((value, key) => headers.set(key, value));
    headers.set("accept", "text/event-stream");
    headers.set("content-type", "application/json");
    const response = await doFetch(url, {
      ...options.init,
      ...init,
      method: "POST",
      headers,
      signal: init?.signal ?? AbortSignal.timeout(CHAT_STREAM_TIMEOUT_MS),
      body: JSON.stringify(body),
    });
    if (!response.ok) {
      const detail = await errorDetail(response);
      throw new ApiError(response.status, response.statusText, detail, url, "POST");
    }
    return response;
  }

  async function submitReport(body: FormData, init?: RequestInit): Promise<CommunityReportResponse> {
    const url = `${base}/api/v1/reports`;
    const headers = new Headers(options.init?.headers);
    new Headers(init?.headers).forEach((value, key) => headers.set(key, value));
    headers.delete("content-type");
    const response = await doFetch(url, {
      ...options.init,
      ...init,
      method: "POST",
      headers,
      body,
    });
    if (!response.ok) {
      const detail = await errorDetail(response);
      throw new ApiError(response.status, response.statusText, detail, url, "POST");
    }
    return (await response.json()) as CommunityReportResponse;
  }

  async function adminFetchCsv(token: string, init?: RequestInit): Promise<string> {
    const url = `${base}/api/v1/admin/reports/export`;
    const headers = new Headers(options.init?.headers);
    new Headers(init?.headers).forEach((value, key) => headers.set(key, value));
    headers.set("authorization", `Bearer ${token}`);
    const response = await doFetch(url, {
      ...options.init,
      ...init,
      method: "GET",
      headers,
    });
    if (!response.ok) {
      const detail = await errorDetail(response);
      throw new ApiError(response.status, response.statusText, detail, url, "GET");
    }
    return response.text();
  }

  return {
    /** Every area as GeoJSON (boundaries for the map). */
    listAreas: (init?: RequestInit) => get("/api/v1/areas", {}, init),

    /** One area with its parameters. ApiError 404 if unknown. */
    getArea: (areaId: number, init?: RequestInit) =>
      get("/api/v1/areas/{area_id}", { path: { area_id: areaId } }, init),

    /** The latest score of every scored area. */
    getLatestRisk: (init?: RequestInit) => get("/api/v1/risk/latest", {}, init),

    /** An area's latest score with its explanation. ApiError 404 if unknown or not scored yet. */
    getRisk: (areaId: number, init?: RequestInit) =>
      get("/api/v1/risk/{area_id}", { path: { area_id: areaId } }, init),

    /** An area's scores over a bounded time window, oldest first (newest items win the limit). */
    getRiskHistory: (
      areaId: number,
      query: { hours?: number; since?: string; until?: string; limit?: number } = {},
      init?: RequestInit,
    ) =>
      get("/api/v1/risk/{area_id}/history", { path: { area_id: areaId }, query }, init),

    /** Alerts currently in force, newest first, optionally for one area. */
    getActiveAlerts: (query: { areaId?: number } = {}, init?: RequestInit) =>
      get("/api/v1/alerts/active", { query: { area_id: query.areaId } }, init),

    /** Freshness of every data source and every area's score. */
    getStatus: (init?: RequestInit) =>
      call("get", "/api/v1/status", {}, init, [503]),

    /**
     * Acknowledge an alert on this device. With this device's push endpoint the
     * acknowledgement is recorded and resends stop (`recorded`); without one, remember it
     * on the device. ApiError 404 when the alert is no longer in force (hide it).
     */
    ackAlert: (alertId: number, body: AckRequest = {}, init?: RequestInit) =>
      call("post", "/api/v1/alerts/{alert_id}/ack", { path: { alert_id: alertId }, body }, init),

    /** The applicationServerKey for PushManager.subscribe(). ApiError 503 when push is off. */
    getVapidPublicKey: (init?: RequestInit) => get("/api/v1/push/vapid-public-key", {}, init),

    /** Save this browser's push subscription and the tambons it follows (create or update). */
    subscribePush: (body: PushSubscribeRequest, init?: RequestInit) =>
      call("post", "/api/v1/push/subscribe", { body }, init),

    /** Delete this browser's push subscription; `deleted` is false if there was none. */
    unsubscribePush: (body: PushEndpointRequest, init?: RequestInit) =>
      call("delete", "/api/v1/push/subscribe", { body }, init),

    /**
     * Send the test notification to this subscription only. ApiError 404: not subscribed;
     * 410: the push service dropped it (subscribe again); 502: refused; 503: push is off.
     */
    sendTestPush: (body: PushEndpointRequest, init?: RequestInit) =>
      call("post", "/api/v1/push/test", { body }, init),

    /** Start a server-sent-event chatbot response. */
    streamChat,
    /** Submit a community flood report with optional multipart photo. */
    submitReport,
    /** Login to the JWT-protected admin dashboard. */
    loginAdmin: (body: AdminLoginRequest, init?: RequestInit) =>
      call("post", "/api/v1/admin/login", { body }, init),
    /** Download verified report labels as CSV. */
    getAdminReportsCsv: adminFetchCsv,
    /** Get report verification records for an authenticated admin. */
    getAdminReports: (token: string, init?: RequestInit) =>
      call("get", "/api/v1/admin/reports", {}, {
        ...init,
        headers: { ...init?.headers, authorization: `Bearer ${token}` },
      }),
    /** Verify a community report as an authenticated admin. */
    verifyAdminReport: (reportId: number, token: string, init?: RequestInit) =>
      call("post", "/api/v1/admin/reports/{report_id}/verify", {
        path: { report_id: reportId },
        body: undefined,
      }, {
        ...init,
        headers: { ...init?.headers, authorization: `Bearer ${token}` },
      }),
    /** Get pending alert reviews for an authenticated admin. */
    getPendingAdminAlerts: (token: string, init?: RequestInit) =>
      call("get", "/api/v1/admin/alerts/pending", {}, {
        ...init,
        headers: { ...init?.headers, authorization: `Bearer ${token}` },
      }),
    /** Approve or cancel an urgent alert. */
    approveAdminAlert: (alertId: number, token: string, init?: RequestInit) =>
      call("post", "/api/v1/admin/alerts/{alert_id}/approve", {
        path: { alert_id: alertId },
        body: undefined,
      }, {
        ...init,
        headers: { ...init?.headers, authorization: `Bearer ${token}` },
      }),
    cancelAdminAlert: (alertId: number, token: string, init?: RequestInit) =>
      call("post", "/api/v1/admin/alerts/{alert_id}/cancel", {
        path: { alert_id: alertId },
        body: undefined,
      }, {
        ...init,
        headers: { ...init?.headers, authorization: `Bearer ${token}` },
      }),
    /** Get community label and acknowledgement metrics. */
    getAdminMetrics: (token: string, init?: RequestInit) =>
      call("get", "/api/v1/admin/metrics", {}, {
        ...init,
        headers: { ...init?.headers, authorization: `Bearer ${token}` },
      }),
  };
}

export type ApiClient = ReturnType<typeof createApiClient>;
