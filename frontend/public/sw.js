/*
 * Rain Burst service worker: shows Web Push notifications and opens the app when one is
 * tapped (docs/adr/007-alerts-and-push.md, "PWA"). The payload is the backend's contract in
 * docs/API.md ("Push payload"); its texts come from the reviewed action templates.
 *
 * It has no fetch handler on purpose: every page and API request goes to the network, so a
 * warning page never shows an old score from a cache, and /ping (components/AutoRefresh.tsx)
 * always reaches the server. Served with no-cache (next.config.ts), so phones pick up a new
 * version on their next visit. lib/service-worker.test.ts runs this file in a fake worker.
 */

const SOURCE = "rainburst-sw";

// Copies of messages/th.json "sw" (a service worker cannot import the app's messages);
// lib/service-worker.test.ts fails when they differ.
const TEXT = {
  fallbackTitle: "เตือนภัยฝนระเบิด",
  fallbackBody: "มีการแจ้งเตือนใหม่ แตะเพื่อเปิดแอป",
};

// The same patterns as lib/sound.ts VIBRATION (checked by the same test).
const VIBRATION = {
  high: [500, 200, 500, 200, 500, 600, 500, 200, 500, 200, 500],
  medium: [200, 100, 200],
};

const ICON = "/icons/icon-192.png";
const BADGE = "/icons/badge-96.png";
const DEFAULT_URL = "/alerts";
const DEFAULT_TAG = "rainburst";

self.addEventListener("install", (event) => {
  event.waitUntil(self.skipWaiting());
});

self.addEventListener("activate", (event) => {
  event.waitUntil(self.clients.claim());
});

function text(value) {
  return typeof value === "string" ? value.trim() : "";
}

/** A path inside this app, or `fallback`: a push can never send the person to another site. */
function appPath(url, fallback) {
  return typeof url === "string" && url.startsWith("/") && !url.startsWith("//") && !url.includes("\\")
    ? url
    : fallback;
}

/** The push's JSON; a push that is not JSON (e.g. from DevTools) becomes its text as the body. */
function readPayload(data) {
  if (!data) return {};
  try {
    const value = data.json();
    return value && typeof value === "object" && !Array.isArray(value) ? value : {};
  } catch {
    try {
      return { body: data.text() };
    } catch {
      return {};
    }
  }
}

/** The notification for a payload. */
function notificationFor(payload) {
  const tier = payload.tier === "high" || payload.tier === "medium" ? payload.tier : null;
  const title = text(payload.title);
  const body = text(payload.body);
  return {
    title: title || TEXT.fallbackTitle,
    options: {
      body: body || (title ? "" : TEXT.fallbackBody),
      tag: text(payload.tag) || DEFAULT_TAG,
      // A resend replaces the notification with the same tag and must alert again.
      renotify: payload.renotify === true,
      // Urgent alerts stay on screen until tapped (where the platform allows it).
      requireInteraction: payload.require_interaction === true,
      vibrate: tier === "high" ? VIBRATION.high : VIBRATION.medium,
      icon: ICON,
      badge: BADGE,
      lang: "th",
      dir: "auto",
      data: {
        url: appPath(payload.url, DEFAULT_URL),
        type: text(payload.type) || null,
        alertId: Number.isInteger(payload.alert_id) ? payload.alert_id : null,
        tier,
      },
    },
  };
}

async function windowClients() {
  return self.clients.matchAll({ type: "window", includeUncontrolled: true });
}

/** Tell the open pages, so the alert banner appears at once instead of at its next poll. */
async function tellPages(payload) {
  const message = {
    source: SOURCE,
    kind: "push",
    payload: {
      type: text(payload.type) || null,
      alert_id: Number.isInteger(payload.alert_id) ? payload.alert_id : null,
      tier: text(payload.tier) || null,
      url: appPath(payload.url, DEFAULT_URL),
    },
  };
  for (const client of await windowClients()) client.postMessage(message);
}

self.addEventListener("push", (event) => {
  const payload = readPayload(event.data);
  const { title, options } = notificationFor(payload);
  // Browsers require a visible notification for every push (userVisibleOnly).
  event.waitUntil(
    Promise.all([self.registration.showNotification(title, options), tellPages(payload).catch(() => undefined)]),
  );
});

/** Bring the app to the front on `url`: reuse an open window, or open one. */
async function openApp(url) {
  const [client] = await windowClients();
  if (client) {
    try {
      await client.focus();
      // The page navigates itself (components/PwaSetup.tsx), keeping the app loaded.
      client.postMessage({ source: SOURCE, kind: "navigate", url });
      return;
    } catch {
      // Some browsers refuse to focus; open a window instead.
    }
  }
  await self.clients.openWindow(url);
}

self.addEventListener("notificationclick", (event) => {
  event.notification.close();
  const data = event.notification.data || {};
  event.waitUntil(openApp(appPath(data.url, DEFAULT_URL)));
});
