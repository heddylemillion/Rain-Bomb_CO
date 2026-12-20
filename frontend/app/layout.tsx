import type { Metadata, Viewport } from "next";
import { Noto_Sans_Thai } from "next/font/google";
import Link from "next/link";
import { Suspense } from "react";

import { AlertBanner } from "@/components/AlertBanner";
import { PushStatus } from "@/components/PushStatus";
import { PwaSetup } from "@/components/PwaSetup";
import { t } from "@/lib/i18n";

import "./globals.css";

// A Thai typeface with clear vowel and tone marks, self-hosted by next/font. Without network
// access at build or dev time Next.js falls back to the system font (dev only warns).
const thai = Noto_Sans_Thai({
  subsets: ["thai", "latin"],
  display: "swap",
  variable: "--font-thai",
});

export const metadata: Metadata = {
  title: { default: t("app.title"), template: `%s | ${t("app.title")}` },
  description: t("app.description"),
  // The installable app (PWA): public/manifest.json and public/icons/ (scripts/generate-icons.mjs).
  manifest: "/manifest.json",
  icons: {
    icon: [{ url: "/icons/icon-192.png", sizes: "192x192", type: "image/png" }],
    apple: [{ url: "/icons/apple-touch-icon.png", sizes: "180x180" }],
  },
  // iOS: open from the home screen without Safari's bars, under the app's short name.
  appleWebApp: { capable: true, title: t("app.shortName"), statusBarStyle: "default" },
};

export const viewport: Viewport = {
  width: "device-width",
  initialScale: 1,
  // Pinch zoom stays on: many users are older and enlarge text.
  themeColor: "#0f172a",
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html lang="th" className={thai.variable}>
      <body className="flex min-h-dvh flex-col">
        <PwaSetup />
        <header className="bg-slate-900 text-white">
          <div className="mx-auto flex w-full max-w-3xl flex-wrap items-center justify-between gap-x-4 gap-y-1 px-4 py-1">
            <Link href="/" className="flex min-h-12 items-center text-xl font-bold">
              {t("app.title")}
            </Link>
            <nav aria-label={t("nav.label")} className="flex flex-wrap items-center gap-2">
              <Link
                href="/chat"
                className="inline-flex min-h-11 items-center px-2 font-bold underline underline-offset-4"
              >
                {t("nav.chat")}
              </Link>
              <Link
                href="/alerts"
                className="inline-flex min-h-11 items-center px-2 font-bold underline underline-offset-4"
              >
                {t("nav.alerts")}
              </Link>
              <Link
                href="/report"
                className="inline-flex min-h-11 items-center px-2 font-bold underline underline-offset-4"
              >
                {t("nav.report")}
              </Link>
              <PushStatus />
            </nav>
          </div>
        </header>
        {/* The banner reads the pathname, which is unknown while prerendering dynamic routes. */}
        <Suspense fallback={null}>
          <AlertBanner />
        </Suspense>
        <div className="flex-1">{children}</div>
        <footer className="border-t border-slate-300 bg-white">
          <div className="mx-auto flex w-full max-w-3xl flex-col gap-2 px-4 py-4 text-slate-800">
            <p className="font-medium">{t("common.officialNotice")}</p>
            <nav aria-label={t("nav.label")} className="flex flex-wrap gap-x-4 gap-y-1 text-sm">
              <Link href="/status" className="underline underline-offset-4">
                {t("nav.status")}
              </Link>
              <Link href="/privacy" className="underline underline-offset-4">
                {t("nav.privacy")}
              </Link>
            </nav>
          </div>
        </footer>
      </body>
    </html>
  );
}
