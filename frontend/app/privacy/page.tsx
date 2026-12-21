import type { Metadata } from "next";
import Link from "next/link";

import { t } from "@/lib/i18n";

export const metadata: Metadata = {
  title: t("privacy.pageTitle"),
};

export default function PrivacyPage() {
  return (
    <main className="mx-auto flex w-full max-w-3xl flex-col gap-5 px-4 py-4">
      <Link href="/" className="inline-flex min-h-11 items-center self-start font-bold underline underline-offset-4">
        {t("common.backToMap")}
      </Link>
      <h1 className="text-2xl font-bold leading-snug">{t("privacy.title")}</h1>
      <p className="text-base leading-relaxed text-slate-800">{t("privacy.intro")}</p>

      <section className="flex flex-col gap-3 rounded-lg border border-slate-300 bg-white p-4">
        <h2 className="text-xl font-bold">{t("privacy.collectedTitle")}</h2>
        <div>
          <h3 className="font-bold">{t("privacy.pushTitle")}</h3>
          <p className="mt-1 leading-relaxed text-slate-700">{t("privacy.pushBody")}</p>
        </div>
        <div>
          <h3 className="font-bold">{t("privacy.reportTitle")}</h3>
          <p className="mt-1 leading-relaxed text-slate-700">{t("privacy.reportBody")}</p>
        </div>
        <div>
          <h3 className="font-bold">{t("privacy.chatTitle")}</h3>
          <p className="mt-1 leading-relaxed text-slate-700">{t("privacy.chatBody")}</p>
        </div>
      </section>

      <section className="flex flex-col gap-2 rounded-lg border border-slate-300 bg-white p-4">
        <h2 className="text-xl font-bold">{t("privacy.notCollectedTitle")}</h2>
        <p className="leading-relaxed text-slate-700">{t("privacy.notCollectedBody")}</p>
      </section>

      <section className="flex flex-col gap-2 rounded-lg border border-slate-300 bg-white p-4">
        <h2 className="text-xl font-bold">{t("privacy.purposeTitle")}</h2>
        <p className="leading-relaxed text-slate-700">{t("privacy.purposeBody")}</p>
      </section>

      <section className="flex flex-col gap-2 rounded-lg border border-slate-300 bg-white p-4">
        <h2 className="text-xl font-bold">{t("privacy.rightsTitle")}</h2>
        <p className="leading-relaxed text-slate-700">{t("privacy.rightsBody")}</p>
      </section>

      <section className="flex flex-col gap-2 rounded-lg border border-amber-300 bg-amber-50 p-4 text-amber-950">
        <h2 className="text-xl font-bold">{t("privacy.controllerTitle")}</h2>
        <p className="leading-relaxed">{t("privacy.controllerBody")}</p>
        <p className="text-sm">{t("privacy.updatedNote")}</p>
      </section>
    </main>
  );
}
