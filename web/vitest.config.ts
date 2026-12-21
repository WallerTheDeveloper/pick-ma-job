import { defineConfig } from "vitest/config"

// Separate from vite.config.ts: the React Router plugin doesn't run under Vitest.
export default defineConfig({
  resolve: { tsconfigPaths: true },
  test: {
    environment: "happy-dom",
    globals: true,
    include: ["app/**/*.test.{ts,tsx}"],
    setupFiles: ["./tests/setup.ts"],
  },
})
