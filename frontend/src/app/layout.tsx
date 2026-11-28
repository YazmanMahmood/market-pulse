import type { Metadata, Viewport } from "next";
import { cookies } from "next/headers";
import { JetBrains_Mono, Plus_Jakarta_Sans } from "next/font/google";

import { AuthProvider } from "@/lib/auth-context";
import { ThemeProvider } from "@/lib/theme";
import { THEME_COOKIE, parseThemeChoice } from "@/lib/theme-cookie";
import "./globals.css";

// Self-hosted by next/font at build time: no request to Google at runtime,
// which also keeps the CSP free of a font-src exception.
const jakarta = Plus_Jakarta_Sans({
  subsets: ["latin"],
  variable: "--font-jakarta",
  display: "swap",
});

// Used only where digits must line up: axis ticks, table columns, reference
// numbers. Prose numbers stay in the UI sans.
const mono = JetBrains_Mono({
  subsets: ["latin"],
  variable: "--font-mono-jb",
  display: "swap",
});

export const metadata: Metadata = {
  title: "Market Pulse",
  description: "Market and business intelligence, matched to your business",
};

export const viewport: Viewport = {
  width: "device-width",
  initialScale: 1,
  // Both planes are declared so the browser chrome matches the theme the
  // cookie selected, not just the OS preference.
  themeColor: [
    { media: "(prefers-color-scheme: light)", color: "#faf9f7" },
    { media: "(prefers-color-scheme: dark)", color: "#0a0b0d" },
  ],
};

/**
 * `data-theme` is stamped here, server-side, from the cookie the theme
 * picker writes. It is what makes an explicit light/dark choice survive a
 * reload without a flash — and without the inline script the CSP forbids.
 * No cookie means no attribute, and the CSS falls through to the OS
 * preference.
 */
export default async function RootLayout({ children }: { children: React.ReactNode }) {
  const choice = parseThemeChoice((await cookies()).get(THEME_COOKIE)?.value);

  return (
    <html
      lang="en"
      className={`${jakarta.variable} ${mono.variable}`}
      data-theme={choice === "system" ? undefined : choice}
      suppressHydrationWarning
    >
      <body className="font-sans antialiased">
        <ThemeProvider initial={choice}>
          <AuthProvider>{children}</AuthProvider>
        </ThemeProvider>
      </body>
    </html>
  );
}
