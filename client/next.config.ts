import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  // A self-contained server.js for the Docker image (see Dockerfile).
  output: "standalone",
  poweredByHeader: false,
  // next dev only trusts requests from localhost; Caddy also serves the client on 127.0.0.1 and on
  // MYTHRA_CLIENT_HOSTNAME (see compose.dev.yaml).
  allowedDevOrigins: ["127.0.0.1", ...(process.env.MYTHRA_CLIENT_HOSTNAME ? [process.env.MYTHRA_CLIENT_HOSTNAME] : [])],
};

export default nextConfig;
