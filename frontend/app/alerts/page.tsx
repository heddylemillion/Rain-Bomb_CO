import type { Metadata } from "next";
import { Suspense } from "react";

import { AlertList } from "@/components/AlertList";
import { LoadingState } from "@/components/StateMessage";
import { t } from "@/lib/i18n";

export const metadata: Metadata = {
  title: t("alerts.pageTitle"),
};

/**
 * Alerts in force, with acknowledge buttons; where a tapped notification leads
 * (/alerts?alert=<id>). The list itself is per device (acknowledgements), so it is the
 * Client Component AlertList, which shares its data with the banner in the layout.
 */
export default function AlertsPage() {
  return (
    <main className="mx-auto flex w-full max-w-3xl flex-col gap-4 px-4 py-4">
      <h1 className="text-2xl font-bold leading-snug">{t("alerts.title")}</h1>
      <p className="text-lg leading-relaxed">{t("alerts.intro")}</p>
      {/* AlertList reads ?alert= (useSearchParams), which needs a Suspense boundary. */}
      <Suspense fallback={<LoadingState text={t("alerts.loading")} />}>
        <AlertList />
      </Suspense>
    </main>
  );
}
