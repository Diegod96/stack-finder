import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  // The page calls /api on its own address. `make` sets API_URL for this checkout.
  async rewrites() {
    const api = process.env.API_URL ?? "http://127.0.0.1:8000";
    return [{ source: "/api/:path*", destination: `${api}/api/:path*` }];
  },
};

export default nextConfig;
