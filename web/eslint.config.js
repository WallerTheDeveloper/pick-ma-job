import js from "@eslint/js"
import globals from "globals"
import reactHooks from "eslint-plugin-react-hooks"
import reactRefresh from "eslint-plugin-react-refresh"
import tseslint from "typescript-eslint"
import { defineConfig, globalIgnores } from "eslint/config"

export default defineConfig([
  globalIgnores(["build", ".react-router", "test-results", "playwright-report"]),
  {
    files: ["**/*.{ts,tsx}"],
    extends: [
      js.configs.recommended,
      tseslint.configs.recommended,
      reactHooks.configs.flat["recommended-latest"],
      reactRefresh.configs.vite,
      {
        rules: {
          // shadcn components export their variants beside the component. React
          // Router handles fast refresh for the route module exports itself.
          "react-refresh/only-export-components": [
            "warn",
            { allowConstantExport: true, allowExportNames: ["meta", "links", "clientLoader", "clientAction"] },
          ],
        },
      },
    ],
    languageOptions: {
      ecmaVersion: 2022,
      globals: globals.browser,
    },
  },
])
