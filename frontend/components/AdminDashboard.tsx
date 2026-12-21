"use client";

import { useState } from "react";

import { SimulatedBadge } from "@/components/SimulatedBadge";
import { browserApi } from "@/lib/browser-api";
import type { AdminMetrics, AdminPendingAlerts, AdminReportList } from "@/lib/api";
import { formatDateTime } from "@/lib/format";
import { t } from "@/lib/i18n";

export function AdminDashboard() {
  const [token, setToken] = useState("");
  const [status, setStatus] = useState("");
  const [pending, setPending] = useState<AdminPendingAlerts["items"]>([]);
  const [reports, setReports] = useState<AdminReportList | null>(null);
  const [metrics, setMetrics] = useState<AdminMetrics | null>(null);

  async function login(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setStatus("");
    const form = new FormData(event.currentTarget);
    try {
      const result = await browserApi().loginAdmin({
        email: String(form.get("email") ?? ""),
        password: String(form.get("password") ?? ""),
      });
      setToken(result.access_token);
      await load(result.access_token);
    } catch {
      setStatus(t("admin.loginFailed"));
    }
  }

  async function load(accessToken: string) {
    try {
      const [pendingRows, reportRows, metricsRows] = await Promise.all([
        browserApi().getPendingAdminAlerts(accessToken),
        browserApi().getAdminReports(accessToken),
        browserApi().getAdminMetrics(accessToken),
      ]);
      setPending(pendingRows.items);
      setReports(reportRows);
      setMetrics(metricsRows);
    } catch {
      setStatus(t("admin.loadFailed"));
    }
  }

  async function act(action: "approve" | "cancel" | "verify", id: number) {
    try {
      if (action === "verify") {
        await browserApi().verifyAdminReport(id, token);
      } else if (action === "approve") {
        await browserApi().approveAdminAlert(id, token);
      } else {
        await browserApi().cancelAdminAlert(id, token);
      }
      await load(token);
    } catch {
      setStatus(t("admin.loadFailed"));
    }
  }

  async function exportCsv() {
    try {
      const csv = await browserApi().getAdminReportsCsv(token);
      const url = URL.createObjectURL(new Blob([csv], { type: "text/csv;charset=utf-8" }));
      const link = document.createElement("a");
      link.href = url;
      link.download = "verified-community-labels.csv";
      link.click();
      URL.revokeObjectURL(url);
    } catch {
      setStatus(t("admin.loadFailed"));
    }
  }

  if (!token) {
    return (
      <form className="flex max-w-md flex-col gap-3 rounded-lg border border-slate-300 bg-white p-4" onSubmit={login}>
        <label className="font-bold">
          {t("admin.email")}
          <input name="email" type="email" required className="mt-1 min-h-12 w-full rounded border px-3" />
        </label>
        <label className="font-bold">
          {t("admin.password")}
          <input name="password" type="password" minLength={8} required className="mt-1 min-h-12 w-full rounded border px-3" />
        </label>
        <button type="submit" className="min-h-12 rounded bg-slate-900 px-4 font-bold text-white">
          {t("admin.login")}
        </button>
        {status && <p role="alert" className="font-bold">{status}</p>}
      </form>
    );
  }

  return (
    <div className="flex flex-col gap-6">
      <div className="flex justify-end">
        <button type="button" onClick={() => setToken("")} className="min-h-11 rounded border px-4 font-bold">
          {t("admin.logout")}
        </button>
      </div>
      {status && <p role="alert" className="font-bold">{status}</p>}
      <section className="rounded-lg border border-slate-300 bg-white p-4">
        <h2 className="text-xl font-bold">{t("admin.pendingAlerts")}</h2>
        {pending.length === 0 ? <p>{t("admin.nonePending")}</p> : (
          <div className="mt-3 flex flex-col gap-3">
            {pending.map((alert) => (
              <article key={alert.id} className="rounded border p-3">
                <p className="font-bold">#{alert.id} · {alert.tier} · {t("admin.alertArea")} {alert.area_id}</p>
                <p>{alert.message_th}</p>
                <p>{t("common.updatedAt", { time: formatDateTime(alert.computed_at) })}</p>
                <SimulatedBadge simulated={alert.is_simulated} />
                <div className="mt-2 flex gap-2">
                  <button type="button" onClick={() => void act("approve", alert.id)} className="min-h-11 rounded bg-green-800 px-4 font-bold text-white">
                    {t("admin.approve")}
                  </button>
                  <button type="button" onClick={() => void act("cancel", alert.id)} className="min-h-11 rounded bg-red-800 px-4 font-bold text-white">
                    {t("admin.cancel")}
                  </button>
                </div>
              </article>
            ))}
          </div>
        )}
      </section>
      <section className="rounded-lg border border-slate-300 bg-white p-4">
        <div className="flex items-center justify-between gap-3">
          <h2 className="text-xl font-bold">{t("admin.reports")}</h2>
          <button type="button" onClick={() => void exportCsv()} className="min-h-11 rounded border px-3 font-bold">
            {t("admin.export")}
          </button>
        </div>
        {!reports || reports.items.length === 0 ? <p className="mt-3">{t("admin.noneReports")}</p> : (
          <div className="mt-3 flex flex-col gap-2">
            {reports.items.map((report) => (
              <article key={report.id} className="flex flex-wrap items-center justify-between gap-2 rounded border p-3">
                <p>#{report.id} · {t("admin.alertArea")} {report.area_id} · {report.flooded ? t("report.flooded") : t("report.notFlooded")}</p>
                <p>{t("common.updatedAt", { time: formatDateTime(report.computed_at) })}</p>
                {report.verified ? (
                  <span className="font-bold">{t("admin.verified")}</span>
                ) : (
                  <button type="button" onClick={() => void act("verify", report.id)} className="min-h-11 rounded bg-slate-900 px-3 font-bold text-white">
                    {t("admin.verify")}
                  </button>
                )}
              </article>
            ))}
          </div>
        )}
      </section>
      {metrics && (
        <section className="grid gap-3 rounded-lg border border-slate-300 bg-white p-4 sm:grid-cols-2">
          <h2 className="text-xl font-bold sm:col-span-2">{t("admin.metrics")}</h2>
          <p className="text-sm sm:col-span-2">{t("admin.metricsNote")}</p>
          <div className="flex items-center gap-2 text-sm sm:col-span-2">
            <span>{t("common.updatedAt", { time: formatDateTime(metrics.computed_at) })}</span>
            <SimulatedBadge simulated={metrics.is_simulated} />
          </div>
          <p>{t("admin.reportCount")}: <strong>{metrics.report_count}</strong></p>
          <p>{t("admin.verifiedCount")}: <strong>{metrics.verified_report_count}</strong></p>
          <p>{t("admin.hitRate")}: <strong>{Math.round(metrics.hit_rate * 100)}%</strong></p>
          <p>{t("admin.falseAlarm")}: <strong>{Math.round(metrics.false_alarm_rate * 100)}%</strong></p>
          <p>{t("admin.ackRate")}: <strong>{Math.round(metrics.ack_rate * 100)}%</strong></p>
          <p>{t("admin.averageAck")}: <strong>{metrics.average_ack_minutes ?? "-"}</strong></p>
        </section>
      )}
    </div>
  );
}
