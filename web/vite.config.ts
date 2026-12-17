import { writeFileSync } from "node:fs";
import { resolve } from "node:path";
import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";

// Keep a tracked placeholder in dist/ so source checkouts (and wheel builds)
// always contain the directory even before the UI is built.
const keepDistPlaceholder = {
  name: "keep-dist-placeholder",
  closeBundle() {
    writeFileSync(resolve(__dirname, "dist/.gitkeep"), "");
  },
};

export default defineConfig({
  plugins: [react(), tailwindcss(), keepDistPlaceholder as never],
  server: {
    port: 5173,
    proxy: {
      "/api": "http://127.0.0.1:7373",
      "/health": "http://127.0.0.1:7373",
    },
  },
  build: { outDir: "dist" },
});
