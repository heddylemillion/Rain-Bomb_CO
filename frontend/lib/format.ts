/**
 * Display formatting in Thai. Times from the API are UTC ISO strings; people in the pilot
 * tambons read them in Bangkok time. Formatting only rounds for display, it never changes a
 * value (iron rule 1).
 */

import { t } from "@/lib/i18n";

export const TIME_ZONE = "Asia/Bangkok";
const LOCALE = "th-TH";

const dateFormat = new Intl.DateTimeFormat(LOCALE, { timeZone: TIME_ZONE, day: "numeric", month: "short" });
const timeFormat = new Intl.DateTimeFormat(LOCALE, {
  timeZone: TIME_ZONE,
  hour: "2-digit",
  minute: "2-digit",
  hourCycle: "h23",
});
const listFormat = new Intl.ListFormat("th", { style: "long", type: "conjunction" });
const numberFormats = new Map<number, Intl.NumberFormat>();

function parse(iso: string): Date | null {
  const date = new Date(iso);
  return Number.isNaN(date.getTime()) ? null : date;
}

/** Day and short month ("9 Dec" in Thai) in Bangkok time. An unreadable timestamp is shown as it came. */
export function formatDate(iso: string): string {
  const date = parse(iso);
  return date ? dateFormat.format(date) : iso;
}

/** 24-hour "17:02" in Bangkok time. */
export function formatTime(iso: string): string {
  const date = parse(iso);
  return date ? timeFormat.format(date) : iso;
}

/** Date and time in Bangkok time (common.dateTime): the form every "updated at" uses. */
export function formatDateTime(iso: string): string {
  const date = parse(iso);
  return date ? t("common.dateTime", { date: dateFormat.format(date), time: timeFormat.format(date) }) : iso;
}

/** A number for display with at most `maxFractionDigits` decimals ("1,234.5"). */
export function formatNumber(value: number, maxFractionDigits = 0): string {
  let format = numberFormats.get(maxFractionDigits);
  if (!format) {
    format = new Intl.NumberFormat(LOCALE, { maximumFractionDigits: maxFractionDigits });
    numberFormats.set(maxFractionDigits, format);
  }
  return format.format(value);
}

/** Joins items as a Thai conjunction ("A B and C"). */
export function formatList(items: readonly string[]): string {
  return listFormat.format(items);
}
