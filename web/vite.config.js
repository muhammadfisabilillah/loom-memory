import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// The production build is written into ../ui so FastAPI serves it directly;
// judges do not need Node to run the app.
export default defineConfig({
  plugins: [react()],
  build: {
    outDir: "../ui",
    emptyOutDir: true,
  },
  server: {
    proxy: {
      "/api": "http://127.0.0.1:8000",
      "/health": "http://127.0.0.1:8000",
    },
  },
});
