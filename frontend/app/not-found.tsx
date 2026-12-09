import { StateMessage } from "@/components/StateMessage";
import { t } from "@/lib/i18n";

export default function NotFoundPage() {
  return (
    <main className="mx-auto flex w-full max-w-3xl flex-col gap-4 px-4 py-4">
      <h1 className="text-2xl font-bold">{t("errors.pageNotFoundTitle")}</h1>
      <StateMessage tone="info" title={t("errors.pageNotFoundTitle")} body={t("errors.pageNotFoundBody")} backToMap />
    </main>
  );
}
