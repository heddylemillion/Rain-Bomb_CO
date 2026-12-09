import type { Metadata } from "next";
import { connection } from "next/server";
import { Suspense } from "react";

import { Onboarding } from "@/components/Onboarding";
import { LoadingState } from "@/components/StateMessage";
import { serverApi } from "@/lib/backend";
import { t } from "@/lib/i18n";
import { loadAreaChoices } from "@/lib/loaders";

export const metadata: Metadata = {
  title: t("onboarding.pageTitle"),
};

/**
 * Onboarding in three steps: install the app (with iPhone instructions), choose tambons and
 * turn notifications on, send a test. The tambon list comes from the server; the steps
 * themselves depend on the phone, so they render in the browser (components/Onboarding.tsx).
 */
export default function OnboardingPage() {
  return (
    <main className="mx-auto flex w-full max-w-3xl flex-col gap-4 px-4 py-4">
      <h1 className="text-2xl font-bold leading-snug">{t("onboarding.title")}</h1>
      <p className="text-lg leading-relaxed">{t("onboarding.intro")}</p>
      <Suspense fallback={<LoadingState text={t("common.loading")} />}>
        <Steps />
      </Suspense>
    </main>
  );
}

/** Fetched on every request: the list of tambons can change. */
async function Steps() {
  await connection();
  const choices = await loadAreaChoices(serverApi());
  return <Onboarding areas={choices.status === "ok" ? choices.areas : null} />;
}
