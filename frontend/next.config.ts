import type { NextConfig } from "next";

/*
 * The Content-Security-Policy is NOT set here.
 *
 * It needs a per-request nonce — the App Router inlines its own hydration
 * scripts into every document, and a static `script-src 'self'` blocks them
 * and leaves the page unhydrated. `src/middleware.ts` mints the nonce and
 * sets the header. A second, static copy of the policy here would not be
 * merged with that one: a browser enforces every CSP header it receives, so
 * the stricter one would re-block exactly the scripts the nonce allows.
 *
 * The headers below are the ones that are the same on every response and
 * need no per-request value, so they stay in the static config where they
 * also cover static assets.
 */
const securityHeaders = [
  { key: "X-Content-Type-Options", value: "nosniff" },
  { key: "X-Frame-Options", value: "DENY" },
  { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" },
  { key: "Permissions-Policy", value: "camera=(), microphone=(), geolocation=()" },
  { key: "Cross-Origin-Opener-Policy", value: "same-origin" },
];

const nextConfig: NextConfig = {
  reactStrictMode: true,
  poweredByHeader: false,
  /*
   * Production images run the standalone server: `next build` traces the
   * modules the app actually imports and emits a self-contained bundle, so
   * the runtime image carries neither node_modules nor the source tree. The
   * dev server is unaffected by this.
   */
  output: "standalone",
  async headers() {
    return [{ source: "/:path*", headers: securityHeaders }];
  },
};

export default nextConfig;
