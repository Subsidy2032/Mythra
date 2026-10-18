import type { NextConfig } from "next";

// Room for the new-project form's images, tracks and voice recordings (MAX_TOTAL_IMAGE_BYTES, MAX_TOTAL_TRACK_BYTES
// and MAX_TOTAL_VOICE_SAMPLE_BYTES in src/lib/project-form.ts) and its other fields.
const MAX_REQUEST_BODY = "160mb";

const nextConfig: NextConfig = {
  // A self-contained server.js for the Docker image (see Dockerfile).
  output: "standalone",
  poweredByHeader: false,
  // next dev only trusts requests from localhost; Caddy also serves the client on 127.0.0.1 and on
  // MYTHRA_CLIENT_HOSTNAME (see compose.dev.yaml).
  allowedDevOrigins: ["127.0.0.1", ...(process.env.MYTHRA_CLIENT_HOSTNAME ? [process.env.MYTHRA_CLIENT_HOSTNAME] : [])],
  experimental: {
    serverActions: { bodySizeLimit: MAX_REQUEST_BODY },
    // The proxy (src/proxy.ts) buffers request bodies, and cuts them off past this.
    proxyClientMaxBodySize: MAX_REQUEST_BODY,
  },
};

export default nextConfig;
