import type { Metadata } from "next";

import { ReportForm } from "@/components/ReportForm";
import { t } from "@/lib/i18n";

export const metadata: Metadata = {
  title: t("report.pageTitle"),
};

export default function ReportPage() {
  return (
    <main className="mx-auto flex w-full max-w-3xl flex-col gap-4 px-4 py-4">
      <h1 className="text-2xl font-bold">{t("report.title")}</h1>
      <p className="text-lg leading-relaxed">{t("report.intro")}</p>
      <ReportForm />
    </main>
  );
}
