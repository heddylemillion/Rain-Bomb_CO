import { expect, test } from "@playwright/test";

import { th } from "./helpers";

/**
 * The installable app: manifest, icons and service worker as a phone's browser fetches them
 * (public/manifest.json, public/icons/, public/sw.js, next.config.ts headers).
 */

interface ManifestIcon {
  src: string;
  sizes: string;
  type: string;
  purpose?: string;
}

test.describe("PWA", () => {
  test("serves a valid web app manifest with working icons", async ({ request }) => {
    const response = await request.get("/manifest.json");
    expect(response.status()).toBe(200);
    expect(response.headers()["content-type"]).toContain("application/manifest+json");
    const manifest = await response.json();
    expect(manifest).toMatchObject({
      name: th.app.title,
      short_name: th.app.shortName,
      description: th.app.description,
      lang: "th",
      start_url: "/",
      scope: "/",
      display: "standalone",
      theme_color: "#0f172a",
    });

    const icons: ManifestIcon[] = manifest.icons;
    expect(icons.map((icon) => `${icon.sizes} ${icon.purpose}`)).toEqual(
      expect.arrayContaining(["192x192 any", "512x512 any", "512x512 maskable"]),
    );
    for (const icon of [...icons, { src: "/icons/apple-touch-icon.png" }, { src: "/icons/badge-96.png" }]) {
      const image = await request.get(icon.src);
      expect(image.status(), icon.src).toBe(200);
      expect(image.headers()["content-type"]).toBe("image/png");
    }
  });

  test("links the manifest and the iPhone home-screen icon from every page", async ({ page }) => {
    for (const path of ["/", "/alerts", "/onboarding"]) {
      await page.goto(path);
      await expect(page.locator('link[rel="manifest"]')).toHaveAttribute("href", "/manifest.json");
      await expect(page.locator('link[rel="apple-touch-icon"]')).toHaveAttribute("href", "/icons/apple-touch-icon.png");
      await expect(page.locator('meta[name="apple-mobile-web-app-title"]')).toHaveAttribute("content", th.app.shortName);
      await expect(page.locator('meta[name="theme-color"]')).toHaveAttribute("content", "#0f172a");
    }
  });

  test("serves the service worker uncached and registers it for the whole app", async ({ page, request }) => {
    const response = await request.get("/sw.js");
    expect(response.status()).toBe(200);
    expect(response.headers()["content-type"]).toContain("javascript");
    expect(response.headers()["cache-control"]).toContain("no-cache");
    const source = await response.text();
    expect(source).toContain('addEventListener("push"');
    expect(source).toContain('addEventListener("notificationclick"');
    expect(source).not.toContain('addEventListener("fetch"');

    await page.goto("/");
    const scope = await page.evaluate(async () => (await navigator.serviceWorker.ready).scope);
    expect(scope).toBe(new URL("/", page.url()).href);
  });
});
