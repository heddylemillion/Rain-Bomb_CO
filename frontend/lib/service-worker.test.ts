/**
 * public/sw.js run in a fake service worker scope (node:vm), and public/manifest.json with
 * its icons. The worker's Thai fallback texts and vibration patterns are copies (it cannot
 * import the app's modules): these tests fail when they drift from messages/th.json and
 * lib/sound.ts.
 */

import { readFileSync } from "node:fs";
import { runInNewContext } from "node:vm";

import { describe, expect, it, vi } from "vitest";

import { SW_MESSAGE_SOURCE } from "@/lib/pwa";
import { VIBRATION } from "@/lib/sound";
import th from "@/messages/th.json";

const PUBLIC = new URL("../public/", import.meta.url);
const SOURCE = readFileSync(new URL("sw.js", PUBLIC), "utf8");

type Listener = (event: unknown) => void;

interface FakeClient {
  url: string;
  focus: ReturnType<typeof vi.fn>;
  postMessage: ReturnType<typeof vi.fn>;
}

function client(url = "https://app.test/"): FakeClient {
  return { url, focus: vi.fn(async () => undefined), postMessage: vi.fn() };
}

function worker(windows: FakeClient[] = []) {
  const listeners = new Map<string, Listener>();
  const shown: Array<{ title: string; options: Record<string, unknown> & { data: Record<string, unknown> } }> = [];
  const opened: string[] = [];
  const self = {
    addEventListener: (type: string, listener: Listener) => listeners.set(type, listener),
    skipWaiting: vi.fn(async () => undefined),
    registration: {
      showNotification: vi.fn(async (title: string, options: (typeof shown)[number]["options"]) => {
        shown.push({ title, options });
      }),
    },
    clients: {
      claim: vi.fn(async () => undefined),
      matchAll: vi.fn(async () => windows),
      openWindow: vi.fn(async (url: string) => {
        opened.push(url);
        return null;
      }),
    },
  };
  runInNewContext(SOURCE, { self, URL, Promise, Number, Array, console });

  async function dispatch(type: string, event: Record<string, unknown>) {
    const pending: Promise<unknown>[] = [];
    const listener = listeners.get(type);
    if (!listener) throw new Error(`no ${type} listener`);
    listener({ ...event, waitUntil: (promise: Promise<unknown>) => pending.push(promise) });
    await Promise.all(pending);
  }

  const push = (payload: unknown) =>
    dispatch("push", {
      data:
        payload === undefined
          ? null
          : {
              json: () => (typeof payload === "string" ? JSON.parse(payload) : payload),
              text: () => (typeof payload === "string" ? payload : JSON.stringify(payload)),
            },
    });

  const click = (data: unknown) => {
    const notification = { data, close: vi.fn() };
    return { notification, done: dispatch("notificationclick", { notification }) };
  };

  return { self, listeners, shown, opened, push, click, dispatch };
}

/** As the backend sends it (docs/API.md, "Push payload"). */
const HIGH = {
  type: "alert",
  alert_id: 12,
  area_id: 990101,
  tier: "high",
  title: "[sim] urgent title",
  body: "[sim] urgent body",
  tag: "alert-12",
  url: "/alerts?alert=12",
  require_interaction: true,
  renotify: false,
  attempt: 1,
  is_simulated: true,
  computed_at: "2026-12-09T10:07:00Z",
};

const MEDIUM = { ...HIGH, alert_id: 9, tier: "medium", tag: "alert-9", url: "/alerts?alert=9", require_interaction: false };

const TEST_PUSH = {
  type: "test",
  title: "test title",
  body: "test body",
  tag: "test",
  url: "/onboarding",
  require_interaction: false,
  renotify: true,
  sent_at: "2026-12-09T10:07:00Z",
};

describe("service worker: lifecycle", () => {
  it("takes over at once on install and activate", async () => {
    const sw = worker();
    await sw.dispatch("install", {});
    await sw.dispatch("activate", {});
    expect(sw.self.skipWaiting).toHaveBeenCalled();
    expect(sw.self.clients.claim).toHaveBeenCalled();
  });

  it("does not answer requests from a cache (no fetch handler)", () => {
    expect(worker().listeners.has("fetch")).toBe(false);
  });
});

describe("service worker: push", () => {
  it("shows an urgent alert that stays until tapped and vibrates hard", async () => {
    const sw = worker();
    await sw.push(HIGH);
    expect(sw.shown).toHaveLength(1);
    const [{ title, options }] = sw.shown;
    expect(title).toBe(HIGH.title);
    expect(options).toMatchObject({
      body: HIGH.body,
      tag: "alert-12",
      requireInteraction: true,
      renotify: false,
      lang: "th",
      icon: "/icons/icon-192.png",
      badge: "/icons/badge-96.png",
    });
    expect(options.vibrate).toEqual([...VIBRATION.high]);
    expect(options.data).toEqual({ url: "/alerts?alert=12", type: "alert", alertId: 12, tier: "high" });
  });

  it("shows an advance alert that does not demand interaction", async () => {
    const sw = worker();
    await sw.push(MEDIUM);
    const [{ options }] = sw.shown;
    expect(options.requireInteraction).toBe(false);
    expect(options.vibrate).toEqual([...VIBRATION.medium]);
    expect(options.tag).toBe("alert-9");
  });

  it("alerts again on a resend with the same tag", async () => {
    const sw = worker();
    await sw.push({ ...HIGH, renotify: true, attempt: 2 });
    expect(sw.shown[0].options).toMatchObject({ tag: "alert-12", renotify: true });
  });

  it("shows the test notification", async () => {
    const sw = worker();
    await sw.push(TEST_PUSH);
    expect(sw.shown[0].title).toBe("test title");
    expect(sw.shown[0].options).toMatchObject({ tag: "test", renotify: true, requireInteraction: false });
    expect(sw.shown[0].options.data.url).toBe("/onboarding");
  });

  it("tells every open page, so the banner appears at once", async () => {
    const windows = [client(), client("https://app.test/area/990101")];
    const sw = worker(windows);
    await sw.push(HIGH);
    for (const window of windows) {
      expect(window.postMessage).toHaveBeenCalledWith({
        source: SW_MESSAGE_SOURCE,
        kind: "push",
        payload: { type: "alert", alert_id: 12, tier: "high", url: "/alerts?alert=12" },
      });
    }
  });

  it("still shows a notification for an empty or non-JSON push, in Thai", async () => {
    const sw = worker();
    await sw.push(undefined);
    expect(sw.shown[0].title).toBe(th.sw.fallbackTitle);
    expect(sw.shown[0].options.body).toBe(th.sw.fallbackBody);
    expect(sw.shown[0].options.tag).toBeTruthy(); // renotify needs a tag

    await sw.push("Test push message from DevTools.");
    expect(sw.shown[1].title).toBe(th.sw.fallbackTitle);
    expect(sw.shown[1].options.body).toBe("Test push message from DevTools.");

    await sw.push("[1, 2]");
    expect(sw.shown[2].title).toBe(th.sw.fallbackTitle);
  });

  it("never links a notification to another site", async () => {
    const sw = worker();
    for (const url of ["https://evil.test/", "//evil.test/x", "/\\evil.test", "javascript:alert(1)", 42]) {
      await sw.push({ ...HIGH, url });
    }
    expect(sw.shown.map((n) => n.options.data.url)).toEqual(Array(5).fill("/alerts"));
  });

  it("shows the notification even when telling the pages fails", async () => {
    const broken = client();
    broken.postMessage.mockImplementation(() => {
      throw new Error("gone");
    });
    const sw = worker([broken]);
    await sw.push(HIGH);
    expect(sw.shown).toHaveLength(1);
  });
});

describe("service worker: tapping a notification", () => {
  it("brings an open window to the front and asks it to open the alert", async () => {
    const open = client();
    const sw = worker([open]);
    const { notification, done } = sw.click({ url: "/alerts?alert=12" });
    await done;
    expect(notification.close).toHaveBeenCalled();
    expect(open.focus).toHaveBeenCalled();
    expect(open.postMessage).toHaveBeenCalledWith({ source: SW_MESSAGE_SOURCE, kind: "navigate", url: "/alerts?alert=12" });
    expect(sw.opened).toEqual([]);
  });

  it("opens the app when no window is open", async () => {
    const sw = worker();
    await sw.click({ url: "/alerts?alert=12" }).done;
    expect(sw.opened).toEqual(["/alerts?alert=12"]);
  });

  it("opens a window when the browser refuses to focus one", async () => {
    const stubborn = client();
    stubborn.focus.mockRejectedValue(new Error("not allowed"));
    const sw = worker([stubborn]);
    await sw.click({ url: "/onboarding" }).done;
    expect(sw.opened).toEqual(["/onboarding"]);
  });

  it("opens the alert list for a notification without a usable link", async () => {
    const sw = worker();
    await sw.click(undefined).done;
    await sw.click({ url: "https://evil.test/" }).done;
    expect(sw.opened).toEqual(["/alerts", "/alerts"]);
  });
});

// ---------------------------------------------------------------------------------------

interface ManifestIcon {
  src: string;
  sizes: string;
  type: string;
  purpose?: string;
}

const manifest = JSON.parse(readFileSync(new URL("manifest.json", PUBLIC), "utf8")) as {
  name: string;
  short_name: string;
  description: string;
  lang: string;
  start_url: string;
  scope: string;
  display: string;
  theme_color: string;
  background_color: string;
  icons: ManifestIcon[];
};

/** Width and height from a PNG's IHDR chunk. */
function pngSize(path: URL): { width: number; height: number } {
  const data = readFileSync(path);
  expect(data.subarray(0, 8)).toEqual(Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]));
  expect(data.subarray(12, 16).toString("ascii")).toBe("IHDR");
  return { width: data.readUInt32BE(16), height: data.readUInt32BE(20) };
}

describe("manifest.json", () => {
  it("names the app with the texts in messages/th.json", () => {
    expect(manifest.name).toBe(th.app.title);
    expect(manifest.short_name).toBe(th.app.shortName);
    expect(manifest.description).toBe(th.app.description);
    expect(manifest.lang).toBe("th");
  });

  it("opens standalone at the map", () => {
    expect(manifest.start_url).toBe("/");
    expect(manifest.scope).toBe("/");
    expect(manifest.display).toBe("standalone");
    expect(manifest.theme_color).toMatch(/^#[0-9a-f]{6}$/);
    expect(manifest.background_color).toMatch(/^#[0-9a-f]{6}$/);
  });

  it("has 192 and 512 px icons, also maskable, that exist at their declared size", () => {
    const has = (size: string, purpose: string) =>
      manifest.icons.some((icon) => icon.sizes === size && (icon.purpose ?? "any").split(" ").includes(purpose));
    expect(has("192x192", "any")).toBe(true);
    expect(has("512x512", "any")).toBe(true);
    expect(has("512x512", "maskable")).toBe(true);
    for (const icon of manifest.icons) {
      expect(icon.type).toBe("image/png");
      const [width, height] = icon.sizes.split("x").map(Number);
      expect(pngSize(new URL(`.${icon.src}`, PUBLIC))).toEqual({ width, height });
    }
  });

  it("is accompanied by the 180 px Apple touch icon and the notification badge", () => {
    expect(pngSize(new URL("icons/apple-touch-icon.png", PUBLIC))).toEqual({ width: 180, height: 180 });
    expect(pngSize(new URL("icons/badge-96.png", PUBLIC))).toEqual({ width: 96, height: 96 });
  });
});
