import { describe, expect, it, vi } from "vitest";

import {
  ACKS_KEY,
  bannerAlerts,
  createAlertStore,
  forgetEnded,
  HIDDEN_KEY,
  listOrder,
  NO_ALERTS,
  parseAcks,
  parseIds,
} from "@/lib/alerts";
import { type ActiveAlert, type ActiveAlerts, ApiError } from "@/lib/api";
import { memoryStore } from "@/lib/local-store";
import { FOLLOWED_AREAS_KEY } from "@/lib/push";

const ENDPOINT = "https://fcm.googleapis.com/fcm/send/abc123";

function alert(id: number, tier: ActiveAlert["tier"], areaId: number, sentAt: string): ActiveAlert {
  return {
    id,
    area_id: areaId,
    name_th: `area ${areaId}`,
    tier,
    message_th: "message",
    actions_th: ["one", "two"],
    created_at: sentAt,
    sent_at: sentAt,
    risk_score_id: id * 10,
    computed_at: sentAt,
    is_simulated: true,
    is_stale: false,
  };
}

const HIGH_A = alert(12, "high", 990101, "2026-12-09T10:05:00Z");
const HIGH_B = alert(13, "high", 990103, "2026-12-09T10:06:00Z");
const MEDIUM_A = alert(9, "medium", 990101, "2026-12-09T09:00:00Z");
const MEDIUM_B = alert(10, "medium", 990102, "2026-12-09T09:30:00Z");

describe("bannerAlerts", () => {
  const none = new Set<number>();

  it("shows urgent alerts not acknowledged here, newest first", () => {
    expect(bannerAlerts([HIGH_A, HIGH_B], none, none).urgent.map((a) => a.id)).toEqual([13, 12]);
    expect(bannerAlerts([HIGH_A, HIGH_B], new Set([13]), none).urgent.map((a) => a.id)).toEqual([12]);
  });

  it("does not hide urgent alerts with 'hide' (they need an acknowledgement)", () => {
    expect(bannerAlerts([HIGH_A], none, new Set([12])).urgent).toHaveLength(1);
  });

  it("shows advance alerts unless hidden, acknowledged, or the tambon has an urgent one", () => {
    expect(bannerAlerts([MEDIUM_B], none, none).advance.map((a) => a.id)).toEqual([10]);
    expect(bannerAlerts([MEDIUM_B], none, new Set([10])).advance).toEqual([]);
    expect(bannerAlerts([MEDIUM_B], new Set([10]), none).advance).toEqual([]);
    // 990101 has both: the urgent one says more, even once acknowledged.
    expect(bannerAlerts([HIGH_A, MEDIUM_A, MEDIUM_B], none, none).advance.map((a) => a.id)).toEqual([10]);
    expect(bannerAlerts([HIGH_A, MEDIUM_A], new Set([12]), none).advance).toEqual([]);
  });

  it("shows only the followed tambons' alerts on a device that follows some", () => {
    const all = [HIGH_A, HIGH_B, MEDIUM_B];
    expect(bannerAlerts(all, none, none, new Set([990103])).urgent.map((a) => a.id)).toEqual([13]);
    expect(bannerAlerts(all, none, none, new Set([990103])).advance).toEqual([]);
    expect(bannerAlerts(all, none, none, new Set([990102])).advance.map((a) => a.id)).toEqual([10]);
    // Following none: every tambon's alerts.
    expect(bannerAlerts(all, none, none, new Set()).urgent).toHaveLength(2);
  });

  it("falls back to created_at when an alert has no sent_at", () => {
    const unsent = { ...alert(14, "high", 990104, "2026-12-09T10:10:00Z"), sent_at: null };
    expect(bannerAlerts([HIGH_A, unsent], none, none).urgent.map((a) => a.id)).toEqual([14, 12]);
  });
});

describe("listOrder", () => {
  it("puts urgent before advance, newest first within each", () => {
    expect(listOrder([MEDIUM_A, HIGH_A, MEDIUM_B, HIGH_B]).map((a) => a.id)).toEqual([13, 12, 10, 9]);
  });
});

describe("stored ids", () => {
  it("drops malformed entries and duplicates", () => {
    expect(parseAcks([{ id: 1, synced: true }, { id: 1 }, { id: "2" }, { id: 3 }, null, 4])).toEqual([
      { id: 1, synced: true },
      { id: 3, synced: false },
    ]);
    expect(parseAcks("nope")).toEqual([]);
    expect(parseIds([5, 5, "6", -1, 7])).toEqual([5, 7]);
    expect(parseIds({})).toEqual([]);
  });

  it("keeps a bounded number", () => {
    expect(parseIds(Array.from({ length: 500 }, (_, i) => i + 1))).toHaveLength(100);
  });

  it("forgets alerts that are no longer in force", () => {
    const active = new Set([2, 3]);
    expect(forgetEnded([1, 2, 3], active)).toEqual([2, 3]);
    expect(forgetEnded([{ id: 1, synced: true }, { id: 3, synced: false }], active)).toEqual([{ id: 3, synced: false }]);
  });
});

// ---------------------------------------------------------------------------------------

function setup({
  items = [HIGH_A, MEDIUM_B] as ActiveAlert[],
  endpoint = ENDPOINT as string | null,
  storage = memoryStore(),
} = {}) {
  const response: ActiveAlerts = {
    checked_at: "2026-12-09T10:07:00Z",
    computed_at: items.length
      ? items.reduce((latest, item) => (item.computed_at > latest ? item.computed_at : latest), items[0].computed_at)
      : "2026-12-09T10:07:00Z",
    is_simulated: items.some((item) => item.is_simulated),
    items,
  };
  const api = {
    getActiveAlerts: vi.fn(async () => response),
    ackAlert: vi.fn(async (id: number, body: { endpoint?: string | null } = {}) => {
      const source = items.find((item) => item.id === id);
      return {
        alert_id: id,
        recorded: Boolean(body.endpoint),
        acked_at: body.endpoint ? "2026-12-09T10:08:00Z" : null,
        computed_at: source?.computed_at ?? "2026-12-09T10:07:00Z",
        is_simulated: source?.is_simulated ?? false,
      };
    }),
  };
  const store = createAlertStore({ api, storage, endpoint: async () => endpoint });
  return { store, api, storage, response };
}

describe("createAlertStore", () => {
  it("starts empty, on the server too, then loads the alerts in force", async () => {
    const { store } = setup();
    expect(store.getSnapshot().status).toBe("idle");
    expect(NO_ALERTS.alerts).toEqual([]);
    await store.refresh();
    const snapshot = store.getSnapshot();
    expect(snapshot.status).toBe("ok");
    expect(snapshot.alerts.map((a) => a.id)).toEqual([12, 10]);
    expect(snapshot.checkedAt).toBe("2026-12-09T10:07:00Z");
  });

  it("keeps the last list when a refresh fails", async () => {
    const { store, api } = setup();
    await store.refresh();
    api.getActiveAlerts.mockRejectedValueOnce(new TypeError("Failed to fetch"));
    const quiet = vi.spyOn(console, "warn").mockImplementation(() => {});
    await store.refresh();
    quiet.mockRestore();
    expect(store.getSnapshot().status).toBe("error");
    expect(store.getSnapshot().alerts.map((a) => a.id)).toEqual([12, 10]);
  });

  it("acknowledges on the device at once, then on the server with this device's endpoint", async () => {
    const { store, api, storage } = setup();
    await store.refresh();
    const pending = store.acknowledge(12);
    expect(store.getSnapshot().acked.has(12)).toBe(true); // before the server answers
    expect(await pending).toBe("recorded");
    expect(api.ackAlert).toHaveBeenCalledWith(12, { endpoint: ENDPOINT });
    expect(store.getSnapshot().acks).toEqual([{ id: 12, synced: true }]);
    expect(JSON.parse(storage.getItem(ACKS_KEY)!)).toEqual([{ id: 12, synced: true }]);
  });

  it("acknowledges without a body on a device without push, and remembers it locally", async () => {
    const { store, api } = setup({ endpoint: null });
    expect(await store.acknowledge(12)).toBe("local");
    expect(api.ackAlert).toHaveBeenCalledWith(12, {});
    expect(store.getSnapshot().acked.has(12)).toBe(true);
  });

  it("treats 404 as an alert that already ended", async () => {
    const { store, api } = setup();
    api.ackAlert.mockRejectedValueOnce(new ApiError(404, "Not Found", "alert 12 is not active", "/x", "POST"));
    expect(await store.acknowledge(12)).toBe("ended");
    expect(store.getSnapshot().acks).toEqual([{ id: 12, synced: true }]);
  });

  it("retries an acknowledgement the server did not get at the next refresh", async () => {
    const { store, api } = setup();
    await store.refresh();
    api.ackAlert.mockRejectedValueOnce(new TypeError("Failed to fetch"));
    expect(await store.acknowledge(12)).toBe("pending");
    expect(store.getSnapshot().acks).toEqual([{ id: 12, synced: false }]);
    expect(store.getSnapshot().acked.has(12)).toBe(true); // still hidden on the device

    await store.refresh();
    expect(api.ackAlert).toHaveBeenCalledTimes(2);
    expect(store.getSnapshot().acks).toEqual([{ id: 12, synced: true }]);
    await store.refresh();
    expect(api.ackAlert).toHaveBeenCalledTimes(2); // synced: not sent again
  });

  it("remembers acknowledgements and hidden cards across visits until the alert ends", async () => {
    const storage = memoryStore();
    const first = setup({ storage });
    await first.store.refresh();
    await first.store.acknowledge(12);
    first.store.hide(10);

    const second = setup({ storage });
    expect(second.store.getSnapshot().acked.has(12)).toBe(true);
    expect(second.store.getSnapshot().hidden.has(10)).toBe(true);

    const third = setup({ storage, items: [MEDIUM_B] }); // alert 12 has ended
    await third.store.refresh();
    expect(third.store.getSnapshot().acked.has(12)).toBe(false);
    expect(JSON.parse(storage.getItem(ACKS_KEY)!)).toEqual([]);
    expect(JSON.parse(storage.getItem(HIDDEN_KEY)!)).toEqual([10]);
  });

  it("knows the followed tambons, and picks up changes at the next refresh", async () => {
    const storage = memoryStore({ [FOLLOWED_AREAS_KEY]: "[990101]" });
    const { store } = setup({ storage });
    expect([...store.getSnapshot().followed]).toEqual([990101]);
    storage.setItem(FOLLOWED_AREAS_KEY, "[990102, 990101]");
    await store.refresh();
    expect([...store.getSnapshot().followed]).toEqual([990101, 990102]);
  });

  it("works without storage (private mode)", async () => {
    const { store } = setup({ storage: null as never });
    await store.refresh();
    expect(await store.acknowledge(12)).toBe("recorded");
    expect(store.getSnapshot().acked.has(12)).toBe(true);
  });

  it("shares one request between overlapping refreshes and notifies listeners", async () => {
    const { store, api } = setup();
    const listener = vi.fn();
    store.subscribe(listener);
    await Promise.all([store.refresh(), store.refresh()]);
    expect(api.getActiveAlerts).toHaveBeenCalledTimes(1);
    expect(listener).toHaveBeenCalled();
  });

  it("does not send the same acknowledgement twice at once", async () => {
    const { store, api } = setup();
    await Promise.all([store.acknowledge(12), store.acknowledge(12)]);
    expect(api.ackAlert).toHaveBeenCalledTimes(1);
  });

  it("refuses a response of the wrong shape instead of crashing", async () => {
    const { store, api } = setup();
    api.getActiveAlerts.mockResolvedValueOnce({ checked_at: "x" } as unknown as ActiveAlerts);
    const quiet = vi.spyOn(console, "warn").mockImplementation(() => {});
    await store.refresh();
    quiet.mockRestore();
    expect(store.getSnapshot().status).toBe("error");
  });
});
