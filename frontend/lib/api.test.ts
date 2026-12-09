import { describe, expect, expectTypeOf, it, vi } from "vitest";

import {
  type ActiveAlerts,
  ApiError,
  type AreaCollection,
  type AreaDetail,
  createApiClient,
  type RiskDetail,
  type RiskHistory,
  type RiskLatestResponse,
  type StatusResponse,
} from "@/lib/api";  // through the @/ alias, as app code imports it

const BASE = "http://api.test";

function jsonResponse(body: unknown, init: ResponseInit = {}): Response {
  return new Response(JSON.stringify(body), {
    status: 200,
    headers: { "content-type": "application/json" },
    ...init,
  });
}

function setup(response: Response | Error = jsonResponse({ ok: true }), baseUrl = BASE) {
  const fetch = vi.fn<typeof globalThis.fetch>(async () => {
    if (response instanceof Error) throw response;
    return response.clone();
  });
  const client = createApiClient({ baseUrl, fetch });
  const call = () => {
    const [url, init] = fetch.mock.calls[0];
    return { url: String(url), init: init ?? {} };
  };
  return { client, fetch, call };
}

describe("paths", () => {
  it.each([
    ["listAreas", (c: ReturnType<typeof setup>["client"]) => c.listAreas(), "/api/v1/areas"],
    ["getArea", (c: ReturnType<typeof setup>["client"]) => c.getArea(990101), "/api/v1/areas/990101"],
    ["getLatestRisk", (c: ReturnType<typeof setup>["client"]) => c.getLatestRisk(), "/api/v1/risk/latest"],
    ["getRisk", (c: ReturnType<typeof setup>["client"]) => c.getRisk(990102), "/api/v1/risk/990102"],
    [
      "getRiskHistory",
      (c: ReturnType<typeof setup>["client"]) => c.getRiskHistory(990101),
      "/api/v1/risk/990101/history",
    ],
    [
      "getActiveAlerts",
      (c: ReturnType<typeof setup>["client"]) => c.getActiveAlerts(),
      "/api/v1/alerts/active",
    ],
    ["getStatus", (c: ReturnType<typeof setup>["client"]) => c.getStatus(), "/api/v1/status"],
  ])("%s calls %s", async (_name, run, path) => {
    const { client, call } = setup();
    await run(client);
    expect(call().url).toBe(`${BASE}${path}`);
    expect(call().init.method).toBe("GET");
  });
});

describe("query parameters", () => {
  it("adds only the parameters that are given", async () => {
    const withHours = setup();
    await withHours.client.getRiskHistory(990101, { hours: 24 });
    expect(withHours.call().url).toBe(`${BASE}/api/v1/risk/990101/history?hours=24`);

    const withArea = setup();
    await withArea.client.getActiveAlerts({ areaId: 990102 });
    expect(withArea.call().url).toBe(`${BASE}/api/v1/alerts/active?area_id=990102`);

    const without = setup();
    await without.client.getActiveAlerts({ areaId: undefined });
    expect(without.call().url).toBe(`${BASE}/api/v1/alerts/active`);
  });
});

describe("older browsers", () => {
  it("sends query parameters where URLSearchParams has no size (Safari < 17)", async () => {
    const descriptor = Object.getOwnPropertyDescriptor(URLSearchParams.prototype, "size");
    // @ts-expect-error -- simulate a browser without URLSearchParams.prototype.size
    delete URLSearchParams.prototype.size;
    try {
      const { client, call } = setup();
      await client.getActiveAlerts({ areaId: 990102 });
      expect(call().url).toBe(`${BASE}/api/v1/alerts/active?area_id=990102`);
    } finally {
      if (descriptor) Object.defineProperty(URLSearchParams.prototype, "size", descriptor);
    }
  });
});

describe("base URL", () => {
  it.each(["http://api.test/", "http://api.test///"])("ignores trailing slashes in %s", async (base) => {
    const { client, call } = setup(jsonResponse({}), base);
    await client.getStatus();
    expect(call().url).toBe("http://api.test/api/v1/status");
  });

  it("keeps a path prefix", async () => {
    const { client, call } = setup(jsonResponse({}), "https://example.org/backend");
    await client.getStatus();
    expect(call().url).toBe("https://example.org/backend/api/v1/status");
  });

  it("refuses an empty base URL", () => {
    expect(() => createApiClient({ baseUrl: "" })).toThrow(/baseUrl/);
  });
});

describe("request options", () => {
  it("always asks for JSON", async () => {
    const { client, call } = setup();
    await client.listAreas();
    expect(new Headers(call().init.headers).get("accept")).toBe("application/json");
  });

  it("merges client-wide and per-call options, the call winning", async () => {
    const fetch = vi.fn<typeof globalThis.fetch>(async () => jsonResponse({}));
    const client = createApiClient({
      baseUrl: BASE,
      fetch,
      init: { cache: "no-store", headers: { "x-client": "web" } },
    });
    await client.getLatestRisk({ cache: "force-cache", headers: { "x-call": "map" } });
    const init = fetch.mock.calls[0][1] ?? {};
    const headers = new Headers(init.headers);
    expect(init.cache).toBe("force-cache");
    expect(headers.get("x-client")).toBe("web");
    expect(headers.get("x-call")).toBe("map");
    expect(headers.get("accept")).toBe("application/json");
  });

  it("returns the parsed body", async () => {
    const body = { checked_at: "2026-12-09T10:07:00Z", items: [] };
    const { client } = setup(jsonResponse(body));
    await expect(client.getActiveAlerts()).resolves.toEqual(body);
  });
});

describe("errors", () => {
  it("turns a JSON error into an ApiError with the backend's detail", async () => {
    const { client } = setup(jsonResponse({ detail: "area 1 not found" }, { status: 404 }));
    const error = await client.getRisk(1).catch((e: unknown) => e);
    expect(error).toBeInstanceOf(ApiError);
    expect(error).toBeInstanceOf(Error);
    expect(error).toMatchObject({
      status: 404,
      detail: "area 1 not found",
      url: `${BASE}/api/v1/risk/1`,
    });
    expect((error as ApiError).message).toContain("404");
    expect((error as ApiError).message).toContain("area 1 not found");
  });

  it("keeps a validation error's structured detail as text", async () => {
    const detail = [{ loc: ["query", "hours"], msg: "Input should be less than or equal to 720" }];
    const { client } = setup(jsonResponse({ detail }, { status: 422 }));
    const error = (await client.getRiskHistory(1, { hours: 999 }).catch((e: unknown) => e)) as ApiError;
    expect(error.status).toBe(422);
    expect(error.detail).toContain("less than or equal to 720");
  });

  it("copes with an error body that is not JSON", async () => {
    const { client } = setup(new Response("<html>bad gateway</html>", { status: 502, statusText: "Bad Gateway" }));
    const error = (await client.getStatus().catch((e: unknown) => e)) as ApiError;
    expect(error).toBeInstanceOf(ApiError);
    expect(error.status).toBe(502);
    expect(error.detail).toBeNull();
    expect(error.message).toContain("Bad Gateway");
  });

  it("wraps a success response that is not JSON (e.g. a Wi-Fi login page)", async () => {
    const { client } = setup(new Response("<html>login</html>", { status: 200 }));
    const error = (await client.getStatus().catch((e: unknown) => e)) as ApiError;
    expect(error).toBeInstanceOf(ApiError);
    expect(error.status).toBe(200);
    expect(error.detail).toBe("response is not JSON");
    expect(error.url).toBe(`${BASE}/api/v1/status`);
  });

  it("treats a null detail as no detail", async () => {
    const { client } = setup(jsonResponse({ detail: null }, { status: 404 }));
    const error = (await client.getRisk(1).catch((e: unknown) => e)) as ApiError;
    expect(error.detail).toBeNull();
  });

  it("still says what failed when there is no status text (HTTP/2)", async () => {
    const { client } = setup(new Response("", { status: 503, statusText: "" }));
    const error = (await client.getStatus().catch((e: unknown) => e)) as ApiError;
    expect(error.message).toBe(`GET ${BASE}/api/v1/status failed: 503`);
  });

  it("lets a network failure through unchanged", async () => {
    const failure = new TypeError("fetch failed");
    const { client } = setup(failure);
    await expect(client.listAreas()).rejects.toBe(failure);
  });
});

describe("types", () => {
  // Checked by `pnpm typecheck`: each method returns its endpoint's generated schema.
  it("returns each endpoint's schema", () => {
    const client = createApiClient({ baseUrl: BASE, fetch: vi.fn() });
    expectTypeOf(client.listAreas).returns.resolves.toEqualTypeOf<AreaCollection>();
    expectTypeOf(client.getArea).returns.resolves.toEqualTypeOf<AreaDetail>();
    expectTypeOf(client.getLatestRisk).returns.resolves.toEqualTypeOf<RiskLatestResponse>();
    expectTypeOf(client.getRisk).returns.resolves.toEqualTypeOf<RiskDetail>();
    expectTypeOf(client.getRiskHistory).returns.resolves.toEqualTypeOf<RiskHistory>();
    expectTypeOf(client.getActiveAlerts).returns.resolves.toEqualTypeOf<ActiveAlerts>();
    expectTypeOf(client.getStatus).returns.resolves.toEqualTypeOf<StatusResponse>();
    expectTypeOf<RiskDetail["computed_at"]>().toEqualTypeOf<string>();
    expectTypeOf<RiskDetail["is_simulated"]>().toEqualTypeOf<boolean>();
    expectTypeOf<RiskDetail["is_stale"]>().toEqualTypeOf<boolean>();
  });
});
