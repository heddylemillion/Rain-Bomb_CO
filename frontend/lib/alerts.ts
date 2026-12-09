/**
 * Alerts in force, as this device sees them: the list from GET /api/v1/alerts/active, which
 * of them were acknowledged (or hidden) on this device, and acknowledging them.
 *
 * One store holds all of it, shared by the alert banner (in the layout, which also polls)
 * and the /alerts page, so acknowledging in one place updates the other at once. Tiers and
 * texts come from the API as they are (iron rule 1): nothing here judges risk.
 *
 * Acknowledging takes effect on the device immediately (the banner and the siren stop),
 * then POST /alerts/{id}/ack tells the server so its resends to this device stop. If that
 * request fails (a weak signal during a flood), it is retried at every later refresh.
 * See docs/adr/007-alerts-and-push.md ("PWA").
 */

import { type ActiveAlert, type ActiveAlerts, type ApiClient, ApiError } from "@/lib/api";
import { browserApi } from "@/lib/browser-api";
import { browserStorage, type KeyValueStore, readJson, writeJson } from "@/lib/local-store";
import { loadFollowedAreas, pushStore } from "@/lib/push";

/** How often the open app asks for alerts (the worker pushes; this is the backstop). */
export const ALERT_POLL_INTERVAL_MS = 30_000;

export const ACKS_KEY = "rainburst.acked-alerts.v1";
export const HIDDEN_KEY = "rainburst.hidden-alerts.v1";
/** Upper bound on remembered ids; old alerts are also forgotten once no longer in force. */
const MAX_REMEMBERED = 100;

/** An alert acknowledged on this device. `synced`: the server has it (or no longer needs it). */
export interface AckRecord {
  id: number;
  synced: boolean;
}

function isId(value: unknown): value is number {
  return Number.isInteger(value) && (value as number) > 0;
}

/** Acknowledgements as stored; anything malformed is dropped. */
export function parseAcks(value: unknown): AckRecord[] {
  if (!Array.isArray(value)) return [];
  const seen = new Set<number>();
  const records: AckRecord[] = [];
  for (const item of value) {
    if (!item || typeof item !== "object") continue;
    const { id, synced } = item as Record<string, unknown>;
    if (!isId(id) || seen.has(id)) continue;
    seen.add(id);
    records.push({ id, synced: synced === true });
  }
  return records.slice(-MAX_REMEMBERED);
}

export function parseIds(value: unknown): number[] {
  return Array.isArray(value) ? [...new Set(value.filter(isId))].slice(-MAX_REMEMBERED) : [];
}

/**
 * Forget acknowledgements of alerts that are no longer in force: an alert that expired or
 * was cancelled never comes back under the same id. Only call it with a list that loaded.
 */
export function forgetEnded<T extends number | AckRecord>(entries: readonly T[], activeIds: ReadonlySet<number>): T[] {
  return entries.filter((entry) => activeIds.has(typeof entry === "number" ? entry : entry.id));
}

function newestFirst(a: ActiveAlert, b: ActiveAlert): number {
  return Date.parse(b.sent_at ?? b.created_at) - Date.parse(a.sent_at ?? a.created_at) || b.id - a.id;
}

/**
 * What the banner shows. urgent: high alerts not acknowledged on this device, newest first
 * (one full-screen overlay at a time). advance: medium alerts not hidden or acknowledged,
 * except in a tambon that also has a high alert in force, which says more.
 * A device that follows tambons (onboarding) sees only theirs, as with its push
 * notifications; one that follows none sees every tambon's. /alerts always lists all.
 */
export function bannerAlerts(
  alerts: readonly ActiveAlert[],
  acked: ReadonlySet<number>,
  hidden: ReadonlySet<number>,
  followed: ReadonlySet<number> = new Set(),
): { urgent: ActiveAlert[]; advance: ActiveAlert[] } {
  const mine = followed.size > 0 ? alerts.filter((alert) => followed.has(alert.area_id)) : alerts;
  const sorted = [...mine].sort(newestFirst);
  const urgentAreas = new Set(sorted.filter((alert) => alert.tier === "high").map((alert) => alert.area_id));
  return {
    urgent: sorted.filter((alert) => alert.tier === "high" && !acked.has(alert.id)),
    advance: sorted.filter(
      (alert) =>
        alert.tier === "medium" && !acked.has(alert.id) && !hidden.has(alert.id) && !urgentAreas.has(alert.area_id),
    ),
  };
}

/** The /alerts page order: urgent before advance, newest first within each. */
export function listOrder(alerts: readonly ActiveAlert[]): ActiveAlert[] {
  return [...alerts].sort((a, b) => (a.tier === b.tier ? newestFirst(a, b) : a.tier === "high" ? -1 : 1));
}

// ---------------------------------------------------------------------------------------

export interface AlertSnapshot {
  /** idle: not loaded yet. ok: `alerts` is the latest list. error: the last load failed. */
  status: "idle" | "ok" | "error";
  alerts: readonly ActiveAlert[];
  /** The API's checked_at of the list shown. */
  checkedAt: string | null;
  acks: readonly AckRecord[];
  acked: ReadonlySet<number>;
  hidden: ReadonlySet<number>;
  /** Tambons this device follows (lib/push.ts); empty: none chosen. */
  followed: ReadonlySet<number>;
}

/** Nothing loaded: what the server renders, and the store's start. */
export const NO_ALERTS: AlertSnapshot = {
  status: "idle",
  alerts: [],
  checkedAt: null,
  acks: [],
  acked: new Set(),
  hidden: new Set(),
  followed: new Set(),
};

export type AckOutcome = "recorded" | "local" | "ended" | "pending";

export interface AlertStoreDeps {
  api: Pick<ApiClient, "getActiveAlerts" | "ackAlert">;
  storage: KeyValueStore | null;
  /** This device's push endpoint, or null (then the ack is remembered only on the device). */
  endpoint(): Promise<string | null>;
}

export function createAlertStore(deps: AlertStoreDeps) {
  let snapshot: AlertSnapshot = {
    ...NO_ALERTS,
    acks: parseAcks(readJson(deps.storage, ACKS_KEY)),
    hidden: new Set(parseIds(readJson(deps.storage, HIDDEN_KEY))),
    followed: new Set(loadFollowedAreas(deps.storage)),
  };
  snapshot = { ...snapshot, acked: new Set(snapshot.acks.map((record) => record.id)) };
  const listeners = new Set<() => void>();
  let loading: Promise<void> | null = null;
  const sending = new Set<number>();

  function update(patch: Partial<Omit<AlertSnapshot, "acked">>) {
    const next = { ...snapshot, ...patch };
    if (patch.acks) {
      next.acked = new Set(patch.acks.map((record) => record.id));
      writeJson(deps.storage, ACKS_KEY, patch.acks);
    }
    if (patch.hidden) writeJson(deps.storage, HIDDEN_KEY, [...patch.hidden]);
    snapshot = next;
    for (const listener of listeners) listener();
  }

  function markSynced(id: number) {
    update({ acks: snapshot.acks.map((record) => (record.id === id ? { ...record, synced: true } : record)) });
  }

  /** Tell the server; the device already shows the alert as acknowledged. */
  async function send(id: number): Promise<AckOutcome> {
    if (sending.has(id)) return "pending";
    sending.add(id);
    try {
      const endpoint = await deps.endpoint().catch(() => null);
      const result = await deps.api.ackAlert(id, endpoint ? { endpoint } : {});
      markSynced(id);
      return result.recorded ? "recorded" : "local";
    } catch (error) {
      if (error instanceof ApiError && (error.status === 404 || error.status === 422)) {
        // No longer in force (or not an id the API knows): nothing left to stop.
        markSynced(id);
        return "ended";
      }
      return "pending"; // network or server error: retried at the next refresh
    } finally {
      sending.delete(id);
    }
  }

  async function load() {
    let data: ActiveAlerts;
    try {
      data = await deps.api.getActiveAlerts();
      if (!Array.isArray(data?.items)) throw new Error("unexpected response shape");
    } catch (error) {
      if (!(error instanceof ApiError)) console.warn("[alerts] loading active alerts failed:", error);
      // Keep the last list on screen (it still carries its own times and labels).
      update({ status: "error" });
      return;
    }
    const activeIds = new Set(data.items.map((alert) => alert.id));
    update({
      status: "ok",
      alerts: data.items,
      checkedAt: data.checked_at,
      acks: forgetEnded(snapshot.acks, activeIds),
      hidden: new Set(forgetEnded([...snapshot.hidden], activeIds)),
      // Read again each time: the onboarding page may have changed it.
      followed: new Set(loadFollowedAreas(deps.storage)),
    });
    await Promise.all(snapshot.acks.filter((record) => !record.synced).map((record) => send(record.id)));
  }

  return {
    subscribe(listener: () => void) {
      listeners.add(listener);
      return () => listeners.delete(listener);
    },
    getSnapshot: () => snapshot,
    /** Load the list again (overlapping calls share one request). */
    refresh(): Promise<void> {
      loading ??= load().finally(() => {
        loading = null;
      });
      return loading;
    },
    /** Acknowledge on this device now, then tell the server. */
    acknowledge(id: number): Promise<AckOutcome> {
      if (!snapshot.acked.has(id)) update({ acks: [...snapshot.acks, { id, synced: false }].slice(-MAX_REMEMBERED) });
      return send(id);
    },
    /** Hide an advance (medium) alert's card on this device; it stays on /alerts. */
    hide(id: number) {
      if (!snapshot.hidden.has(id)) update({ hidden: new Set([...snapshot.hidden, id]) });
    },
  };
}

export type AlertStore = ReturnType<typeof createAlertStore>;

let sharedStore: AlertStore | null = null;

/** The app's alert store (created on first use, in the browser). */
export function alertStore(): AlertStore {
  sharedStore ??= createAlertStore({
    api: browserApi(),
    storage: browserStorage(),
    endpoint: async () => (await pushStore().refresh()).endpoint,
  });
  return sharedStore;
}
