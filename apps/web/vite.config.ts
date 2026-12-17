import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

// The API (apps/api, `homelab-kit-api`) listens on 127.0.0.1:8150. In development Vite proxies the API paths to it,
// so the browser talks to one origin and needs no CORS. Once built, `homelab-kit-api` serves dist/ itself at "/".
const API = process.env.HOMELAB_KIT_API_URL ?? "http://127.0.0.1:8150";

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5200,
    host: process.env.VITE_HOST ?? "127.0.0.1",
    proxy: {
      "/api": API,
      "/health": API,
      "/livez": API,
    },
  },
  build: {
    outDir: "dist",
    emptyOutDir: true,
  },
  test: {
    environment: "happy-dom",
    include: ["tests/**/*.test.ts", "tests/**/*.test.tsx"],
    // The vendored kit ships CSS imports inside its JS; Vite (not Node) has to load it in tests.
    server: { deps: { inline: [/@theyockaman\/ui/] } },
  },
});
