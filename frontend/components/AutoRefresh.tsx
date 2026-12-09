"use client";

import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";

import { WarningIcon } from "@/components/icons";
import { formatDateTime } from "@/lib/format";
import { t } from "@/lib/i18n";

/** How often an open page fetches the newest scores. Scores change every worker cycle. */
export const REFRESH_INTERVAL_MS = 60_000;

/** app/ping/route.ts: answers when this server can be reached. */
export const REACHABILITY_URL = "/ping";
/** How long the reachability check may take before the page counts as cut off. */
export const REACHABILITY_TIMEOUT_MS = 8_000;

async function serverReachable(): Promise<boolean> {
  try {
    const response = await fetch(REACHABILITY_URL, {
      cache: "no-store",
      signal: AbortSignal.timeout(REACHABILITY_TIMEOUT_MS),
    });
    return response.ok;
  } catch {
    return false;
  }
}

/**
 * Re-renders the page's Server Components every minute while it is visible, as soon as a tab
 * left in the background is looked at again, when Next.js shows a page again that it had
 * kept hidden after a navigation (React Activity), and when the phone comes back online.
 * Scores and their "stale" labels are rendered on the server, so without this a page left
 * open would keep showing an old score as if it were current (iron rule 3).
 *
 * It refreshes only after checking that the server can be reached. A refresh that cannot
 * reach it makes Next.js fall back to a full page load, which would replace the warning page
 * with the browser's offline error page just when the network is worst. Instead the page
 * keeps the last scores, with their labels and update times, and shows a notice that they
 * may be out of date until a refresh gets through.
 *
 * This is the one Client Component outside the map/chat/push/sound list in CLAUDE.md
 * section 10: refreshing needs the browser's clock, visibility and connection (docs/adr/006).
 */
export function AutoRefresh({ intervalMs = REFRESH_INTERVAL_MS }: { intervalMs?: number }) {
  const router = useRouter();
  // Kept while Next.js hides the page, so showing it again knows how old its data is.
  const lastRefresh = useRef(0);
  /** When the data on screen was loaded, while a refresh cannot get through; else null. */
  const [cutOffSince, setCutOffSince] = useState<number | null>(null);

  useEffect(() => {
    let active = true;
    let checking = false;
    const cutOff = () => setCutOffSince(lastRefresh.current);

    const refresh = async () => {
      if (checking) return;
      if (!navigator.onLine) {
        cutOff();
        return;
      }
      checking = true;
      const reachable = await serverReachable();
      checking = false;
      if (!active) return;
      if (!reachable) {
        cutOff();
        return;
      }
      lastRefresh.current = Date.now();
      setCutOffSince(null);
      router.refresh();
    };

    // Timers can fire a little early; a refresh is due after 90% of the interval.
    const due = () => Date.now() - lastRefresh.current >= intervalMs * 0.9;
    const refreshIfDue = () => {
      if (document.visibilityState === "visible" && due()) void refresh();
    };
    const onOnline = () => void refresh();

    if (lastRefresh.current === 0) {
      lastRefresh.current = Date.now(); // first mount: the page was just rendered
    } else {
      refreshIfDue(); // shown again after a navigation away and back
    }
    const timer = window.setInterval(refreshIfDue, intervalMs);
    document.addEventListener("visibilitychange", refreshIfDue);
    window.addEventListener("online", onOnline);
    window.addEventListener("offline", cutOff);
    return () => {
      active = false;
      window.clearInterval(timer);
      document.removeEventListener("visibilitychange", refreshIfDue);
      window.removeEventListener("online", onOnline);
      window.removeEventListener("offline", cutOff);
    };
  }, [router, intervalMs]);

  if (cutOffSince === null) return null;
  return (
    <div
      role="status"
      data-testid="offline-notice"
      className="sticky top-0 z-20 flex items-start gap-3 rounded-xl border-2 border-amber-800 bg-amber-50 p-3 text-amber-950 shadow-md"
    >
      <WarningIcon className="mt-1 size-6 shrink-0" />
      <div>
        <p className="font-bold leading-snug">{t("refresh.offlineTitle")}</p>
        <p className="leading-snug">
          {t("refresh.offlineBody", { time: formatDateTime(new Date(cutOffSince).toISOString()) })}
        </p>
      </div>
    </div>
  );
}
