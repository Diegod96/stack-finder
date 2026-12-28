import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  // Next would answer /api/runs/ with a redirect. Only the exact addresses exist.
  skipTrailingSlashRedirect: true,
  // Show proxy.ts the query as it was sent. Next would shorten and repair it before we can refuse it.
  skipProxyUrlNormalize: true,
  // The dev server prints every address, and addresses hold run ids.
  logging: false,
  experimental: {
    // Next keeps this much of a body for the route and silently drops the rest, up to 64 KB at a
    // time. It must stay over MOST_BODY + 64 KB, so that what is left is still refused as too large.
    proxyClientMaxBodySize: "256kb",
  },
};

export default nextConfig;
