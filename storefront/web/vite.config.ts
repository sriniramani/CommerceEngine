import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

const shop = "http://127.0.0.1:8100";

export default defineConfig({
  plugins: [react(), tailwindcss()],
  // storefront/app.py serves this folder. It is a build product, so it is not in version control.
  build: { outDir: "build", assetsInlineLimit: 0 },
  server: { proxy: { "/api": shop, "/img": shop, "/llms.txt": shop, "/catalog.json": shop } },
});
