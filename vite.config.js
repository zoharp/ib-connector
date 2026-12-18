import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    strictPort: true,
  },
  build: {
    // Built bundle goes to web/ — FastAPI mounts this directory in production
    // so the whole app is served from a single process on :8000.
    // (dist/ is taken: it holds the vendored IB Gateway JAR.)
    outDir: "web",
    emptyOutDir: true,
  },
});
