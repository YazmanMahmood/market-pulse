import { NextResponse, type NextRequest } from "next/server";

/**
 * Content-Security-Policy, with a per-request nonce.
 *
 * This has to live in middleware rather than in `next.config.ts` because
 * the App Router inlines its own scripts into every document: the Turbopack
 * bootstrap and two `self.__next_f.push(...)` calls carrying the RSC
 * payload. A static `script-src 'self'` blocks all three, which does not
 * degrade the page — it stops hydration entirely, so nothing on it is
 * interactive. Development never showed it, because the dev branch of the
 * old policy allowed 'unsafe-inline'.
 *
 * A nonce is the fix Next supports directly: it reads one from the
 * `Content-Security-Policy` header on the *request* and stamps it onto
 * every script tag it emits. The nonce is minted per request, so the header
 * cannot be cached — which is fine here, as every route is already dynamic.
 *
 * The policy is set here and nowhere else. Two CSP headers are not merged;
 * a browser enforces both, so leaving the old static copy in `next.config`
 * would re-block the same scripts whatever this one allows.
 */

const API_BASE = process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://localhost:8000";

function mintNonce(): string {
  const bytes = new Uint8Array(16);
  crypto.getRandomValues(bytes);
  return btoa(String.fromCharCode(...bytes));
}

export function middleware(request: NextRequest) {
  const isDev = process.env.NODE_ENV !== "production";
  const nonce = mintNonce();

  // Development keeps 'unsafe-eval' for the dev overlay and fast refresh.
  // It deliberately does not keep 'unsafe-inline': a browser ignores that
  // keyword entirely once a nonce is present, so listing it would only
  // disguise a policy that behaves differently from production.
  const policy = [
    "default-src 'self'",
    `script-src 'self' 'nonce-${nonce}'${isDev ? " 'unsafe-eval'" : ""}`,
    "style-src 'self' 'unsafe-inline'",
    "img-src 'self' data: blob:",
    "font-src 'self'",
    `connect-src 'self' ${API_BASE}${isDev ? " ws: wss:" : ""}`,
    "frame-ancestors 'none'",
    "object-src 'none'",
    "base-uri 'self'",
    "form-action 'self'",
  ].join("; ");

  // Next reads the nonce back off the request headers while rendering.
  const requestHeaders = new Headers(request.headers);
  requestHeaders.set("Content-Security-Policy", policy);
  requestHeaders.set("x-nonce", nonce);

  const response = NextResponse.next({ request: { headers: requestHeaders } });
  response.headers.set("Content-Security-Policy", policy);
  return response;
}

export const config = {
  matcher: [
    {
      /*
       * Documents only. Static assets are served straight from `_next` and
       * carry no inline script, so a nonce there would be a per-request
       * header on a cacheable response for no benefit.
       */
      source: "/((?!_next/static|_next/image|favicon.ico|.*\\.(?:png|jpg|jpeg|gif|webp|svg|ico|woff|woff2)$).*)",
      missing: [
        // A prefetch is answered from the router cache and reuses the
        // document's own nonce; minting a second one would not match.
        { type: "header", key: "next-router-prefetch" },
        { type: "header", key: "purpose", value: "prefetch" },
      ],
    },
  ],
};
