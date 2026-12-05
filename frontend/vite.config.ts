import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { loadEnv } from "vite";
import { defineConfig } from "vitest/config";
import { normalizeApiBase } from "./src/services/apiBase.ts";

// In development the API runs on :8000; the proxy keeps requests same-origin (no CORS needed).
export default defineConfig(({ mode }) => {
  // Fail the build, not the browser, when VITE_API_BASE_URL is malformed (empty is fine).
  normalizeApiBase(loadEnv(mode, process.cwd(), "VITE_").VITE_API_BASE_URL);
  return {
    plugins: [react(), tailwindcss()],
    server: {
      port: 5173,
      proxy: { "/api": { target: process.env.VITE_API_PROXY ?? "http://localhost:8000" } },
    },
    test: {
      environment: "jsdom",
      globals: true,
      setupFiles: ["./src/test/setup.ts"],
      css: false,
    },
  };
});
