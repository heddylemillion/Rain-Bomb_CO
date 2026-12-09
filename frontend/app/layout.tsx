import type { Metadata, Viewport } from "next";
import { Noto_Sans_Thai } from "next/font/google";
import Link from "next/link";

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
        <header className="bg-slate-900 text-white">
          <div className="mx-auto flex w-full max-w-3xl items-center px-4">
            <Link href="/" className="flex min-h-14 items-center text-xl font-bold">
              {t("app.title")}
            </Link>
          </div>
        </header>
        <div className="flex-1">{children}</div>
        <footer className="border-t border-slate-300 bg-white">
          <p className="mx-auto w-full max-w-3xl px-4 py-4 text-slate-800">{t("common.officialNotice")}</p>
        </footer>
      </body>
    </html>
  );
}
