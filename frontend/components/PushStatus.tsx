"use client";

import Link from "next/link";
import { useEffect, useSyncExternalStore } from "react";

import { BellIcon, BellOffIcon } from "@/components/icons";
import type { MessageKey } from "@/lib/i18n";
import { t } from "@/lib/i18n";
import { type PushState, pushStore, UNKNOWN_PUSH } from "@/lib/push";

const VIEW: Record<PushState, { labelKey: MessageKey; className: string; on: boolean }> = {
  unknown: { labelKey: "pushStatus.unknown", className: "border-white/70 text-white", on: false },
  on: { labelKey: "pushStatus.on", className: "border-green-950 bg-green-700 text-white", on: true },
  off: { labelKey: "pushStatus.off", className: "border-amber-950 bg-amber-300 text-amber-950", on: false },
  blocked: { labelKey: "pushStatus.blocked", className: "border-amber-950 bg-amber-300 text-amber-950", on: false },
  unsupported: { labelKey: "pushStatus.unsupported", className: "border-slate-400 bg-slate-700 text-white", on: false },
  "ios-needs-install": {
    labelKey: "pushStatus.iosNeedsInstall",
    className: "border-amber-950 bg-amber-300 text-amber-950",
    on: false,
  },
  "ios-too-old": { labelKey: "pushStatus.iosTooOld", className: "border-slate-400 bg-slate-700 text-white", on: false },
};

const subscribe = (listener: () => void) => pushStore().subscribe(listener);
const snapshot = () => pushStore().getSnapshot();
const serverSnapshot = () => UNKNOWN_PUSH;

/**
 * Whether this device receives alert notifications, in the header of every page (CLAUDE.md
 * section 10): on, not yet on, blocked in the settings, unsupported, or (iPhone) "install the
 * app first". Always a link to the onboarding page, where each case is explained. Icon and
 * words, never colour alone. The server renders the neutral "notifications" link.
 */
export function PushStatus() {
  const { state } = useSyncExternalStore(subscribe, snapshot, serverSnapshot);
  useEffect(() => {
    void pushStore().refresh();
  }, []);

  const view = VIEW[state];
  const Icon = view.on ? BellIcon : BellOffIcon;
  return (
    <Link
      href="/onboarding"
      data-testid="push-status"
      data-state={state}
      className={`inline-flex min-h-11 items-center gap-1.5 rounded-full border-2 px-3 py-1 font-bold leading-snug ${view.className}`}
    >
      {state === "unknown" ? <BellIcon /> : <Icon />}
      {t(view.labelKey)}
      <span className="sr-only">{t("pushStatus.hint")}</span>
    </Link>
  );
}
