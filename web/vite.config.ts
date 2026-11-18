import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// Builds into ../public, which Vercel serves from its CDN next to the FastAPI function.
export default defineConfig({
  plugins: [react()],
  // The slide renderer (PptxViewJS + Chart.js) is a lazy chunk of ~700 kB, loaded only when slides are shown.
  build: { outDir: "../public", emptyOutDir: true, chunkSizeWarningLimit: 800 },
  server: { proxy: { "/api": "http://127.0.0.1:8000" } },
});
