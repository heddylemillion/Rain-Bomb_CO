import { connection } from "next/server";
import { Suspense } from "react";

import { AutoRefresh } from "@/components/AutoRefresh";
import { MapLegend } from "@/components/MapLegend";
import { RiskCard } from "@/components/RiskCard";
import { RiskMap, type RiskMapArea } from "@/components/RiskMap";
import { SimulatedBadge } from "@/components/SimulatedBadge";
import { StaleBadge } from "@/components/StaleBadge";
import { LoadingState, StateMessage } from "@/components/StateMessage";
import { serverApi } from "@/lib/backend";
import { formatDateTime } from "@/lib/format";
import { boundsOf, labelPoint } from "@/lib/geo";
import { t } from "@/lib/i18n";
import { loadMapData } from "@/lib/loaders";
import { type AreaEntry, joinAreas, mapKey, summarize } from "@/lib/map-view";

export default function HomePage() {
  return (
    <main className="mx-auto flex w-full max-w-3xl flex-col gap-4 px-4 py-4">
      {/* First, so its "cannot connect" notice shows at the top (it renders nothing otherwise). */}
      <AutoRefresh />
      <h1 className="text-2xl font-bold leading-snug">{t("home.title")}</h1>
      <p className="text-lg leading-relaxed">{t("home.intro")}</p>
      <Suspense fallback={<LoadingState text={t("home.loadingMap")} />}>
        <MapAndList />
      </Suspense>
    </main>
  );
}

function computedText(range: { from: string; to: string } | null): string | null {
  if (!range) return null;
  const from = formatDateTime(range.from);
  const to = formatDateTime(range.to);
  return from === to ? t("home.scoresComputedAt", { time: to }) : t("home.scoresComputedBetween", { from, to });
}

function toMapArea(entry: AreaEntry): RiskMapArea {
  return {
    id: entry.id,
    name: entry.name,
    tier: entry.tier,
    score: entry.risk?.score ?? null,
    isStale: entry.risk?.is_stale ?? false,
    isIncomplete: (entry.risk?.missing_inputs.length ?? 0) > 0,
    isSimulated: entry.simulated,
    geometry: entry.geometry,
    labelPoint: labelPoint(entry.geometry),
  };
}

/** Fetched on every request (no cache): see docs/adr/006-frontend-data-and-map.md. */
async function MapAndList() {
  await connection();
  const data = await loadMapData(serverApi());
  if (data.status !== "ok") {
    return (
      <StateMessage
        tone="error"
        testId="state-unavailable"
        title={t("errors.unavailableTitle")}
        body={t("errors.unavailableBody")}
        retryHref="/"
      />
    );
  }

  const entries = joinAreas(data.areas, data.latest);
  if (entries.length === 0) {
    return <StateMessage tone="info" title={t("home.noAreas")} body={t("score.noScoreHint")} />;
  }
  const summary = summarize(entries);
  const time = computedText(summary.computed);

  return (
    <>
      <section
        aria-label={t("map.label")}
        className="overflow-hidden rounded-2xl border-2 border-slate-300 bg-white shadow-sm"
      >
        <SimulatedBadge
          simulated={summary.anySimulated}
          variant="banner"
          // Only "every number here is a test" when every tambon shown is simulated.
          some={summary.allSimulated ? undefined : { count: summary.simulatedCount, total: entries.length }}
        />
        {(summary.staleCount > 0 || summary.incompleteCount > 0) && (
          <div data-testid="map-data-notice" className="flex flex-wrap items-center gap-2 bg-slate-100 px-4 py-2">
            <StaleBadge isStale={summary.staleCount > 0} missingInputs={summary.missingInputs} />
            {summary.staleCount > 0 && <span>{t("home.staleNotice", { count: summary.staleCount })}</span>}
          </div>
        )}
        {/* Remount the map when the set of areas changes; new scores alone only recolour it. */}
        <RiskMap
          key={mapKey(entries)}
          areas={entries.map(toMapArea)}
          bounds={boundsOf(entries.map((entry) => entry.geometry))}
        />
        {time && (
          <p className="border-t border-slate-200 px-4 py-2 font-bold" data-testid="map-updated-at">
            {time}
          </p>
        )}
        <p className="px-4 pt-2 text-slate-800">{t("map.hint")}</p>
        <MapLegend />
      </section>

      <section aria-labelledby="list-title" className="flex flex-col gap-3">
        <h2 id="list-title" className="text-xl font-bold">
          {t("home.listTitle")}
        </h2>
        <ul className="flex flex-col gap-3">
          {entries.map((entry) => (
            <li key={entry.id}>
              <RiskCard
                name={entry.name}
                subtitle={t("area.location", { district: entry.district, province: entry.province })}
                risk={entry.risk}
                areaSimulated={entry.areaSimulated}
                href={`/area/${entry.id}`}
                headingLevel={3}
              />
            </li>
          ))}
        </ul>
      </section>
    </>
  );
}
