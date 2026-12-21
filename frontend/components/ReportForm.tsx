"use client";

import { useEffect, useState } from "react";

import { browserApi } from "@/lib/browser-api";
import { t } from "@/lib/i18n";

export function ReportForm() {
  const [areas, setAreas] = useState<Array<{ id: number; name_th: string }>>([]);
  const [status, setStatus] = useState("");
  const [submitting, setSubmitting] = useState(false);

  useEffect(() => {
    void browserApi()
      .listAreas()
      .then((collection) => setAreas(
        collection.features.map((feature) => ({
          id: feature.properties.area_id,
          name_th: feature.properties.name_th,
        })),
      ))
      .catch(() => setAreas([]));
  }, []);

  function useLocation() {
    navigator.geolocation?.getCurrentPosition(
      (position) => {
        const lat = document.querySelector<HTMLInputElement>("[name=lat]");
        const lon = document.querySelector<HTMLInputElement>("[name=lon]");
        if (lat) lat.value = position.coords.latitude.toFixed(3);
        if (lon) lon.value = position.coords.longitude.toFixed(3);
      },
      () => setStatus(t("report.locationDenied")),
      { enableHighAccuracy: true, timeout: 10_000 },
    );
  }

  async function submit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const body = new FormData(form);
    setSubmitting(true);
    setStatus("");
    try {
      await browserApi().submitReport(body);
      setStatus(t("report.success"));
      form.reset();
    } catch {
      setStatus(t("report.failed"));
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <form className="flex flex-col gap-4 rounded-lg border border-slate-300 bg-white p-4" onSubmit={submit}>
      <label className="font-bold">
        {t("report.area")}
        <select name="area_id" required className="mt-1 min-h-12 w-full rounded border px-3">
          <option value="">{t("report.chooseArea")}</option>
          {areas.map((area) => (
            <option key={area.id} value={area.id}>{area.name_th}</option>
          ))}
        </select>
      </label>
      <fieldset className="flex flex-col gap-2">
        <legend className="font-bold">{t("report.resultLabel")}</legend>
        <label><input type="radio" name="flooded" value="true" required /> {t("report.flooded")}</label>
        <label><input type="radio" name="flooded" value="false" /> {t("report.notFlooded")}</label>
      </fieldset>
      <label className="font-bold">
        {t("report.depth")}
        <input name="depth_cm" type="number" min="0" max="32767" className="mt-1 min-h-12 w-full rounded border px-3" />
      </label>
      <div className="grid grid-cols-2 gap-3">
        <label className="font-bold">
          {t("report.lat")}
          <input name="lat" type="number" step="0.001" min="-90" max="90" className="mt-1 min-h-12 w-full rounded border px-3" />
        </label>
        <label className="font-bold">
          {t("report.lon")}
          <input name="lon" type="number" step="0.001" min="-180" max="180" className="mt-1 min-h-12 w-full rounded border px-3" />
        </label>
      </div>
      <button type="button" onClick={useLocation} className="min-h-11 rounded border border-slate-400 px-3 font-bold">
        {t("report.useLocation")}
      </button>
      <label className="font-bold">
        {t("report.photo")}
        <input name="photo" type="file" accept="image/jpeg,image/png,image/webp" className="mt-1 block w-full" />
      </label>
      <button type="submit" disabled={submitting} className="min-h-12 rounded bg-slate-900 px-4 font-bold text-white">
        {submitting ? t("report.submitting") : t("report.submit")}
      </button>
      {status && <p role="status" className="font-bold">{status}</p>}
    </form>
  );
}
