import type { Metadata } from "next";

import { AdminDashboard } from "@/components/AdminDashboard";
import { t } from "@/lib/i18n";

export const metadata: Metadata = {
  title: t("admin.pageTitle"),
};

export default function AdminPage() {
  return (
    <main className="mx-auto flex w-full max-w-5xl flex-col gap-4 px-4 py-4">
      <h1 className="text-2xl font-bold">{t("admin.title")}</h1>
      <AdminDashboard />
    </main>
  );
}
