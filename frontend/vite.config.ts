import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

const api = "http://127.0.0.1:8000";

export default defineConfig({
  plugins: [react(), tailwindcss()],
  // The API serves this folder. It is a build product, so it is not in version control.
  build: { outDir: "build", assetsInlineLimit: 0 },
  server: { proxy: { "/api": api, "/files": api, "/product-images": api } },
});
