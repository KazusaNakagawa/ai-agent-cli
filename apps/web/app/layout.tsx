import type { Metadata } from "next";
import localFont from "next/font/local";
import { cookies, headers } from "next/headers";

import { I18nProvider } from "@/components/I18nProvider";
import { ThemeProvider, themeBootScript } from "@/components/ThemeProvider";
import { TooltipLayer } from "@/components/ui/TooltipLayer";
import { LOCALE_COOKIE, resolveLocale } from "@/lib/i18n/locale";
import "./globals.css";

const geistSans = localFont({
  src: "./fonts/GeistVF.woff",
  variable: "--font-geist-sans",
  weight: "100 900",
});
const geistMono = localFont({
  src: "./fonts/GeistMonoVF.woff",
  variable: "--font-geist-mono",
  weight: "100 900",
});

export const metadata: Metadata = {
  title: "ai-agent",
  description: "Daily briefing & Q&A web UI",
};

export default async function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  // Every page is already dynamic (onboarding check), so reading the request
  // here costs nothing and lets the first paint use the chosen language.
  const locale = resolveLocale(
    (await cookies()).get(LOCALE_COOKIE)?.value,
    (await headers()).get("accept-language"),
  );
  return (
    // suppressHydrationWarning: themeBootScript mutates <html> before React
    // hydrates, so the server-rendered markup intentionally diverges.
    <html lang={locale} suppressHydrationWarning>
      <head>
        <script dangerouslySetInnerHTML={{ __html: themeBootScript }} />
      </head>
      <body
        className={`${geistSans.variable} ${geistMono.variable} antialiased`}
      >
        <I18nProvider initialLocale={locale}>
          <ThemeProvider>
            {children}
            <TooltipLayer />
          </ThemeProvider>
        </I18nProvider>
      </body>
    </html>
  );
}
