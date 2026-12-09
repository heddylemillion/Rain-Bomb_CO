import Link from "next/link";

import { ArrowLeftIcon, InfoIcon, WarningIcon } from "@/components/icons";
import { t } from "@/lib/i18n";

/**
 * A friendly full-width message for an empty or failed state (no score yet, unknown area,
 * backend unreachable). Links are plain navigations, so they work without JavaScript.
 */
export function StateMessage({
  tone,
  title,
  body,
  retryHref,
  backToMap = false,
  testId,
}: {
  tone: "info" | "error";
  title: string;
  body: string;
  /** Reload this page. */
  retryHref?: string;
  backToMap?: boolean;
  testId?: string;
}) {
  const Icon = tone === "error" ? WarningIcon : InfoIcon;
  return (
    <section
      role={tone === "error" ? "alert" : "status"}
      data-testid={testId}
      className={`flex flex-col gap-3 rounded-2xl border-2 p-4 ${
        tone === "error" ? "border-red-800 bg-red-50 text-red-950" : "border-slate-400 bg-white text-slate-900"
      }`}
    >
      <h2 className="flex items-start gap-2 text-xl font-bold leading-snug">
        <Icon className="mt-1 size-6 shrink-0" />
        {title}
      </h2>
      <p className="leading-relaxed">{body}</p>
      {(retryHref || backToMap) && (
        <div className="flex flex-wrap gap-3">
          {retryHref && (
            // A full reload on purpose: it retries the server render from scratch.
            <a
              href={retryHref}
              className="inline-flex min-h-11 items-center rounded-xl bg-blue-800 px-4 font-bold text-white hover:bg-blue-900"
            >
              {t("common.retry")}
            </a>
          )}
          {backToMap && (
            <Link
              href="/"
              className="inline-flex min-h-11 items-center gap-2 rounded-xl border-2 border-blue-800 px-4 font-bold text-blue-800 hover:bg-blue-50"
            >
              <ArrowLeftIcon />
              {t("common.backToMap")}
            </Link>
          )}
        </div>
      )}
    </section>
  );
}

/** Shown while a page waits for the API. */
export function LoadingState({ text }: { text: string }) {
  return (
    <p role="status" className="rounded-2xl border-2 border-slate-300 bg-white p-4 text-slate-800">
      {text}
    </p>
  );
}
