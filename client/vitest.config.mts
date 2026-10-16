import { fileURLToPath } from "node:url";

import { defineConfig } from "vitest/config";

const path = (relative: string) => fileURLToPath(new URL(relative, import.meta.url));

// Unit tests (npm test). The end-to-end tests in e2e/ run with Playwright (npm run test:e2e).
export default defineConfig({
  resolve: {
    alias: {
      "@": path("./src"),
      // server-only throws when imported outside a React server build; the tests are server code too.
      "server-only": path("./src/test/empty.ts"),
    },
  },
  test: {
    include: ["src/**/*.test.ts"],
    environment: "node",
    env: { MYTHRA_API_URL: "http://api.test" },
  },
});
