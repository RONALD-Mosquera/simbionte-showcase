import type { NextConfig } from "next";
import withPWAInit from "next-pwa";

const withPWA = withPWAInit({
  dest: "public",
  disable: process.env.NODE_ENV === "development",
  register: true,
  skipWaiting: true,
  runtimeCaching: [
    {
      urlPattern: ({ url }: { url: URL }) => url.origin !== self.origin,
      handler: "NetworkOnly",
      options: {
        cacheName: "cross-origin-network-only",
      },
    },
    {
      urlPattern: ({ url }: { url: URL }) =>
        url.origin === self.origin &&
        (url.pathname.startsWith("/api/") ||
          url.pathname === "/login" ||
          url.pathname.startsWith("/login/") ||
          url.pathname === "/register" ||
          url.pathname.startsWith("/register/") ||
          url.pathname === "/advisor" ||
          url.pathname.startsWith("/advisor/")),
      handler: "NetworkOnly",
      options: {
        cacheName: "auth-and-api-network-only",
      },
    },
    {
      urlPattern: ({ url }: { url: URL }) =>
        url.origin === self.origin && url.pathname.startsWith("/_next/static/"),
      handler: "CacheFirst",
      options: {
        cacheName: "next-static-assets",
        expiration: {
          maxEntries: 64,
          maxAgeSeconds: 30 * 24 * 60 * 60,
        },
      },
    },
    {
      urlPattern: ({ url }: { url: URL }) =>
        url.origin === self.origin &&
        (url.pathname.startsWith("/_next/image") ||
          /\.(?:png|jpg|jpeg|svg|gif|webp|ico)$/i.test(url.pathname)),
      handler: "StaleWhileRevalidate",
      options: {
        cacheName: "static-image-assets",
        expiration: {
          maxEntries: 64,
          maxAgeSeconds: 24 * 60 * 60,
        },
      },
    },
    {
      urlPattern: ({ url }: { url: URL }) => url.origin === self.origin,
      handler: "NetworkFirst",
      options: {
        cacheName: "pages-cache",
        expiration: {
          maxEntries: 32,
          maxAgeSeconds: 24 * 60 * 60,
        },
        networkTimeoutSeconds: 10,
      },
    },
  ],
});

const resolvedGoogleClientId =
  process.env.NEXT_PUBLIC_GOOGLE_CLIENT_ID?.trim() ||
  process.env.AUTH_GOOGLE_ID?.trim();

const nextConfig: NextConfig = {
  /* config options here */
  ...(resolvedGoogleClientId
    ? {
        env: {
          NEXT_PUBLIC_GOOGLE_CLIENT_ID: resolvedGoogleClientId,
        },
      }
    : {}),
  async redirects() {
    return [
      {
        source: "/privacidad",
        destination: "https://www.simbionte.net/privacidad/",
        permanent: true,
      },
      {
        source: "/privacy",
        destination: "https://www.simbionte.net/privacidad/",
        permanent: true,
      },
      {
        source: "/terminos",
        destination: "https://www.simbionte.net/terminos/",
        permanent: true,
      },
      {
        source: "/terms",
        destination: "https://www.simbionte.net/terminos/",
        permanent: true,
      },
      {
        source: "/reembolsos",
        destination: "https://www.simbionte.net/reembolsos/",
        permanent: true,
      },
      {
        source: "/refunds",
        destination: "https://www.simbionte.net/reembolsos/",
        permanent: true,
      },
    ];
  },
  async headers() {
    return [
      {
        source: "/(.*)",
        headers: [
          {
            key: "X-Content-Type-Options",
            value: "nosniff",
          },
          {
            key: "Referrer-Policy",
            value: "strict-origin-when-cross-origin",
          },
          {
            key: "Permissions-Policy",
            value: "camera=(self), microphone=(), geolocation=()",
          },
          {
            key: "Cross-Origin-Opener-Policy",
            value: "same-origin-allow-popups",
          },
          {
            key: "X-Frame-Options",
            value: "DENY",
          },
          {
            key: "Strict-Transport-Security",
            value: "max-age=63072000; includeSubDomains; preload",
          },
          {
            key: "Content-Security-Policy",
            value: "frame-ancestors 'none'; base-uri 'self'; object-src 'none'",
          },
        ],
      },
      {
        source: "/((?!_next/static|_next/image|banks|favicon.svg|manifest.json).*)",
        headers: [
          {
            key: "Cache-Control",
            value: "no-cache, no-store, max-age=0, must-revalidate",
          },
        ],
      },
      {
        source: "/advisor/:path*",
        headers: [
          {
            key: "Referrer-Policy",
            value: "no-referrer",
          },
          {
            key: "X-Robots-Tag",
            value: "noindex, nofollow",
          },
        ],
      },
    ];
  },
  output: "standalone",
  images: {
    remotePatterns: [
      {
        protocol: 'https',
        hostname: 'www.google.com',
      },
    ],
  },
  experimental: {
    // any experimental options
  }
};

export default withPWA(nextConfig);
