import { defineConfig, devices } from "@playwright/test";

/**
 * End-to-end tests on phone-sized screens (`pnpm test:e2e`). They need no database, backend
 * or internet: Next.js runs against e2e/mock-api.mjs, which serves typed fixtures and a blank
 * map style. Only Chromium is installed (`pnpm exec playwright install chromium`), so the
 * iPhone project uses the iPhone 13 screen, touch and user agent in Chromium.
 */

const APP_PORT = 3100;
const MOCK_PORT = 3101;
const MOCK_URL = `http://localhost:${MOCK_PORT}`;

export default defineConfig({
  testDir: "./e2e",
  timeout: 60_000,
  expect: { timeout: 15_000 },
  fullyParallel: true,
  forbidOnly: !!process.env.CI,
  reporter: [["list"]],
  outputDir: "test-results",
  use: {
    baseURL: `http://localhost:${APP_PORT}`,
    trace: "retain-on-failure",
    // Software WebGL, so MapLibre can draw in headless Chromium.
    launchOptions: { args: ["--use-angle=swiftshader", "--enable-unsafe-swiftshader"] },
  },
  projects: [
    { name: "pixel-7", use: { ...devices["Pixel 7"] } },
    { name: "iphone-13", use: { ...devices["iPhone 13"], browserName: "chromium" } },
  ],
  webServer: [
    {
      command: "node e2e/mock-api.mjs",
      url: `${MOCK_URL}/health`,
      env: { MOCK_API_PORT: String(MOCK_PORT) },
      reuseExistingServer: false,
    },
    {
      command: `pnpm exec next dev --port ${APP_PORT}`,
      url: `http://localhost:${APP_PORT}/api/v1/risk/latest`,
      env: {
        BACKEND_INTERNAL_URL: MOCK_URL,
        NEXT_PUBLIC_MAP_STYLE_URL: `${MOCK_URL}/map-style.json`,
        // Its own build directory, so it does not clash with a `pnpm dev` already running.
        NEXT_DIST_DIR: ".next-e2e",
        NEXT_TELEMETRY_DISABLED: "1",
      },
      timeout: 180_000,
      reuseExistingServer: false,
    },
  ],
});
