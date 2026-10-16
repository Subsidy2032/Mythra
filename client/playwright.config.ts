import { defineConfig, devices } from "@playwright/test";

import { API_PORT, API_URL, APP_PORT } from "./e2e/servers";

// End-to-end tests (npm run test:e2e): a browser drives the built app, which talks to a fake API
// (e2e/fake-api.mts). Plain HTTP on localhost; browsers accept the secure session cookie there.
export default defineConfig({
  testDir: "e2e",
  // The tests share the fake API's users, which each one resets.
  workers: 1,
  forbidOnly: !!process.env.CI,
  reporter: process.env.CI ? "list" : [["list"], ["html", { open: "never" }]],
  use: {
    baseURL: `http://localhost:${APP_PORT}`,
    trace: "retain-on-failure",
  },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"] } }],
  webServer: [
    {
      command: "node e2e/fake-api.mts",
      url: `${API_URL}/__health`,
      env: { PORT: String(API_PORT) },
      reuseExistingServer: !process.env.CI,
    },
    {
      // The standalone server of a production build, with its static files, as in the Docker image.
      command: "npm run build && cp -r .next/static .next/standalone/.next/ && node .next/standalone/server.js",
      url: `http://localhost:${APP_PORT}/login`,
      env: { MYTHRA_API_URL: API_URL, PORT: String(APP_PORT), HOSTNAME: "localhost" },
      timeout: 180_000,
      reuseExistingServer: !process.env.CI,
    },
  ],
});
