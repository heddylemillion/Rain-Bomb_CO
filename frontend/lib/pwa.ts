/**
 * The installable app (PWA): which phone this is, whether it runs from the home screen, the
 * browser's install prompt, the service worker (public/sw.js) and the messages it sends to
 * open pages. The decisions are pure functions of what the browser reports, so they are
 * unit-tested without a browser; the small wrappers at the end read the real browser.
 * See docs/adr/007-alerts-and-push.md ("PWA").
 */

export type Os = "ios" | "android" | "other";

export interface Platform {
  os: Os;
  /** [major, minor] on iOS / iPadOS when the user agent says it; otherwise null. */
  iosVersion: readonly [number, number] | null;
  /**
   * On iOS: "safari", or "other" for another browser or an in-app browser (LINE, Facebook)
   * that cannot add the app to the home screen. null elsewhere.
   */
  iosBrowser: "safari" | "other" | null;
}

/** Web Push reached iPhone and iPad in iOS / iPadOS 16.4, for home-screen apps only. */
export const IOS_PUSH_MIN_VERSION: readonly [number, number] = [16, 4];

const IOS_OTHER_BROWSER = /CriOS|FxiOS|EdgiOS|OPiOS|OPT\/|GSA\/|YaBrowser|DuckDuckGo|Line\/|FBAN|FBAV|Instagram|MicroMessenger/;

function versionFrom(match: RegExpMatchArray | null): [number, number] | null {
  if (!match) return null;
  const major = Number(match[1]);
  const minor = Number(match[2] ?? 0);
  return Number.isFinite(major) && Number.isFinite(minor) ? [major, minor] : null;
}

/**
 * Which phone this is, from the user agent and the touch-point count. iPadOS 13+ presents
 * itself as a Mac by default; a "Mac" with a touch screen is an iPad.
 */
export function detectPlatform(userAgent: string, maxTouchPoints = 0): Platform {
  const ios = /iPhone|iPad|iPod/.test(userAgent) || (/Macintosh/.test(userAgent) && maxTouchPoints > 1);
  if (ios) {
    // Safari's Version/x.y is the iOS version; since iOS 26 the "OS x_y" token is frozen,
    // so it is only the fallback (other browsers and home-screen apps have no Version/).
    const iosVersion =
      versionFrom(userAgent.match(/Version\/(\d+)(?:\.(\d+))?/)) ?? versionFrom(userAgent.match(/OS (\d+)[_.](\d+)/));
    return { os: "ios", iosVersion, iosBrowser: IOS_OTHER_BROWSER.test(userAgent) ? "other" : "safari" };
  }
  if (/Android/.test(userAgent)) return { os: "android", iosVersion: null, iosBrowser: null };
  return { os: "other", iosVersion: null, iosBrowser: null };
}

/** Whether `version` is at least `min` ([major, minor]). */
export function versionAtLeast(version: readonly [number, number], min: readonly [number, number]): boolean {
  return version[0] > min[0] || (version[0] === min[0] && version[1] >= min[1]);
}

/** "16.4" */
export function formatVersion(version: readonly [number, number]): string {
  return `${version[0]}.${version[1]}`;
}

/** What the browser reports about itself, for pushSupport(). */
export interface BrowserCapabilities {
  platform: Platform;
  /** Opened from the home screen (display-mode standalone, or navigator.standalone on iOS). */
  standalone: boolean;
  hasServiceWorker: boolean;
  hasPushManager: boolean;
  hasNotification: boolean;
}

/**
 * Whether this browser can receive Web Push, and if not, what the person can do about it:
 * update iOS, install the app to the home screen first (iOS), or use another browser.
 */
export type PushSupport = "supported" | "unsupported" | "ios-needs-install" | "ios-too-old";

export function pushSupport(caps: BrowserCapabilities): PushSupport {
  const { platform } = caps;
  if (platform.os === "ios") {
    if (platform.iosVersion && !versionAtLeast(platform.iosVersion, IOS_PUSH_MIN_VERSION)) return "ios-too-old";
    if (!caps.standalone) return "ios-needs-install";
  }
  if (!caps.hasServiceWorker || !caps.hasPushManager || !caps.hasNotification) return "unsupported";
  return "supported";
}

// ---------------------------------------------------------------------------------------
// Messages from the service worker (public/sw.js) to the open pages.

export const SW_MESSAGE_SOURCE = "rainburst-sw";

/** The push payload as the service worker passed it on (docs/API.md, "Push payload"). */
export interface PushPayload {
  type?: string;
  alert_id?: number;
  tier?: string;
  url?: string;
}

export type SwMessage =
  | { source: typeof SW_MESSAGE_SOURCE; kind: "push"; payload: PushPayload }
  | { source: typeof SW_MESSAGE_SOURCE; kind: "navigate"; url: string };

/** The message if `data` is one of ours, else null (other scripts may post messages too). */
export function parseSwMessage(data: unknown): SwMessage | null {
  if (!data || typeof data !== "object") return null;
  const message = data as Record<string, unknown>;
  if (message.source !== SW_MESSAGE_SOURCE) return null;
  if (message.kind === "push" && message.payload && typeof message.payload === "object") {
    return { source: SW_MESSAGE_SOURCE, kind: "push", payload: message.payload as PushPayload };
  }
  if (message.kind === "navigate" && typeof message.url === "string" && isAppPath(message.url)) {
    return { source: SW_MESSAGE_SOURCE, kind: "navigate", url: message.url };
  }
  return null;
}

/** A path inside this app ("/alerts?alert=1"), never another site ("//evil.test", "https://..."). */
export function isAppPath(url: string): boolean {
  return url.startsWith("/") && !url.startsWith("//") && !url.includes("\\");
}

// ---------------------------------------------------------------------------------------
// Browser wrappers (not unit-tested: they only read what the browser reports).

export const SERVICE_WORKER_URL = "/sw.js";

export function browserPlatform(): Platform {
  return detectPlatform(navigator.userAgent, navigator.maxTouchPoints ?? 0);
}

export function isStandalone(): boolean {
  const iosStandalone = (navigator as Navigator & { standalone?: boolean }).standalone === true;
  return iosStandalone || window.matchMedia?.("(display-mode: standalone)").matches === true;
}

export function browserCapabilities(): BrowserCapabilities {
  return {
    platform: browserPlatform(),
    standalone: isStandalone(),
    hasServiceWorker: "serviceWorker" in navigator,
    hasPushManager: "PushManager" in window,
    hasNotification: "Notification" in window,
  };
}

/**
 * Register public/sw.js for the whole app. `updateViaCache: "none"` makes the browser check
 * for a new version on every load (it is also served with no-cache, next.config.ts).
 * Null where service workers are unavailable or registration fails (e.g. plain http).
 */
export async function registerServiceWorker(): Promise<ServiceWorkerRegistration | null> {
  if (!("serviceWorker" in navigator)) return null;
  try {
    return await navigator.serviceWorker.register(SERVICE_WORKER_URL, { scope: "/", updateViaCache: "none" });
  } catch (error) {
    console.warn("[pwa] service worker registration failed:", error);
    return null;
  }
}

// ---------------------------------------------------------------------------------------
// The browser's install prompt (Chrome and Edge on Android and desktop; never Safari).
// It fires once, early, often before the onboarding page is open: PwaSetup (in the layout)
// keeps it here until the person taps "install".

/** The `beforeinstallprompt` event; not in TypeScript's DOM types. */
export interface InstallPromptEvent extends Event {
  prompt(): Promise<void>;
  readonly userChoice: Promise<{ outcome: "accepted" | "dismissed" }>;
}

let installPrompt: InstallPromptEvent | null = null;
const installListeners = new Set<() => void>();

function notifyInstall() {
  for (const listener of installListeners) listener();
}

/** Keep the browser's install prompt for later; call once, as early as possible. */
export function captureInstallPrompt(): () => void {
  const onPrompt = (event: Event) => {
    event.preventDefault(); // show our own button instead of the browser's mini-infobar
    installPrompt = event as InstallPromptEvent;
    notifyInstall();
  };
  const onInstalled = () => {
    installPrompt = null;
    notifyInstall();
  };
  window.addEventListener("beforeinstallprompt", onPrompt);
  window.addEventListener("appinstalled", onInstalled);
  return () => {
    window.removeEventListener("beforeinstallprompt", onPrompt);
    window.removeEventListener("appinstalled", onInstalled);
  };
}

export function subscribeInstallPrompt(listener: () => void): () => void {
  installListeners.add(listener);
  return () => installListeners.delete(listener);
}

export function hasInstallPrompt(): boolean {
  return installPrompt !== null;
}

/** Show the browser's install dialog. A prompt can be used once. */
export async function promptInstall(): Promise<"accepted" | "dismissed" | "unavailable"> {
  const event = installPrompt;
  if (!event) return "unavailable";
  installPrompt = null;
  notifyInstall();
  await event.prompt();
  return (await event.userChoice).outcome;
}
