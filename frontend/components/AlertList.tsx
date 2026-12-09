"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useEffect, useState, useSyncExternalStore } from "react";

import { AlertActions, AlertLabels } from "@/components/AlertDetails";
import { ArrowRightIcon, CheckIcon, ClockIcon, TierIcon, WarningIcon } from "@/components/icons";
import { LoadingState, StateMessage } from "@/components/StateMessage";
import { TierBadge } from "@/components/TierBadge";
import { alertStore, listOrder, NO_ALERTS } from "@/lib/alerts";
import type { ActiveAlert } from "@/lib/api";
import { formatDateTime } from "@/lib/format";
import { t } from "@/lib/i18n";
import { TIER_STYLES } from "@/lib/tier";

const subscribe = (listener: () => void) => alertStore().subscribe(listener);
const snapshot = () => alertStore().getSnapshot();
const serverSnapshot = () => NO_ALERTS;

/**
 * Every alert in force (the page a tapped notification opens: /alerts?alert=<id>), urgent
 * first, each with its labels, times, message, checklist and, for urgent ones, an
 * acknowledge button. A Client Component because acknowledgements are per device and the
 * list is the same store as the banner's (lib/alerts.ts), so both always agree.
 */
export function AlertList() {
  const state = useSyncExternalStore(subscribe, snapshot, serverSnapshot);
  const highlighted = Number(useSearchParams().get("alert")) || null;

  useEffect(() => {
    void alertStore().refresh();
  }, []);

  const loaded = state.status !== "idle";
  useEffect(() => {
    if (loaded && highlighted) document.getElementById(`alert-${highlighted}`)?.scrollIntoView({ block: "start" });
  }, [loaded, highlighted]);

  if (!loaded) return <LoadingState text={t("alerts.loading")} />;
  if (state.status === "error" && state.checkedAt === null) {
    return (
      <StateMessage
        tone="error"
        testId="state-unavailable"
        title={t("alerts.unavailable")}
        body={t("errors.unavailableBody")}
        retryHref="/alerts"
      />
    );
  }

  const alerts = listOrder(state.alerts);
  return (
    <>
      {state.status === "error" && (
        <p
          role="status"
          data-testid="offline-notice"
          className="flex items-start gap-2 rounded-xl border-2 border-amber-800 bg-amber-50 p-3 font-bold text-amber-950"
        >
          <WarningIcon className="mt-1 size-6 shrink-0" />
          {t("refresh.offlineTitle")}
        </p>
      )}
      {state.checkedAt && (
        <p className="font-bold" data-testid="alerts-checked-at">
          {t("alerts.checkedAt", { time: formatDateTime(state.checkedAt) })}
        </p>
      )}
      {alerts.length === 0 ? (
        <section role="status" data-testid="alerts-empty" className="flex flex-col gap-3 rounded-2xl border-2 border-slate-400 bg-white p-4">
          <h2 className="flex items-start gap-2 text-xl font-bold leading-snug">
            <CheckIcon className="mt-1 size-6 shrink-0" />
            {t("alerts.none")}
          </h2>
          <p className="leading-relaxed">{t("alerts.noneHint")}</p>
          <Link
            href="/onboarding"
            className="inline-flex min-h-11 items-center gap-1 self-start rounded-xl border-2 border-blue-800 px-4 font-bold text-blue-800 hover:bg-blue-50"
          >
            {t("alerts.openOnboarding")}
            <ArrowRightIcon />
          </Link>
        </section>
      ) : (
        <ul className="flex flex-col gap-4">
          {alerts.map((alert) => (
            <li key={alert.id}>
              <AlertCard
                alert={alert}
                highlighted={alert.id === highlighted}
                ack={state.acks.find((record) => record.id === alert.id) ?? null}
              />
            </li>
          ))}
        </ul>
      )}
    </>
  );
}

function AlertCard({
  alert,
  highlighted,
  ack,
}: {
  alert: ActiveAlert;
  highlighted: boolean;
  ack: { synced: boolean } | null;
}) {
  const urgent = alert.tier === "high";
  const waiting = urgent && ack === null;
  return (
    <article
      id={`alert-${alert.id}`}
      data-testid="alert-card"
      data-alert-id={alert.id}
      data-tier={alert.tier}
      data-highlighted={highlighted}
      // Below the sticky siren bar of the banner when urgent alerts wait for an acknowledgement.
      className={`flex scroll-mt-80 flex-col gap-3 rounded-2xl border-2 border-l-[10px] p-4 shadow-sm ${
        waiting ? "border-red-800 bg-red-50" : "border-slate-300 bg-white"
      } ${highlighted ? "outline-4 outline-offset-2 outline-blue-700" : ""}`}
      style={{ borderLeftColor: TIER_STYLES[alert.tier].fill }}
    >
      <p className="flex items-center gap-2 font-bold">
        <TierIcon tier={alert.tier} className="size-6 shrink-0" />
        {t(urgent ? "alerts.urgent" : "alerts.advance")}
      </p>
      <h2 className="text-xl font-bold leading-snug">{alert.name_th}</h2>
      <div>
        <TierBadge tier={alert.tier} />
      </div>
      <AlertLabels alert={alert} showSentAt />
      <p className="leading-relaxed" data-testid="alert-message">
        {alert.message_th}
      </p>
      <AlertActions alert={alert} />
      {urgent ? (
        <AckControl alertId={alert.id} ack={ack} />
      ) : (
        <p className="text-slate-800">{t("alerts.noAckNeeded")}</p>
      )}
      <Link
        href={`/area/${alert.area_id}`}
        className="inline-flex min-h-11 items-center gap-1 self-start font-bold text-blue-800 underline underline-offset-4"
      >
        {t("alerts.openArea")}
        <ArrowRightIcon />
      </Link>
    </article>
  );
}

function AckControl({ alertId, ack }: { alertId: number; ack: { synced: boolean } | null }) {
  const [sending, setSending] = useState(false);

  if (ack && !sending) {
    return (
      <p data-testid="alert-acked" className="flex items-start gap-2 font-bold text-green-900">
        {ack.synced ? <CheckIcon className="mt-1 size-6 shrink-0" /> : <ClockIcon className="mt-1 size-6 shrink-0" />}
        {ack.synced ? t("alerts.acked") : t("alerts.ackPendingSync")}
      </p>
    );
  }
  return (
    <button
      type="button"
      data-testid="alert-card-ack"
      disabled={sending}
      onClick={async () => {
        setSending(true);
        await alertStore().acknowledge(alertId);
        setSending(false);
      }}
      className="min-h-14 w-full rounded-2xl bg-red-800 px-4 text-xl font-extrabold text-white hover:bg-red-900 disabled:opacity-80"
    >
      {sending ? t("alerts.acking") : t("alerts.ack")}
    </button>
  );
}
