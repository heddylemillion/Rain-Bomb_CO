import { describe, expect, it, vi } from "vitest";

import { ApiError } from "@/lib/api";
import { memoryStore } from "@/lib/local-store";
import {
  createPushStore,
  disablePush,
  enablePush,
  fetchVapidKey,
  FOLLOWED_AREAS_KEY,
  loadFollowedAreas,
  normalizeAreaIds,
  type PushDevice,
  pushState,
  resyncSubscription,
  sameKey,
  saveFollowedAreas,
  sendTestNotification,
  subscribeBody,
  urlBase64ToUint8Array,
} from "@/lib/push";
import type { PushSupport } from "@/lib/pwa";

/** A real-looking VAPID public key: 65 bytes, base64url without padding. */
const VAPID_KEY = "BNXkhwwHDiDEdH3DLSg8C5Agq1zElIvPkdOv-6l0eZbRVNnc2uLuBZu-XNIPA8Q4i4LkaBQiOh8Ki1xqfq5nTWM";
const OTHER_KEY = VAPID_KEY.replace("BNXk", "BAAA");
const ENDPOINT = "https://fcm.googleapis.com/fcm/send/abc123";
const KEYS = { p256dh: "BNXk-p256dh", auth: "auth-secret" };

describe("pushState", () => {
  it("passes on why push cannot work here", () => {
    expect(pushState("unsupported", "granted", true)).toBe("unsupported");
    expect(pushState("ios-needs-install", "default", false)).toBe("ios-needs-install");
    expect(pushState("ios-too-old", "default", false)).toBe("ios-too-old");
  });

  it("is on only with permission and a subscription", () => {
    expect(pushState("supported", "granted", true)).toBe("on");
    expect(pushState("supported", "granted", false)).toBe("off");
    expect(pushState("supported", "default", false)).toBe("off");
    expect(pushState("supported", "denied", false)).toBe("blocked");
    expect(pushState("supported", "denied", true)).toBe("blocked");
  });
});

describe("urlBase64ToUint8Array", () => {
  it("decodes the server's base64url key to 65 bytes starting with 0x04", () => {
    const bytes = urlBase64ToUint8Array(VAPID_KEY);
    expect(bytes).toBeInstanceOf(Uint8Array);
    expect(bytes.length).toBe(65);
    expect(bytes[0]).toBe(0x04);
  });

  it("handles the URL-safe alphabet and missing padding", () => {
    expect([...urlBase64ToUint8Array("-_8")]).toEqual([0xfb, 0xff]);
    expect([...urlBase64ToUint8Array("AQ")]).toEqual([1]);
    expect([...urlBase64ToUint8Array("")]).toEqual([]);
  });
});

describe("sameKey", () => {
  const key = urlBase64ToUint8Array(VAPID_KEY);

  it("compares the subscription's key with the server's", () => {
    expect(sameKey(key.slice().buffer, key)).toBe(true);
    expect(sameKey(urlBase64ToUint8Array(OTHER_KEY).buffer, key)).toBe(false);
    expect(sameKey(new ArrayBuffer(0), key)).toBe(false);
  });

  it("trusts a browser that does not say", () => {
    expect(sameKey(null, key)).toBe(true);
  });
});

describe("area ids", () => {
  it("are sorted, unique positive integers", () => {
    expect(normalizeAreaIds([990102, 990101, 990102, 0, -1, 1.5, "990103", null])).toEqual([990101, 990102]);
  });

  it("are remembered on the device and survive bad storage", () => {
    const storage = memoryStore();
    expect(loadFollowedAreas(storage)).toEqual([]);
    saveFollowedAreas(storage, [990102, 990101]);
    expect(loadFollowedAreas(storage)).toEqual([990101, 990102]);
    expect(loadFollowedAreas(memoryStore({ [FOLLOWED_AREAS_KEY]: "{not json" }))).toEqual([]);
    expect(loadFollowedAreas(memoryStore({ [FOLLOWED_AREAS_KEY]: '{"a":1}' }))).toEqual([]);
    expect(loadFollowedAreas(null)).toEqual([]);
    const throwing = { getItem: () => { throw new Error("blocked"); }, setItem: () => { throw new Error("full"); }, removeItem: () => {} };
    expect(() => saveFollowedAreas(throwing, [1])).not.toThrow();
    expect(loadFollowedAreas(throwing)).toEqual([]);
  });
});

describe("subscribeBody", () => {
  it("is the subscription's endpoint and keys plus the chosen tambons", () => {
    expect(subscribeBody({ endpoint: ENDPOINT, expirationTime: null, keys: KEYS }, [990102, 990101, 990101])).toEqual({
      endpoint: ENDPOINT,
      keys: KEYS,
      area_ids: [990101, 990102],
    });
  });

  it("refuses a subscription without an endpoint or keys", () => {
    expect(() => subscribeBody({ keys: KEYS }, [1])).toThrow();
    expect(() => subscribeBody({ endpoint: ENDPOINT, keys: { p256dh: "x" } }, [1])).toThrow();
    expect(() => subscribeBody({ endpoint: ENDPOINT }, [1])).toThrow();
  });
});

// ---------------------------------------------------------------------------------------

function fakeSubscription(endpoint = ENDPOINT, key: string | null = VAPID_KEY) {
  return {
    endpoint,
    options: { applicationServerKey: key ? urlBase64ToUint8Array(key).buffer : null, userVisibleOnly: true },
    toJSON: () => ({ endpoint, expirationTime: null, keys: KEYS }),
    unsubscribe: vi.fn(async () => true),
  };
}

type FakeSubscription = ReturnType<typeof fakeSubscription>;

function fakeDevice({
  permission = "granted" as NotificationPermission,
  existing = null as FakeSubscription | null,
} = {}) {
  let current = existing;
  const manager = {
    getSubscription: vi.fn(async () => current),
    subscribe: vi.fn(async () => {
      current = fakeSubscription();
      return current;
    }),
  };
  const device = {
    requestPermission: vi.fn(async () => permission),
    pushManager: vi.fn(async () => manager),
  };
  return { device: device as unknown as PushDevice, manager, requestPermission: device.requestPermission };
}

function fakeApi() {
  return {
    subscribePush: vi.fn(async (body: { area_ids: number[] }) => ({
      area_ids: body.area_ids,
      created: true,
      computed_at: "2026-12-09T10:07:00Z",
      is_simulated: false,
    })),
    unsubscribePush: vi.fn(async () => ({
      deleted: true,
      computed_at: "2026-12-09T10:07:00Z",
      is_simulated: false,
    })),
    sendTestPush: vi.fn(async () => ({
      sent_at: "2026-12-09T10:07:00Z",
      computed_at: "2026-12-09T10:07:00Z",
      is_simulated: false,
    })),
  };
}

describe("enablePush", () => {
  it("asks for permission first, subscribes with the server key and saves the tambons", async () => {
    const api = fakeApi();
    const { device, manager, requestPermission } = fakeDevice();
    const outcome = await enablePush(api, device, async () => VAPID_KEY, [990102, 990101]);

    expect(outcome).toEqual({ status: "on", endpoint: ENDPOINT, areaIds: [990101, 990102] });
    expect(requestPermission.mock.invocationCallOrder[0]).toBeLessThan(manager.subscribe.mock.invocationCallOrder[0]);
    const [options] = manager.subscribe.mock.calls[0] as unknown as [PushSubscriptionOptionsInit];
    expect(options.userVisibleOnly).toBe(true);
    expect([...(options.applicationServerKey as Uint8Array)]).toEqual([...urlBase64ToUint8Array(VAPID_KEY)]);
    expect(api.subscribePush).toHaveBeenCalledWith({ endpoint: ENDPOINT, keys: KEYS, area_ids: [990101, 990102] });
  });

  it("reuses this browser's subscription to change the tambons", async () => {
    const api = fakeApi();
    const existing = fakeSubscription();
    const { device, manager } = fakeDevice({ existing });
    expect((await enablePush(api, device, async () => VAPID_KEY, [990101])).status).toBe("on");
    expect(manager.subscribe).not.toHaveBeenCalled();
    expect(existing.unsubscribe).not.toHaveBeenCalled();
  });

  it("replaces a subscription made with an earlier VAPID key", async () => {
    const api = fakeApi();
    const existing = fakeSubscription(ENDPOINT, OTHER_KEY);
    const { device, manager } = fakeDevice({ existing });
    expect((await enablePush(api, device, async () => VAPID_KEY, [990101])).status).toBe("on");
    expect(existing.unsubscribe).toHaveBeenCalled();
    expect(manager.subscribe).toHaveBeenCalledTimes(1);
  });

  it("stops when permission is denied or the prompt is dismissed", async () => {
    const api = fakeApi();
    for (const [permission, status] of [
      ["denied", "denied"],
      ["default", "dismissed"],
    ] as const) {
      const { device, manager } = fakeDevice({ permission });
      expect(await enablePush(api, device, async () => VAPID_KEY, [1])).toEqual({ status });
      expect(manager.subscribe).not.toHaveBeenCalled();
    }
    expect(api.subscribePush).not.toHaveBeenCalled();
  });

  it("says the server is not ready without a VAPID key or on 503", async () => {
    expect(await enablePush(fakeApi(), fakeDevice().device, async () => null, [1])).toEqual({ status: "server-off" });
    const api = fakeApi();
    api.subscribePush.mockRejectedValueOnce(new ApiError(503, "Service Unavailable", "push is off", "/x", "POST"));
    expect(await enablePush(api, fakeDevice().device, async () => VAPID_KEY, [1])).toEqual({ status: "server-off" });
  });

  it("reports failure without throwing when the push service or the API fails", async () => {
    const quiet = vi.spyOn(console, "warn").mockImplementation(() => {});
    const { device, manager } = fakeDevice();
    manager.subscribe.mockRejectedValueOnce(new DOMException("push service error", "AbortError"));
    expect(await enablePush(fakeApi(), device, async () => VAPID_KEY, [1])).toEqual({ status: "failed" });
    expect(quiet).not.toHaveBeenCalled();

    const api = fakeApi();
    api.subscribePush.mockRejectedValueOnce(new TypeError("Failed to fetch"));
    expect(await enablePush(api, fakeDevice().device, async () => VAPID_KEY, [1])).toEqual({ status: "failed" });

    const broken = fakeDevice();
    broken.requestPermission.mockRejectedValueOnce(new Error("no"));
    expect(await enablePush(fakeApi(), broken.device, async () => VAPID_KEY, [1])).toEqual({ status: "failed" });

    const keyless = async () => {
      throw new TypeError("Failed to fetch");
    };
    expect(await enablePush(fakeApi(), fakeDevice().device, keyless, [1])).toEqual({ status: "failed" });
    quiet.mockRestore();
  });

  it("asks for the key only after the permission prompt (iOS needs the prompt right after the tap)", async () => {
    const { device, requestPermission } = fakeDevice();
    const key = vi.fn(async () => VAPID_KEY);
    await enablePush(fakeApi(), device, key, [1]);
    expect(requestPermission.mock.invocationCallOrder[0]).toBeLessThan(key.mock.invocationCallOrder[0]);

    const denied = fakeDevice({ permission: "denied" });
    const unused = vi.fn(async () => VAPID_KEY);
    await enablePush(fakeApi(), denied.device, unused, [1]);
    expect(unused).not.toHaveBeenCalled();
  });
});

describe("fetchVapidKey", () => {
  it("returns the server's key, or null when push is off there", async () => {
    expect(
      await fetchVapidKey({
        getVapidPublicKey: async () => ({
          public_key: VAPID_KEY,
          computed_at: "2026-12-09T10:07:00Z",
          is_simulated: false,
        }),
      }),
    ).toBe(VAPID_KEY);
    const off = async () => {
      throw new ApiError(503, "", "push is off", "/x");
    };
    expect(await fetchVapidKey({ getVapidPublicKey: off })).toBeNull();
  });

  it("passes other failures on, so the page can say to retry", async () => {
    const offline = async () => {
      throw new TypeError("Failed to fetch");
    };
    await expect(fetchVapidKey({ getVapidPublicKey: offline })).rejects.toThrow(TypeError);
  });
});

describe("disablePush", () => {
  it("removes the subscription from the server, then from the browser", async () => {
    const api = fakeApi();
    const existing = fakeSubscription();
    const { device } = fakeDevice({ existing });
    expect(await disablePush(api, device)).toBe("off");
    expect(api.unsubscribePush).toHaveBeenCalledWith({ endpoint: ENDPOINT });
    expect(existing.unsubscribe).toHaveBeenCalled();
  });

  it("still drops the browser's subscription when the server cannot be reached", async () => {
    const quiet = vi.spyOn(console, "warn").mockImplementation(() => {});
    const api = fakeApi();
    api.unsubscribePush.mockRejectedValueOnce(new TypeError("Failed to fetch"));
    const existing = fakeSubscription();
    expect(await disablePush(api, fakeDevice({ existing }).device)).toBe("off");
    expect(existing.unsubscribe).toHaveBeenCalled();
    quiet.mockRestore();
  });

  it("is off already without a subscription", async () => {
    const api = fakeApi();
    expect(await disablePush(api, fakeDevice().device)).toBe("off");
    expect(api.unsubscribePush).not.toHaveBeenCalled();
  });
});

describe("resyncSubscription", () => {
  it("sends the current subscription with the remembered tambons", async () => {
    const api = fakeApi();
    const { device } = fakeDevice({ existing: fakeSubscription() });
    expect(await resyncSubscription(api, device, [990101])).toBe("synced");
    expect(api.subscribePush).toHaveBeenCalledWith({ endpoint: ENDPOINT, keys: KEYS, area_ids: [990101] });
  });

  it("does nothing without tambons or without a subscription", async () => {
    const api = fakeApi();
    expect(await resyncSubscription(api, fakeDevice({ existing: fakeSubscription() }).device, [])).toBe("skipped");
    expect(await resyncSubscription(api, fakeDevice().device, [990101])).toBe("skipped");
    expect(api.subscribePush).not.toHaveBeenCalled();
  });

  it("reports failure without throwing", async () => {
    const api = fakeApi();
    api.subscribePush.mockRejectedValueOnce(new ApiError(422, "", "unknown area", "/x", "POST"));
    expect(await resyncSubscription(api, fakeDevice({ existing: fakeSubscription() }).device, [1])).toBe("failed");
  });
});

describe("sendTestNotification", () => {
  it("returns when the push service accepted it", async () => {
    const api = fakeApi();
    expect(await sendTestNotification(api, ENDPOINT)).toEqual({ status: "sent", sentAt: "2026-12-09T10:07:00Z" });
    expect(api.sendTestPush).toHaveBeenCalledWith({ endpoint: ENDPOINT });
  });

  it.each([
    [404, "not-subscribed"],
    [410, "gone"],
    [502, "refused"],
    [503, "server-off"],
    [500, "failed"],
  ] as const)("turns HTTP %i into %s", async (status, expected) => {
    const quiet = vi.spyOn(console, "warn").mockImplementation(() => {});
    const api = fakeApi();
    api.sendTestPush.mockRejectedValueOnce(new ApiError(status, "", null, "/api/v1/push/test", "POST"));
    expect(await sendTestNotification(api, ENDPOINT)).toEqual({ status: expected });
    quiet.mockRestore();
  });
});

describe("createPushStore", () => {
  function store({
    support = "supported",
    permission = "granted",
    endpoint = ENDPOINT,
  }: { support?: PushSupport; permission?: NotificationPermission; endpoint?: string | null } = {}) {
    const probe = {
      support: vi.fn(() => support),
      permission: vi.fn(() => permission),
      subscription: vi.fn(async () => (endpoint ? { endpoint } : null)),
    };
    return { store: createPushStore(probe), probe };
  }

  it("starts unknown, on the server too, and learns the state from the browser", async () => {
    const { store: s } = store();
    expect(s.getSnapshot()).toEqual({ state: "unknown", endpoint: null });
    expect(s.getServerSnapshot()).toEqual({ state: "unknown", endpoint: null });
    expect(await s.refresh()).toEqual({ state: "on", endpoint: ENDPOINT });
  });

  it("tells listeners only when something changed, with a stable snapshot otherwise", async () => {
    const { store: s } = store();
    const listener = vi.fn();
    s.subscribe(listener);
    await s.refresh();
    const first = s.getSnapshot();
    await s.refresh();
    expect(listener).toHaveBeenCalledTimes(1);
    expect(s.getSnapshot()).toBe(first);
  });

  it("does not ask for the subscription where push is unsupported", async () => {
    const { store: s, probe } = store({ support: "ios-needs-install" });
    expect((await s.refresh()).state).toBe("ios-needs-install");
    expect(probe.subscription).not.toHaveBeenCalled();
  });

  it("shares one check between overlapping refreshes", async () => {
    const { store: s, probe } = store({ permission: "default", endpoint: null });
    await Promise.all([s.refresh(), s.refresh(), s.refresh()]);
    expect(probe.subscription).toHaveBeenCalledTimes(1);
    expect(s.getSnapshot().state).toBe("off");
  });
});
