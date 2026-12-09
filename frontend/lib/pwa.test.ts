import { describe, expect, it } from "vitest";

import {
  type BrowserCapabilities,
  detectPlatform,
  formatVersion,
  isAppPath,
  parseSwMessage,
  type Platform,
  pushSupport,
  SW_MESSAGE_SOURCE,
  versionAtLeast,
} from "@/lib/pwa";

const UA = {
  iphone17: "Mozilla/5.0 (iPhone; CPU iPhone OS 17_5 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.5 Mobile/15E148 Safari/604.1",
  iphone163: "Mozilla/5.0 (iPhone; CPU iPhone OS 16_3 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/16.3 Mobile/15E148 Safari/604.1",
  // iOS 26 froze the OS token at 18_6; Safari's Version/ is the real iOS version.
  iphone26: "Mozilla/5.0 (iPhone; CPU iPhone OS 18_6 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/26.1 Mobile/15E148 Safari/604.1",
  // A home-screen app: no Version/ and no Safari/.
  iphoneHomeScreen: "Mozilla/5.0 (iPhone; CPU iPhone OS 16_4 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Mobile/15E148",
  iphoneChrome: "Mozilla/5.0 (iPhone; CPU iPhone OS 17_5 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) CriOS/126.0.6478.54 Mobile/15E148 Safari/604.1",
  iphoneLine: "Mozilla/5.0 (iPhone; CPU iPhone OS 17_5 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Mobile/15E148 Safari Line/14.9.0",
  ipadDesktopMode: "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.4 Safari/605.1.15",
  android: "Mozilla/5.0 (Linux; Android 14; Pixel 7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Mobile Safari/537.36",
  macChrome: "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36",
};

describe("detectPlatform", () => {
  it("reads iOS and its version from Safari", () => {
    expect(detectPlatform(UA.iphone17)).toEqual({ os: "ios", iosVersion: [17, 5], iosBrowser: "safari" });
    expect(detectPlatform(UA.iphone163).iosVersion).toEqual([16, 3]);
  });

  it("prefers Safari's Version/ over the frozen OS token", () => {
    expect(detectPlatform(UA.iphone26).iosVersion).toEqual([26, 1]);
  });

  it("falls back to the OS token in a home-screen app", () => {
    expect(detectPlatform(UA.iphoneHomeScreen)).toEqual({ os: "ios", iosVersion: [16, 4], iosBrowser: "safari" });
  });

  it("tells Safari from other browsers and in-app browsers on iOS", () => {
    expect(detectPlatform(UA.iphoneChrome).iosBrowser).toBe("other");
    expect(detectPlatform(UA.iphoneLine).iosBrowser).toBe("other");
  });

  it("recognises an iPad that presents itself as a Mac by its touch screen", () => {
    expect(detectPlatform(UA.ipadDesktopMode, 5)).toEqual({ os: "ios", iosVersion: [17, 4], iosBrowser: "safari" });
    expect(detectPlatform(UA.ipadDesktopMode, 0).os).toBe("other");
  });

  it("recognises Android and everything else", () => {
    expect(detectPlatform(UA.android)).toEqual({ os: "android", iosVersion: null, iosBrowser: null });
    expect(detectPlatform(UA.macChrome).os).toBe("other");
    expect(detectPlatform("").os).toBe("other");
  });
});

describe("versions", () => {
  it("compares major then minor", () => {
    expect(versionAtLeast([16, 4], [16, 4])).toBe(true);
    expect(versionAtLeast([16, 3], [16, 4])).toBe(false);
    expect(versionAtLeast([17, 0], [16, 4])).toBe(true);
    expect(versionAtLeast([15, 9], [16, 4])).toBe(false);
    expect(formatVersion([16, 3])).toBe("16.3");
  });
});

describe("pushSupport", () => {
  const ios = (version: [number, number] | null): Platform => ({ os: "ios", iosVersion: version, iosBrowser: "safari" });
  const caps = (overrides: Partial<BrowserCapabilities>): BrowserCapabilities => ({
    platform: { os: "android", iosVersion: null, iosBrowser: null },
    standalone: false,
    hasServiceWorker: true,
    hasPushManager: true,
    hasNotification: true,
    ...overrides,
  });

  it("is supported where the browser has service workers, PushManager and Notification", () => {
    expect(pushSupport(caps({}))).toBe("supported");
  });

  it("is unsupported when any of them is missing", () => {
    expect(pushSupport(caps({ hasPushManager: false }))).toBe("unsupported");
    expect(pushSupport(caps({ hasServiceWorker: false }))).toBe("unsupported");
    expect(pushSupport(caps({ hasNotification: false }))).toBe("unsupported");
  });

  it("asks iPhones to install to the home screen first", () => {
    // In a Safari tab iOS has no PushManager; the advice must be "install", not "unsupported".
    expect(pushSupport(caps({ platform: ios([17, 5]), hasPushManager: false }))).toBe("ios-needs-install");
    expect(pushSupport(caps({ platform: ios([17, 5]), standalone: true }))).toBe("supported");
  });

  it("asks for an iOS update below 16.4, installed or not", () => {
    expect(pushSupport(caps({ platform: ios([16, 3]) }))).toBe("ios-too-old");
    expect(pushSupport(caps({ platform: ios([16, 3]), standalone: true }))).toBe("ios-too-old");
    expect(pushSupport(caps({ platform: ios([16, 4]), standalone: true }))).toBe("supported");
  });

  it("does not guess when the iOS version is unknown", () => {
    expect(pushSupport(caps({ platform: ios(null) }))).toBe("ios-needs-install");
    expect(pushSupport(caps({ platform: ios(null), standalone: true, hasPushManager: false }))).toBe("unsupported");
  });
});

describe("service worker messages", () => {
  it("accepts our push and navigate messages", () => {
    expect(parseSwMessage({ source: SW_MESSAGE_SOURCE, kind: "push", payload: { type: "alert", alert_id: 3 } })).toEqual({
      source: SW_MESSAGE_SOURCE,
      kind: "push",
      payload: { type: "alert", alert_id: 3 },
    });
    expect(parseSwMessage({ source: SW_MESSAGE_SOURCE, kind: "navigate", url: "/alerts?alert=3" })?.kind).toBe(
      "navigate",
    );
  });

  it("ignores other messages and navigation away from the app", () => {
    expect(parseSwMessage(null)).toBeNull();
    expect(parseSwMessage("hello")).toBeNull();
    expect(parseSwMessage({ kind: "push", payload: {} })).toBeNull();
    expect(parseSwMessage({ source: SW_MESSAGE_SOURCE, kind: "push" })).toBeNull();
    expect(parseSwMessage({ source: SW_MESSAGE_SOURCE, kind: "navigate", url: "https://evil.test/" })).toBeNull();
    expect(parseSwMessage({ source: SW_MESSAGE_SOURCE, kind: "navigate", url: "//evil.test/" })).toBeNull();
  });

  it("treats only same-app paths as app paths", () => {
    expect(isAppPath("/")).toBe(true);
    expect(isAppPath("/alerts?alert=1")).toBe(true);
    expect(isAppPath("//evil.test")).toBe(false);
    expect(isAppPath("/\\evil.test")).toBe(false);
    expect(isAppPath("javascript:alert(1)")).toBe(false);
    expect(isAppPath("alerts")).toBe(false);
  });
});
