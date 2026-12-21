/**
 * Web Push on this device: whether it is on, turning it on for chosen tambons, turning it
 * off, and the test notification (docs/API.md, /api/v1/push/*). The decisions are pure
 * functions; the flows take the API client and the browser's push objects as arguments, so
 * they are unit-tested with fakes. Nothing personal is stored: the backend keeps only the
 * push endpoint, its keys and the tambon codes (CLAUDE.md iron rule 8).
 */

import { type ApiClient, ApiError, type PushSubscribeRequest } from "@/lib/api";
import { type KeyValueStore, readJson, writeJson } from "@/lib/local-store";
import { browserCapabilities, pushSupport, type PushSupport } from "@/lib/pwa";

/** What the header shows (components/PushStatus.tsx). "unknown" until the browser is asked. */
export type PushState = "unknown" | "on" | "off" | "blocked" | Exclude<PushSupport, "supported">;

/**
 * On: permission granted and this browser has a push subscription. Blocked: the person (or
 * the phone) denied notifications for this site, which only the settings can undo.
 */
export function pushState(
  support: PushSupport,
  permission: NotificationPermission,
  hasSubscription: boolean,
): Exclude<PushState, "unknown"> {
  if (support !== "supported") return support;
  if (permission === "denied") return "blocked";
  return permission === "granted" && hasSubscription ? "on" : "off";
}

/** The VAPID public key (base64url, as GET /push/vapid-public-key sends it) as bytes. */
export function urlBase64ToUint8Array(value: string): Uint8Array<ArrayBuffer> {
  const base64 = value.replace(/-/g, "+").replace(/_/g, "/") + "=".repeat((4 - (value.length % 4)) % 4);
  const binary = atob(base64);
  const bytes = new Uint8Array(new ArrayBuffer(binary.length));
  for (let i = 0; i < binary.length; i++) bytes[i] = binary.charCodeAt(i);
  return bytes;
}

/**
 * Whether a subscription's applicationServerKey is `key`. A browser that does not report
 * the key (null) is trusted: it cannot be checked, and re-subscribing would not help.
 */
export function sameKey(current: ArrayBuffer | null, key: Uint8Array): boolean {
  if (current === null) return true;
  const bytes = new Uint8Array(current);
  return bytes.length === key.length && bytes.every((byte, index) => byte === key[index]);
}

/** Codes in ascending order, each once; anything that is not a positive integer is dropped. */
export function normalizeAreaIds(values: readonly unknown[]): number[] {
  const ids = values.filter((value): value is number => Number.isInteger(value) && (value as number) > 0);
  return [...new Set(ids)].sort((a, b) => a - b);
}

/**
 * The body of POST /push/subscribe: PushSubscription.toJSON() plus the tambons. Throws when
 * the browser's subscription has no endpoint or keys (it would be refused anyway).
 */
export function subscribeBody(subscription: PushSubscriptionJSON, areaIds: readonly number[]): PushSubscribeRequest {
  const { endpoint, keys } = subscription;
  if (!endpoint || !keys?.p256dh || !keys?.auth) throw new Error("push subscription has no endpoint or keys");
  return { endpoint, keys: { p256dh: keys.p256dh, auth: keys.auth }, area_ids: normalizeAreaIds(areaIds) };
}

// ---------------------------------------------------------------------------------------
// The tambons this device follows, remembered so the onboarding page shows them and the
// app can send them again when it starts (PwaSetup: the browser may renew a subscription).

export const FOLLOWED_AREAS_KEY = "rainburst.followed-areas.v1";

export function loadFollowedAreas(storage: KeyValueStore | null): number[] {
  const value = readJson(storage, FOLLOWED_AREAS_KEY);
  return Array.isArray(value) ? normalizeAreaIds(value) : [];
}

export function saveFollowedAreas(storage: KeyValueStore | null, areaIds: readonly number[]): void {
  writeJson(storage, FOLLOWED_AREAS_KEY, normalizeAreaIds(areaIds));
}

// ---------------------------------------------------------------------------------------
// Flows. Each returns an outcome the page turns into a Thai message; none throws.

/** The browser objects the flows use (the real ones, or fakes in tests). */
export interface PushDevice {
  /** Notification.requestPermission(); must be the first await after the tap on iOS. */
  requestPermission(): Promise<NotificationPermission>;
  /** The service worker's PushManager (navigator.serviceWorker.ready). */
  pushManager(): Promise<Pick<PushManager, "subscribe" | "getSubscription">>;
}

export type EnableOutcome =
  | { status: "on"; endpoint: string; areaIds: number[] }
  | { status: "denied" | "dismissed" | "server-off" | "failed" };

type PushApi = Pick<ApiClient, "subscribePush" | "unsubscribePush" | "sendTestPush">;

/**
 * Ask for permission, subscribe this browser with the server's VAPID key, and save the
 * subscription and tambons on the server. The permission prompt comes first, straight after
 * the tap: iOS refuses it after a network wait. `vapidKey` is asked for only then (the page
 * starts fetching it when it opens); null means the server has push turned off.
 * Subscribing again with the same key returns the same subscription, so this also updates
 * the tambons of a device that is already on.
 */
export async function enablePush(
  api: PushApi,
  device: PushDevice,
  vapidKey: () => Promise<string | null>,
  areaIds: readonly number[],
): Promise<EnableOutcome> {
  let permission: NotificationPermission;
  try {
    permission = await device.requestPermission();
  } catch {
    return { status: "failed" };
  }
  if (permission === "denied") return { status: "denied" };
  if (permission !== "granted") return { status: "dismissed" };
  try {
    const key = await vapidKey();
    if (!key) return { status: "server-off" };
    return await subscribeWithKey(api, device, key, areaIds);
  } catch (error) {
    console.warn("[push] enabling push failed:", error);
    return { status: "failed" };
  }
}

/** The VAPID public key, or null when the server has push turned off (503). */
export async function fetchVapidKey(api: Pick<ApiClient, "getVapidPublicKey">): Promise<string | null> {
  try {
    return (await api.getVapidPublicKey()).public_key;
  } catch (error) {
    if (error instanceof ApiError && error.status === 503) return null;
    throw error;
  }
}

async function subscribeWithKey(
  api: PushApi,
  device: PushDevice,
  vapidKey: string,
  areaIds: readonly number[],
): Promise<EnableOutcome> {
  try {
    const manager = await device.pushManager();
    const key = urlBase64ToUint8Array(vapidKey);
    let subscription = await manager.getSubscription();
    if (subscription && !sameKey(subscription.options?.applicationServerKey ?? null, key)) {
      // Made with an earlier VAPID key: the push service would refuse every push (403).
      await subscription.unsubscribe();
      subscription = null;
    }
    if (!subscription) {
      try {
        subscription = await manager.subscribe({ userVisibleOnly: true, applicationServerKey: key });
      } catch (error) {
        if (error instanceof Error && error.name === "AbortError") return { status: "failed" };
        throw error;
      }
    }
    const body = subscribeBody(subscription.toJSON(), areaIds);
    const saved = await api.subscribePush(body);
    return { status: "on", endpoint: body.endpoint, areaIds: saved.area_ids };
  } catch (error) {
    if (error instanceof ApiError && error.status === 503) return { status: "server-off" };
    console.warn("[push] enabling push failed:", error);
    return { status: "failed" };
  }
}

/**
 * Turn push off: forget the subscription on the server, then in the browser. The browser's
 * subscription is dropped even when the server cannot be reached (it then fails with 404 or
 * 410 at the next push and the server deletes it).
 */
export async function disablePush(api: PushApi, device: Pick<PushDevice, "pushManager">): Promise<"off" | "failed"> {
  try {
    const subscription = await (await device.pushManager()).getSubscription();
    if (!subscription) return "off";
    try {
      await api.unsubscribePush({ endpoint: subscription.endpoint });
    } catch (error) {
      console.warn("[push] server unsubscribe failed:", error);
    }
    await subscription.unsubscribe();
    return "off";
  } catch (error) {
    console.warn("[push] disabling push failed:", error);
    return "failed";
  }
}

/**
 * Send this device's subscription and tambons again when the app starts. Browsers may renew
 * a subscription (new endpoint) without telling the page, and the server deletes one that
 * failed with 404/410; the upsert repairs both. Quiet: it only reports what happened.
 */
export async function resyncSubscription(
  api: Pick<PushApi, "subscribePush">,
  device: Pick<PushDevice, "pushManager">,
  areaIds: readonly number[],
): Promise<"synced" | "skipped" | "failed"> {
  if (areaIds.length === 0) return "skipped";
  try {
    const subscription = await (await device.pushManager()).getSubscription();
    if (!subscription) return "skipped";
    await api.subscribePush(subscribeBody(subscription.toJSON(), areaIds));
    return "synced";
  } catch {
    return "failed";
  }
}

export type TestOutcome =
  | { status: "sent"; sentAt: string }
  | { status: "not-subscribed" | "gone" | "refused" | "server-off" | "failed" };

/** POST /push/test for this device's endpoint; each status the API documents has an outcome. */
export async function sendTestNotification(api: PushApi, endpoint: string): Promise<TestOutcome> {
  try {
    const { sent_at } = await api.sendTestPush({ endpoint });
    return { status: "sent", sentAt: sent_at };
  } catch (error) {
    if (error instanceof ApiError) {
      if (error.status === 404) return { status: "not-subscribed" };
      if (error.status === 410) return { status: "gone" };
      if (error.status === 502) return { status: "refused" };
      if (error.status === 503) return { status: "server-off" };
    }
    console.warn("[push] test notification failed:", error);
    return { status: "failed" };
  }
}

// ---------------------------------------------------------------------------------------
// One shared view of the push state for the header and the onboarding page, so that turning
// push on in one place updates the other at once (used with React's useSyncExternalStore).

export interface PushSnapshot {
  state: PushState;
  /** This browser's push endpoint (needed for acknowledgements and the test push). */
  endpoint: string | null;
}

export const UNKNOWN_PUSH: PushSnapshot = { state: "unknown", endpoint: null };

export interface PushProbe {
  support(): PushSupport;
  permission(): NotificationPermission;
  /** This browser's subscription, or null (also when push is unsupported). */
  subscription(): Promise<Pick<PushSubscription, "endpoint"> | null>;
}

export function createPushStore(probe: PushProbe) {
  let snapshot = UNKNOWN_PUSH;
  const listeners = new Set<() => void>();
  let checking: Promise<PushSnapshot> | null = null;

  function set(next: PushSnapshot) {
    if (next.state === snapshot.state && next.endpoint === snapshot.endpoint) return;
    snapshot = next;
    for (const listener of listeners) listener();
  }

  async function check(): Promise<PushSnapshot> {
    const support = probe.support();
    let subscription: Pick<PushSubscription, "endpoint"> | null = null;
    let permission: NotificationPermission = "default";
    if (support === "supported") {
      permission = probe.permission();
      try {
        subscription = await probe.subscription();
      } catch {
        subscription = null;
      }
    }
    set({ state: pushState(support, permission, subscription !== null), endpoint: subscription?.endpoint ?? null });
    return snapshot;
  }

  return {
    subscribe(listener: () => void) {
      listeners.add(listener);
      return () => listeners.delete(listener);
    },
    getSnapshot: () => snapshot,
    getServerSnapshot: () => UNKNOWN_PUSH,
    /** Ask the browser again (after turning push on or off, or when the page is shown again). */
    refresh(): Promise<PushSnapshot> {
      checking ??= check().finally(() => {
        checking = null;
      });
      return checking;
    },
  };
}

export type PushStore = ReturnType<typeof createPushStore>;

// ---------------------------------------------------------------------------------------
// The real browser.

/** The service worker's PushManager, once the worker is active. */
export async function browserPushManager(): Promise<PushManager> {
  return (await navigator.serviceWorker.ready).pushManager;
}

export const browserPushDevice: PushDevice = {
  requestPermission: () => Notification.requestPermission(),
  pushManager: browserPushManager,
};

let sharedStore: PushStore | null = null;

/** The app's push store (created on first use, in the browser). */
export function pushStore(): PushStore {
  sharedStore ??= createPushStore({
    support: () => pushSupport(browserCapabilities()),
    permission: () => Notification.permission,
    subscription: async () => {
      // `ready` never settles without a registered worker; registration only fails on
      // plain http, where push is impossible anyway.
      const registration = await navigator.serviceWorker.getRegistration("/");
      return registration ? registration.pushManager.getSubscription() : null;
    },
  });
  return sharedStore;
}
