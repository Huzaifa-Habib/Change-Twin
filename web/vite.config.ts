/// <reference types="vitest/config" />
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// The read-only API (`api/`, run with uvicorn on 127.0.0.1:8000). The app calls it on its own origin
// under /api, so the strict CSP `default-src 'self'` allows the calls; nginx does the same in Phase 3.
const API_PROXY = { "/api": { target: "http://127.0.0.1:8000", changeOrigin: false } };

// The dev server listens on 127.0.0.1 only (CLAUDE.md security rules: local-only tool).
export default defineConfig({
  plugins: [react()],
  server: { host: "127.0.0.1", port: 5173, strictPort: true, proxy: API_PROXY },
  preview: { host: "127.0.0.1", port: 4173, strictPort: true, proxy: API_PROXY },
  build: { sourcemap: false },
  test: {
    environment: "jsdom",
    setupFiles: ["./src/test/setup.ts"],
    include: ["src/**/*.test.{ts,tsx}"],
    restoreMocks: true,
  },
});
