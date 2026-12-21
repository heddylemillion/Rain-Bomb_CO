import type { Metadata } from "next";
import Link from "next/link";
import { connection } from "next/server";
import { Suspense } from "react";

import { SimulatedBadge } from "@/components/SimulatedBadge";
import { StaleBadge } from "@/components/StaleBadge";
import { LoadingState, StateMessage } from "@/components/StateMessage";
import { serverApi } from "@/lib/backend";
import { formatDateTime } from "@/lib/format";
import { hasMessage, t } from "@/lib/i18n";
import { loadStatusPage } from "@/lib/loaders";

export const metadata: Metadata = {
  title: t("status.pageTitle"),
};

export default function StatusPage() {
  return (
    <main className="mx-auto flex w-full max-w-3xl flex-col gap-5 px-4 py-4">
      <Link href="/" className="inline-flex min-h-11 items-center self-start font-bold underline underline-offset-4">
        {t("common.backToMap")}
      </Link>
      <h1 className="text-2xl font-bold leading-snug">{t("status.title")}</h1>
      <p className="text-base leading-relaxed text-slate-700">{t("status.intro")}</p>
      <Suspense fallback={<LoadingState text={t("status.loading")} />}>
        <StatusContent />
      </Suspense>
    </main>
  );
}

function fmt(iso: string | null): string {
  return iso ? formatDateTime(iso) : t("status.noData");
}

async function StatusContent() {
  await connection();
  const data = await loadStatusPage(serverApi());

  if (data.mode === "unavailable") {
    return (
      <StateMessage
        tone="error"
        title={t("status.apiDown")}
        body={t("status.retryHint")}
        retryHref="/status"
        backToMap
      />
    );
  }

  if (data.mode === "partial" || data.status === null) {
    return (
      <div className="flex flex-col gap-4">
        <StateMessage
          tone="info"
          title={t("status.apiPartial")}
          body={t("status.fallbackNote")}
          retryHref="/status"
        />
        <section className="flex flex-col gap-2">
          <h2 className="text-xl font-bold">{t("status.areasTitle")}</h2>
          {data.fallbackAreas.length === 0 ? (
            <p className="text-slate-700">{t("status.areasEmpty")}</p>
          ) : (
            <ul className="divide-y divide-slate-200 rounded-lg border border-slate-300 bg-white">
              {data.fallbackAreas.map((area) => (
                <li key={area.area_id} className="flex flex-wrap items-center justify-between gap-2 p-3">
                  <div className="flex flex-col">
                    <Link href={`/area/${area.area_id}`} className="font-bold underline underline-offset-4">
                      {area.name_th}
                    </Link>
                    <span className="text-sm text-slate-600">{fmt(area.latest_computed_at)}</span>
                  </div>
                  <div className="flex flex-wrap items-center gap-2">
                    <SimulatedBadge simulated={area.is_simulated} />
                    {area.is_stale ? (
                      <StaleBadge isStale />
                    ) : (
                      <span className="rounded-full bg-emerald-100 px-2.5 py-0.5 text-sm font-bold text-emerald-900">
                        {t("status.fresh")}
                      </span>
                    )}
                  </div>
                </li>
              ))}
            </ul>
          )}
        </section>
      </div>
    );
  }

  const { status } = data;
  const statusTone = status.mode === "ok"
    ? "border-emerald-300 bg-emerald-50 text-emerald-950"
    : status.mode === "degraded"
      ? "border-amber-400 bg-amber-50 text-amber-950"
      : "border-red-400 bg-red-50 text-red-950";
  const statusTitle = status.mode === "ok"
    ? t("status.apiOk")
    : status.mode === "degraded"
      ? t("status.apiPartial")
      : t("status.databaseDown");
  return (
    <div className="flex flex-col gap-6">
      <div className={`rounded-lg border p-3 ${statusTone}`}>
        <p className="font-bold">{statusTitle}</p>
        <p className="text-sm">
          {t("status.checkedAt", { time: formatDateTime(status.checked_at) })}
          {" · "}
          {t("status.threshold", { minutes: status.stale_threshold_minutes })}
        </p>
        <p className="text-sm">
          {t("status.dataAsOf", {
            time: status.data_as_of ? formatDateTime(status.data_as_of) : t("status.noData"),
          })}
        </p>
      </div>

      <section className="flex flex-col gap-2">
        <h2 className="text-xl font-bold">{t("status.componentsTitle")}</h2>
        <ul className="divide-y divide-slate-200 rounded-lg border border-slate-300 bg-white">
          {Object.entries(status.components).map(([name, component]) => {
            const nameKey = `status.componentNames.${name}`;
            const stateKey = `status.componentStates.${component.status}`;
            const detailKey = `status.componentDetails.${component.detail}`;
            return (
              <li key={name} className="flex flex-wrap items-center justify-between gap-2 p-3">
                <span className="font-medium">
                  {hasMessage(nameKey) ? t(nameKey) : name}
                </span>
                <span
                  className={
                    component.status === "ok"
                      ? "text-emerald-800"
                      : component.status === "down"
                        ? "text-red-800"
                        : "text-amber-900"
                  }
                >
                  {hasMessage(stateKey) ? t(stateKey) : component.status}
                  {" · "}
                  {hasMessage(detailKey) ? t(detailKey) : component.detail}
                  {" · "}
                  {formatDateTime(component.checked_at)}
                </span>
              </li>
            );
          })}
        </ul>
      </section>

      <section className="flex flex-col gap-2">
        <h2 className="text-xl font-bold">{t("status.sourcesTitle")}</h2>
        {status.sources.length === 0 ? (
          <p className="text-slate-700">{t("status.sourcesEmpty")}</p>
        ) : (
          <div className="overflow-x-auto rounded-lg border border-slate-300 bg-white">
            <table className="w-full min-w-[520px] text-left text-sm">
              <thead className="border-b border-slate-300 bg-slate-100">
                <tr>
                  <th className="p-3">{t("status.colSource")}</th>
                  <th className="p-3">{t("status.colObserved")}</th>
                  <th className="p-3">{t("status.colForecast")}</th>
                  <th className="p-3">{t("status.colStatus")}</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-200">
                {status.sources.map((src) => (
                  <tr key={src.source}>
                    <td className="p-3 font-medium">
                      <div className="flex flex-wrap items-center gap-2">
                        <span>{src.source}</span>
                        <span className="text-xs text-slate-600">
                          {src.configured ? t("status.configured") : t("status.inactive")}
                        </span>
                      </div>
                    </td>
                    <td className="p-3">{fmt(src.latest_observed_at)}</td>
                    <td className="p-3">{fmt(src.latest_forecast_issued_at)}</td>
                    <td className="p-3">
                      <div className="flex flex-wrap items-center gap-2">
                        <SimulatedBadge simulated={src.is_simulated} />
                        {src.is_stale ? (
                          <StaleBadge isStale />
                        ) : (
                          <span className="rounded-full bg-emerald-100 px-2.5 py-0.5 text-sm font-bold text-emerald-900">
                            {t("status.fresh")}
                          </span>
                        )}
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      <section className="flex flex-col gap-2">
        <h2 className="text-xl font-bold">{t("status.areasTitle")}</h2>
        {status.areas.length === 0 ? (
          <p className="text-slate-700">{t("status.areasEmpty")}</p>
        ) : (
          <div className="overflow-x-auto rounded-lg border border-slate-300 bg-white">
            <table className="w-full min-w-[460px] text-left text-sm">
              <thead className="border-b border-slate-300 bg-slate-100">
                <tr>
                  <th className="p-3">{t("status.colArea")}</th>
                  <th className="p-3">{t("status.colComputed")}</th>
                  <th className="p-3">{t("status.colStatus")}</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-200">
                {status.areas.map((area) => (
                  <tr key={area.area_id}>
                    <td className="p-3 font-medium">
                      <Link href={`/area/${area.area_id}`} className="underline underline-offset-4">
                        {area.name_th}
                      </Link>
                    </td>
                    <td className="p-3">{fmt(area.latest_computed_at)}</td>
                    <td className="p-3">
                      <div className="flex flex-wrap items-center gap-2">
                        <SimulatedBadge simulated={area.is_simulated} />
                        {area.is_stale ? (
                          <StaleBadge isStale missingInputs={area.missing_inputs ?? []} />
                        ) : (
                          <span className="rounded-full bg-emerald-100 px-2.5 py-0.5 text-sm font-bold text-emerald-900">
                            {t("status.fresh")}
                          </span>
                        )}
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  );
}
