import { expect, type Page, test } from "@playwright/test";

import { E2E_VAPID_PUBLIC_KEY } from "./fixtures.mjs";
import { centre, expectClearlyVisible, expectNoSmallTapTargets, th, UNFILLED } from "./helpers";
import {
  audioLog,
  pretendStandalone,
  pushArrives,
  pushLog,
  recordRequests,
  STUB_ENDPOINT,
  STUB_KEYS,
  stubAudio,
  stubNotifications,
  stubPush,
  stubVibrate,
} from "./pwa-helpers";

/**
 * The onboarding page (components/Onboarding.tsx): install, choose tambons and turn
 * notifications on, test. The iPhone tests run in the "iphone-13" project (an iPhone user
 * agent in Chromium), the Android ones in "pixel-7". Push itself is stubbed: headless
 * Chromium cannot reach a real push service (e2e/pwa-helpers.ts).
 */

const IOS_16_3 =
  "Mozilla/5.0 (iPhone; CPU iPhone OS 16_3 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/16.3 Mobile/15E148 Safari/604.1";

const step = (page: Page, name: "install" | "enable" | "test") => page.getByTestId(`step-${name}`);
const areaBox = (page: Page, id: number) => page.locator(`input[data-area-id="${id}"]`);

async function openOnboarding(page: Page) {
  await page.goto("/onboarding");
  await expect(page.getByTestId("onboarding-steps")).toBeVisible();
}

function onlyOn(project: "iphone-13" | "pixel-7") {
  test.beforeEach(({}, testInfo) => {
    test.skip(testInfo.project.name !== project, `${project} only`);
  });
}

test.describe("onboarding on an iPhone", () => {
  onlyOn("iphone-13");

  test("explains how to add the app to the home screen before notifications", async ({ page }) => {
    await openOnboarding(page);
    await expect(page.getByTestId("onboarding-steps")).toHaveAttribute("data-os", "ios");

    const install = step(page, "install");
    await expect(install.getByTestId("install-ios")).toContainText(th.onboarding.install.iosBody);
    const steps = install.getByTestId("ios-steps").locator("li");
    await expect(steps).toHaveCount(4);
    await expect(steps.nth(0)).toContainText(th.onboarding.install.iosStep1);
    await expect(steps.nth(1)).toContainText(th.onboarding.install.iosStep2);
    await expect(steps.nth(1).locator('[data-icon="share"]')).toHaveCount(1);
    await expect(steps.nth(2)).toContainText(th.onboarding.install.iosStep3);
    await expect(steps.nth(2).locator('[data-icon="add-to-home"]')).toHaveCount(1);
    await expect(steps.nth(3)).toContainText(th.onboarding.install.iosStep4);
    await expect(install.getByTestId("ios-version-note")).toHaveText(th.onboarding.install.iosVersionNote);
    await centre(steps.nth(2));
    await expectClearlyVisible(steps.nth(2));

    // Notifications wait for the home-screen app; the header says so too.
    await expect(step(page, "enable").getByTestId("enable-blocked")).toHaveText(th.onboarding.enable.needsInstall);
    await expect(step(page, "test").getByTestId("test-needs-subscription")).toBeVisible();
    await expect(page.getByTestId("push-status")).toHaveAttribute("data-state", "ios-needs-install");
    await expect(page.getByTestId("push-status")).toContainText(th.pushStatus.iosNeedsInstall);

    await expect(page.locator("main")).not.toContainText(UNFILLED);
    await expectNoSmallTapTargets(page);
  });

  test.describe("below iOS 16.4", () => {
    test.use({ userAgent: IOS_16_3 });

    test("says to update iOS first", async ({ page }) => {
      await openOnboarding(page);
      await expect(page.getByTestId("ios-too-old")).toHaveText(
        th.onboarding.install.iosTooOld.replace("{version}", "16.3"),
      );
      await expect(step(page, "enable").getByTestId("enable-blocked")).toHaveText(th.onboarding.enable.tooOld);
      await expect(page.getByTestId("push-status")).toHaveAttribute("data-state", "ios-too-old");
    });
  });

  test("opened from the home screen, turns notifications on", async ({ page }) => {
    await stubNotifications(page, "granted");
    await pretendStandalone(page);
    await stubPush(page);
    await openOnboarding(page);
    await expect(step(page, "install").getByTestId("install-done")).toHaveText(th.onboarding.install.installed);
    await expect(step(page, "install")).toHaveAttribute("data-done", "true");

    await areaBox(page, 990101).check();
    await step(page, "enable").getByTestId("enable-button").click();
    await expect(step(page, "enable").getByTestId("enable-message")).toHaveAttribute("data-tone", "ok");
    await expect(page.getByTestId("push-status")).toHaveAttribute("data-state", "on");
  });
});

test.describe("onboarding on Android", () => {
  onlyOn("pixel-7");

  test("offers Chrome's install prompt when it is available", async ({ page }) => {
    await openOnboarding(page);
    const install = step(page, "install");
    await expect(install.getByTestId("install-android")).toContainText(th.onboarding.install.androidBody);
    await expect(install).toContainText(th.onboarding.install.androidManual);
    await expect(install.getByTestId("install-button")).toHaveCount(0);

    // Chrome decides the app is installable and offers its prompt.
    await page.evaluate(() => {
      const event = new Event("beforeinstallprompt", { cancelable: true }) as Event & {
        prompt: () => Promise<void>;
        userChoice: Promise<{ outcome: string }>;
      };
      event.prompt = async () => {
        (window as unknown as { __prompted: boolean }).__prompted = true;
      };
      Object.defineProperty(event, "userChoice", { value: Promise.resolve({ outcome: "accepted" }) });
      window.dispatchEvent(event);
    });
    const button = install.getByTestId("install-button");
    await centre(button);
    await expectClearlyVisible(button);
    await button.click();
    expect(await page.evaluate(() => (window as unknown as { __prompted?: boolean }).__prompted)).toBe(true);
    await expect(install.getByTestId("install-message")).toHaveText(th.onboarding.install.installAccepted);
    await expect(install.getByTestId("install-button")).toHaveCount(0); // a prompt works once
  });

  test("turns notifications on for the chosen tambons, then sends a test", async ({ page }) => {
    await stubNotifications(page, "granted");
    await stubPush(page);
    const subscribes = await recordRequests(page, "**/api/v1/push/subscribe");
    const tests = await recordRequests(page, "**/api/v1/push/test");
    await openOnboarding(page);
    await expect(step(page, "test").getByTestId("test-needs-subscription")).toBeVisible();

    await areaBox(page, 990102).check();
    const enable = step(page, "enable").getByTestId("enable-button");
    await expect(enable).toHaveText(th.onboarding.enable.button);
    await enable.click();

    const message = step(page, "enable").getByTestId("enable-message");
    await expect(message).toHaveAttribute("data-tone", "ok");
    await expect(message).toHaveText(th.onboarding.enable.on.replace("{areas}", "ตำบลสมมติสอง"));
    expect(subscribes).toEqual([
      { method: "POST", path: "/api/v1/push/subscribe", body: { endpoint: STUB_ENDPOINT, keys: STUB_KEYS, area_ids: [990102] } },
    ]);
    // Subscribed with the server's VAPID key, for visible notifications only.
    const keyBytes = Buffer.from(E2E_VAPID_PUBLIC_KEY, "base64url").length;
    expect((await pushLog(page)).subscribe).toEqual([{ userVisibleOnly: true, keyBytes }]);
    await expect(page.getByTestId("push-status")).toHaveAttribute("data-state", "on");
    await expect(page.getByTestId("push-status")).toContainText(th.pushStatus.on);
    await expect(step(page, "enable")).toHaveAttribute("data-done", "true");

    // Step 3: the test notification goes to this subscription only.
    const testButton = step(page, "test").getByTestId("test-button");
    await centre(testButton);
    await expectClearlyVisible(testButton);
    await testButton.click();
    await expect(step(page, "test").getByTestId("test-message")).toHaveText(
      th.onboarding.test.sent.replace("{time}", "17:07"),
    );
    expect(tests).toEqual([{ method: "POST", path: "/api/v1/push/test", body: { endpoint: STUB_ENDPOINT } }]);
    await pushArrives(page, { type: "test", url: "/onboarding" });
    await expect(step(page, "test").getByTestId("test-received")).toHaveText(th.onboarding.test.received);
    await expect(step(page, "test")).toHaveAttribute("data-done", "true");

    // The device remembers its tambons.
    await page.reload();
    await expect(step(page, "enable").getByTestId("enable-on")).toContainText("ตำบลสมมติสอง");
    await expect(areaBox(page, 990102)).toBeChecked();
    await expect(step(page, "enable").getByTestId("enable-button")).toHaveText(th.onboarding.enable.update);
    await expectNoSmallTapTargets(page);
  });

  test("turns notifications off", async ({ page }) => {
    await stubNotifications(page, "granted");
    await stubPush(page);
    const requests = await recordRequests(page, "**/api/v1/push/subscribe");
    await openOnboarding(page);
    await areaBox(page, 990101).check();
    await step(page, "enable").getByTestId("enable-button").click();
    await expect(page.getByTestId("push-status")).toHaveAttribute("data-state", "on");

    await step(page, "enable").getByTestId("disable-button").click();
    await expect(step(page, "enable").getByTestId("enable-message")).toHaveText(th.onboarding.enable.off);
    await expect(page.getByTestId("push-status")).toHaveAttribute("data-state", "off");
    expect(requests.map((request) => request.method)).toEqual(["POST", "DELETE"]);
    expect(requests[1].body).toEqual({ endpoint: STUB_ENDPOINT });
    expect((await pushLog(page)).unsubscribed).toBe(1);
  });

  test("asks for a tambon first", async ({ page }) => {
    await stubNotifications(page, "granted");
    await stubPush(page);
    const requests = await recordRequests(page, "**/api/v1/push/subscribe");
    await openOnboarding(page);
    await step(page, "enable").getByTestId("enable-button").click();
    await expect(step(page, "enable").getByTestId("enable-message")).toHaveText(th.onboarding.enable.noAreaChosen);
    expect(requests).toEqual([]);
  });

  test("explains how to unblock notifications that were refused", async ({ page }) => {
    await stubNotifications(page, "denied");
    await stubPush(page);
    await openOnboarding(page);
    await areaBox(page, 990101).check();
    await step(page, "enable").getByTestId("enable-button").click();
    await expect(step(page, "enable").getByTestId("enable-message")).toHaveText(th.onboarding.enable.denied);
    await expect(page.getByTestId("push-status")).toHaveAttribute("data-state", "blocked");
  });

  test("says when the server is not ready to send notifications", async ({ page }) => {
    await stubNotifications(page, "granted");
    await stubPush(page);
    await page.route("**/api/v1/push/vapid-public-key", (route) =>
      route.fulfill({ status: 503, json: { detail: "Web Push is not configured" } }),
    );
    await openOnboarding(page);
    await areaBox(page, 990101).check();
    await step(page, "enable").getByTestId("enable-button").click();
    await expect(step(page, "enable").getByTestId("enable-message")).toHaveText(th.onboarding.enable.serverOff);
    await expect(page.getByTestId("push-status")).not.toHaveAttribute("data-state", "on");
  });
});

test.describe("onboarding on any phone", () => {
  test("tests the siren and vibration from a tap", async ({ page }) => {
    await stubAudio(page);
    await stubVibrate(page);
    await openOnboarding(page);
    await step(page, "test").getByTestId("sound-test-button").click();
    await expect(step(page, "test").getByTestId("sound-message")).toHaveText(
      th.onboarding.test.soundPlaying.replace("{seconds}", "3"),
    );
    expect(await audioLog(page)).toMatchObject({ running: true });
  });

  test("is reached from the notification status in the header", async ({ page }) => {
    await page.goto("/");
    await page.getByTestId("push-status").click();
    await expect(page).toHaveURL(/\/onboarding$/);
    await expect(page.getByRole("heading", { level: 1 })).toHaveText(th.onboarding.title);
  });
});
