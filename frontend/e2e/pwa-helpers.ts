/**
 * Browser stand-ins for the PWA tests. Headless Chromium cannot reach a real push service,
 * has no ringer or vibration motor, and is never "installed", so these replace exactly those
 * browser objects (before the page's own scripts run) and record what the app did with them.
 * Everything else (service worker, Next.js, the /api/v1 rewrite, the mock API) is real.
 */

import type { Page } from "@playwright/test";

import { ALERTS_HEADER } from "./fixtures.mjs";

/** What the push stub hands out as this browser's subscription. */
export const STUB_ENDPOINT = "https://fcm.googleapis.com/fcm/send/e2e-device";
export const STUB_KEYS = { p256dh: "BE2E-p256dh", auth: "e2e-auth" };

/** Serve the alerts in force (e2e/fixtures.mts ACTIVE_ALERTS) to this page's API calls. */
export async function showAlerts(page: Page) {
  await page.route("**/api/v1/**", (route) =>
    route.fallback({ headers: { ...route.request().headers(), [ALERTS_HEADER]: "on" } }),
  );
}

export interface RecordedRequest {
  method: string;
  path: string;
  body: unknown;
}

/** Record the requests matching `pattern` (they still go to the server). */
export async function recordRequests(page: Page, pattern: string): Promise<RecordedRequest[]> {
  const requests: RecordedRequest[] = [];
  await page.route(pattern, async (route) => {
    const request = route.request();
    requests.push({ method: request.method(), path: new URL(request.url()).pathname, body: request.postDataJSON() });
    await route.fallback();
  });
  return requests;
}

/**
 * PushManager that subscribes without a push service: subscribe() returns a subscription with
 * STUB_ENDPOINT and STUB_KEYS (kept for the browser session), and records its options.
 */
export async function stubPush(page: Page) {
  await page.addInitScript(
    ({ endpoint, keys }) => {
      const log = { subscribe: [] as Array<{ userVisibleOnly: boolean; keyBytes: number }>, unsubscribed: 0 };
      (window as unknown as { __push: typeof log }).__push = log;
      const subscription = () => ({
        endpoint,
        expirationTime: null,
        options: { userVisibleOnly: true, applicationServerKey: null },
        toJSON: () => ({ endpoint, expirationTime: null, keys }),
        unsubscribe: async () => {
          sessionStorage.removeItem("e2e-push");
          log.unsubscribed += 1;
          return true;
        },
      });
      PushManager.prototype.subscribe = async function (options?: PushSubscriptionOptionsInit) {
        const key = options?.applicationServerKey as Uint8Array | undefined;
        log.subscribe.push({ userVisibleOnly: options?.userVisibleOnly === true, keyBytes: key?.byteLength ?? 0 });
        sessionStorage.setItem("e2e-push", "1");
        return subscription() as unknown as PushSubscription;
      };
      PushManager.prototype.getSubscription = async function () {
        return sessionStorage.getItem("e2e-push") ? (subscription() as unknown as PushSubscription) : null;
      };
    },
    { endpoint: STUB_ENDPOINT, keys: STUB_KEYS },
  );
}

export async function pushLog(page: Page) {
  return page.evaluate(
    () => (window as unknown as { __push: { subscribe: Array<{ userVisibleOnly: boolean; keyBytes: number }>; unsubscribed: number } }).__push,
  );
}

/**
 * Notification permission as a phone keeps it: "default" until the prompt is answered with
 * `answer`, then that, for the rest of the browser session. (Headless Chromium reports
 * "denied" even after context.grantPermissions, so the real one cannot be used.)
 */
export async function stubNotifications(page: Page, answer: NotificationPermission) {
  await page.addInitScript((value) => {
    const key = "e2e-notification-permission";
    Object.defineProperty(Notification, "permission", {
      configurable: true,
      get: () => sessionStorage.getItem(key) ?? "default",
    });
    Notification.requestPermission = async () => {
      sessionStorage.setItem(key, value);
      return value;
    };
  }, answer);
}

/** Opened from the home screen (iOS navigator.standalone). */
export async function pretendStandalone(page: Page) {
  await page.addInitScript(() => {
    Object.defineProperty(Navigator.prototype, "standalone", { configurable: true, get: () => true });
  });
}

export interface AudioLog {
  contexts: number;
  started: number;
  stopped: number;
  running: boolean;
}

/**
 * A silent AudioContext that follows Chrome's autoplay rule: it only starts when resumed
 * during or right after a real tap, so the "turn on sound" path is exercised. (Not
 * navigator.userActivation: Playwright's page.evaluate() counts as one.)
 */
export async function stubAudio(page: Page) {
  await page.addInitScript(() => {
    const log = { contexts: 0, started: 0, stopped: 0, running: false };
    (window as unknown as { __audio: typeof log }).__audio = log;
    let lastTap = -Infinity;
    for (const type of ["pointerdown", "click", "keydown"]) {
      window.addEventListener(type, (event) => {
        if (event.isTrusted) lastTap = performance.now();
      }, { capture: true });
    }
    class Param {
      value = 0;
      setValueAtTime() {
        return this;
      }
      linearRampToValueAtTime() {
        return this;
      }
      cancelScheduledValues() {
        return this;
      }
    }
    class AudioNodeStub {
      connect(target: unknown) {
        return target;
      }
    }
    class Oscillator extends AudioNodeStub {
      type = "sine";
      frequency = new Param();
      start() {
        log.started += 1;
      }
      stop() {
        log.stopped += 1;
      }
    }
    class Gain extends AudioNodeStub {
      gain = new Param();
    }
    class SilentAudioContext {
      state = "suspended";
      currentTime = 0;
      destination = new AudioNodeStub();
      constructor() {
        log.contexts += 1;
      }
      createOscillator() {
        return new Oscillator();
      }
      createGain() {
        return new Gain();
      }
      async resume() {
        if (performance.now() - lastTap < 1000) {
          this.state = "running";
          log.running = true;
        }
      }
    }
    (window as unknown as { AudioContext: unknown }).AudioContext = SilentAudioContext;
  });
}

export async function audioLog(page: Page): Promise<AudioLog> {
  return page.evaluate(() => (window as unknown as { __audio: AudioLog }).__audio);
}

/** navigator.vibrate that records each pattern (headless Chromium has no motor). */
export async function stubVibrate(page: Page) {
  await page.addInitScript(() => {
    const patterns: number[][] = [];
    (window as unknown as { __vibrations: number[][] }).__vibrations = patterns;
    Object.defineProperty(Navigator.prototype, "vibrate", {
      configurable: true,
      value: (pattern: number | number[]) => {
        patterns.push(Array.isArray(pattern) ? [...pattern] : [pattern]);
        return true;
      },
    });
  });
}

export async function vibrations(page: Page): Promise<number[][]> {
  return page.evaluate(() => (window as unknown as { __vibrations: number[][] }).__vibrations);
}

/** As if the service worker had received a push (it posts this to the open pages). */
export async function pushArrives(page: Page, payload: Record<string, unknown>) {
  await page.evaluate((data) => {
    navigator.serviceWorker.dispatchEvent(new MessageEvent("message", { data }));
  }, { source: "rainburst-sw", kind: "push", payload });
}

/** Remember on this device, before the page loads, what an earlier visit stored. */
export async function deviceRemembers(page: Page, entries: Record<string, unknown>) {
  await page.addInitScript((values) => {
    for (const [key, value] of Object.entries(values)) localStorage.setItem(key, JSON.stringify(value));
  }, entries);
}
