import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// The API serves the built files at /, so the UI and API share one origin and
// the Content-Security-Policy can stay at 'self'. In development, Vite sends
// API calls to the orchestrator on :8000.
export default defineConfig({
  plugins: [react()],
  build: { outDir: "dist", emptyOutDir: true, sourcemap: false },
  server: {
    port: 5173,
    // Sample vendor packs are read from ../data/vendors at build time.
    fs: { allow: [".", "../data/vendors"] },
    proxy: { "/v1": "http://127.0.0.1:8000" },
  },
});
