"use client"; // Next.js requires error boundaries to be Client Components.

import { useEffect } from "react";

import { WarningIcon } from "@/components/icons";
import { t } from "@/lib/i18n";

/**
 * Last-resort Thai message for an unexpected rendering error. Expected failures (backend
 * down, unknown area, no score yet) never reach it: the pages turn those into states.
 */
export default function ErrorPage({ error, retry }: { error: unknown; retry: () => void }) {
  useEffect(() => {
    console.error(error);
  }, [error]);

  return (
    <main className="mx-auto flex w-full max-w-3xl flex-col gap-4 px-4 py-4">
      <section role="alert" className="flex flex-col gap-3 rounded-2xl border-2 border-red-800 bg-red-50 p-4 text-red-950">
        <h1 className="flex items-start gap-2 text-2xl font-bold leading-snug">
          <WarningIcon className="mt-1 size-7 shrink-0" />
          {t("errors.unexpectedTitle")}
        </h1>
        <p className="leading-relaxed">{t("errors.unexpectedBody")}</p>
        <button
          type="button"
          onClick={() => retry()}
          className="inline-flex min-h-11 items-center self-start rounded-xl bg-blue-800 px-4 font-bold text-white hover:bg-blue-900"
        >
          {t("common.retry")}
        </button>
      </section>
    </main>
  );
}
