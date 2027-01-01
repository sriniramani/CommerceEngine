import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

const api = "http://127.0.0.1:3100";
export default defineConfig({ plugins: [react(), tailwindcss()], server: { proxy: { "/api": api, "/pages": api, "/photos": api } } });
