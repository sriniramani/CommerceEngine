import type { NextConfig } from "next";

// Plain files that the Python service hands out, so one program and one sign-in serve everything.
const config: NextConfig = {
  output: "export",
  trailingSlash: true,
  images: { unoptimized: true },
  turbopack: { root: __dirname },
};
export default config;
