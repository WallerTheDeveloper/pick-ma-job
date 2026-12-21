import { defineConfig, devices } from "@playwright/test"

const baseURL = "http://127.0.0.1:4173"

// Tests the static build: run `npm run build` first.
export default defineConfig({
  testDir: "./tests/e2e",
  forbidOnly: !!process.env.CI,
  use: { baseURL },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"] } }],
  webServer: {
    command: "npm run preview",
    // sirv prefers these variables over its flags, so a PORT in the shell would move the server.
    env: { HOST: "127.0.0.1", PORT: "4173" },
    url: baseURL,
    reuseExistingServer: false,
  },
})
