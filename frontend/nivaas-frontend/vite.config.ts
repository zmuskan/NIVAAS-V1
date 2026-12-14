/// <reference types="vitest/config" />
import { defineConfig, loadEnv } from "vite";
import react from "@vitejs/plugin-react";
import tsconfigPaths from "vite-tsconfig-paths";
import path from "path";
import { apiBaseProblem } from "./apiBaseCheck";

// NIVAAS frontend — Vite config
// Path aliases mirror tsconfig.json so imports read as `@/features/search/...`
// instead of brittle relative chains once the feature tree grows.
export default defineConfig(({ command, mode }) => {
  if (command === "build" && mode === "production") {
    // loadEnv also reads VITE_* variables from the environment (Vercel project settings).
    const problem = apiBaseProblem(loadEnv(mode, process.cwd(), "VITE_").VITE_API_BASE_URL);
    if (problem) {
      // Vercel and CI set these; a failed build there leaves the live deployment in place.
      if (process.env.VERCEL || process.env.CI) throw new Error(problem);
      console.warn(`\n[nivaas] ${problem} (local build: continuing)\n`);
    }
  }
  return {
    plugins: [react(), tsconfigPaths()],
    resolve: {
      alias: {
        "@": path.resolve(__dirname, "./src"),
      },
    },
    server: {
      port: 5173,
      strictPort: true,
    },
    test: {
      environment: "jsdom",
      restoreMocks: true,
    },
    build: {
      target: "es2022",
      sourcemap: true,
    },
  };
});
