import { CheckIcon } from "@/components/icons";
import { SimulatedBadge } from "@/components/SimulatedBadge";
import { StaleBadge } from "@/components/StaleBadge";
import type { ActiveAlert } from "@/lib/api";
import { formatDateTime } from "@/lib/format";
import { t } from "@/lib/i18n";

/**
 * The labels and times every alert carries wherever it is shown (iron rules 2 and 3): the
 * "simulated" and "stale" badges of the score that raised it, and when that score was
 * computed. Badges render nothing for real, fresh data.
 */
export function AlertLabels({ alert, showSentAt = false }: { alert: ActiveAlert; showSentAt?: boolean }) {
  return (
    <>
      <div className="flex flex-wrap items-center gap-2 empty:hidden">
        <SimulatedBadge simulated={alert.is_simulated} />
        <StaleBadge isStale={alert.is_stale} />
      </div>
      <p data-testid="alert-updated-at">{t("common.updatedAt", { time: formatDateTime(alert.computed_at) })}</p>
      {showSentAt && alert.sent_at && (
        <p data-testid="alert-sent-at">{t("alerts.sentAt", { time: formatDateTime(alert.sent_at) })}</p>
      )}
    </>
  );
}

/** The checklist from the reviewed action templates (actions_th), as the API sent it. */
export function AlertActions({
  alert,
  className = "",
  headingLevel = 3,
}: {
  alert: ActiveAlert;
  className?: string;
  headingLevel?: 2 | 3;
}) {
  if (alert.actions_th.length === 0) return null;
  const Heading = headingLevel === 2 ? "h2" : "h3";
  return (
    <section data-testid="alert-actions" className={`flex flex-col gap-2 ${className}`}>
      <Heading className="text-lg font-bold">
        {t(alert.tier === "high" ? "alerts.actionsTitle" : "alerts.prepareTitle")}
      </Heading>
      <ul className="flex flex-col gap-2">
        {alert.actions_th.map((action) => (
          <li key={action} className="flex items-start gap-2 leading-snug">
            <CheckIcon className="mt-0.5 size-5 shrink-0" />
            <span>{action}</span>
          </li>
        ))}
      </ul>
    </section>
  );
}
