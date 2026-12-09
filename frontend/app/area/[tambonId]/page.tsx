import type { Metadata } from "next";
import Link from "next/link";
import { connection } from "next/server";
import { Suspense } from "react";

import { AutoRefresh } from "@/components/AutoRefresh";
import { ArrowLeftIcon } from "@/components/icons";
import { ReasonList } from "@/components/ReasonList";
import { RiskCard } from "@/components/RiskCard";
import { ScoreHistoryChart } from "@/components/ScoreHistoryChart";
import { SimulatedBadge } from "@/components/SimulatedBadge";
import { LoadingState, StateMessage } from "@/components/StateMessage";
import { serverApi } from "@/lib/backend";
import { t } from "@/lib/i18n";
import { loadAreaPage, parseAreaId } from "@/lib/loaders";

export const metadata: Metadata = {
  title: t("area.pageTitle"),
};

export default function AreaPage({ params }: PageProps<"/area/[tambonId]">) {
  return (
    <main className="mx-auto flex w-full max-w-3xl flex-col gap-4 px-4 py-4">
      {/* First, so its "cannot connect" notice shows at the top (it renders nothing otherwise). */}
      <AutoRefresh />
      <Link
        href="/"
        className="inline-flex min-h-11 items-center gap-2 self-start font-bold text-blue-800 underline underline-offset-4"
      >
        <ArrowLeftIcon />
        {t("common.backToMap")}
      </Link>
      <Suspense fallback={<LoadingState text={t("common.loading")} />}>
        <AreaDetails params={params} />
      </Suspense>
    </main>
  );
}

function NotFound() {
  return (
    <StateMessage
      tone="info"
      testId="state-not-found"
      title={t("area.notFoundTitle")}
      body={t("area.notFoundBody")}
      backToMap
    />
  );
}

/** Fetched on every request (no cache): see docs/adr/006-frontend-data-and-map.md. */
async function AreaDetails({ params }: { params: PageProps<"/area/[tambonId]">["params"] }) {
  const { tambonId } = await params;
  const areaId = parseAreaId(tambonId);
  if (areaId === null) return <NotFound />;

  await connection();
  const data = await loadAreaPage(serverApi(), areaId);
  if (data.status === "not_found") return <NotFound />;
  if (data.status === "unavailable") {
    return (
      <StateMessage
        tone="error"
        testId="state-unavailable"
        title={t("errors.unavailableTitle")}
        body={t("errors.unavailableBody")}
        retryHref={`/area/${areaId}`}
        backToMap
      />
    );
  }

  const { area, risk, history } = data;
  const props = area.properties;
  const subtitle = t("area.location", { district: props.district_th, province: props.province_th });
  const tiers = risk.status === "ok" ? risk.data.components.tiers : null;
  const maxScore = risk.status === "ok" ? risk.data.components.max_score : undefined;

  return (
    <>
      <SimulatedBadge simulated={props.is_simulated || (risk.status === "ok" && risk.data.is_simulated)} variant="banner" />

      {risk.status === "ok" && (
        <RiskCard
          name={props.name_th}
          subtitle={subtitle}
          risk={risk.data}
          areaSimulated={props.is_simulated}
          headingLevel={1}
        />
      )}
      {risk.status === "no_score" && (
        <RiskCard name={props.name_th} subtitle={subtitle} risk={null} areaSimulated={props.is_simulated} headingLevel={1} />
      )}
      {risk.status === "unavailable" && (
        <>
          <h1 className="text-2xl font-bold">{props.name_th}</h1>
          <StateMessage
            tone="error"
            testId="state-unavailable"
            title={t("errors.riskUnavailable")}
            body={t("errors.unavailableBody")}
            retryHref={`/area/${areaId}`}
          />
        </>
      )}

      {risk.status === "ok" && <ReasonList risk={risk.data} />}

      {history.status === "ok" ? (
        history.data.items.length > 0 || risk.status === "ok" ? (
          <ScoreHistoryChart
            history={history.data}
            thresholds={tiers ? { medium_min: tiers.medium_min, high_min: tiers.high_min } : null}
            maxScore={maxScore}
            // The newest point is the latest score: stale by age when the API says so.
            latestIsStale={risk.status === "ok" && risk.data.is_stale}
          />
        ) : null
      ) : (
        <StateMessage tone="error" title={t("chart.unavailable")} body={t("errors.unavailableBody")} />
      )}

      <p className="text-slate-700">{t("area.tambonCode", { id: props.area_id })}</p>
    </>
  );
}
