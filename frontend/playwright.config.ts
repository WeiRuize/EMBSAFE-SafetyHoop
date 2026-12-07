import { defineConfig } from "@playwright/test";

export default defineConfig({
  testDir: "./tests",
  workers: 1,
  use: {
    baseURL: "http://127.0.0.1:18766",
    launchOptions: { executablePath: process.env.DASHBOARD_TEST_BROWSER },
  },
  webServer: {
    command: "python3 -m safetyhoop --host 127.0.0.1 --port 18766",
    cwd: "..",
    url: "http://127.0.0.1:18766",
    reuseExistingServer: false,
  },
});
