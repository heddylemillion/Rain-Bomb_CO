"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useMemo, useRef, useState, useSyncExternalStore } from "react";

import { AlertActions, AlertLabels } from "@/components/AlertDetails";
import { ArrowRightIcon, SpeakerIcon, SpeakerOffIcon, TierIcon } from "@/components/icons";
import { TierBadge } from "@/components/TierBadge";
import { ALERT_POLL_INTERVAL_MS, alertStore, bannerAlerts, NO_ALERTS } from "@/lib/alerts";
import type { ActiveAlert } from "@/lib/api";
import { t } from "@/lib/i18n";
import { parseSwMessage } from "@/lib/pwa";
import { createSiren, type Siren, type SoundState, vibrate } from "@/lib/sound";
import { TIER_STYLES } from "@/lib/tier";

const subscribe = (listener: () => void) => alertStore().subscribe(listener);
const snapshot = () => alertStore().getSnapshot();
const serverSnapshot = () => NO_ALERTS;

/**
 * Alerts in force, on every page (in the layout). CLAUDE.md section 7:
 * - urgent (high), not yet acknowledged on this device: a full-screen red overlay with the
 *   message, a siren while the app is open (a large "turn on sound" button when the browser
 *   blocks autoplay), vibration where supported, and a large acknowledge button. One alert
 *   at a time, newest first.
 * - advance (medium): a yellow card with the preparation checklist that does not block the
 *   page and needs no acknowledgement; "hide" removes it on this device.
 * - on /alerts, which lists every alert with its own acknowledge button, neither is shown;
 *   a red bar keeps the siren control there while urgent alerts are unacknowledged.
 * Every alert carries its simulated / stale labels and update time.
 *
 * The list is polled every 30 s while the app is visible, at once when it is shown again
 * or back online, and when the service worker reports a push. Nothing is rendered on the
 * server: alerts and acknowledgements are per device.
 */
export function AlertBanner() {
  const state = useSyncExternalStore(subscribe, snapshot, serverSnapshot);
  const pathname = usePathname();
  const { urgent, advance } = useMemo(
    () => bannerAlerts(state.alerts, state.acked, state.hidden, state.followed),
    [state],
  );

  useEffect(() => {
    const store = alertStore();
    const refreshIfVisible = () => {
      if (document.visibilityState === "visible") void store.refresh();
    };
    const onMessage = (event: MessageEvent) => {
      const message = parseSwMessage(event.data);
      if (message?.kind === "push" && message.payload.type === "alert") void store.refresh();
    };
    void store.refresh();
    const timer = window.setInterval(refreshIfVisible, ALERT_POLL_INTERVAL_MS);
    document.addEventListener("visibilitychange", refreshIfVisible);
    window.addEventListener("online", refreshIfVisible);
    const container = "serviceWorker" in navigator ? navigator.serviceWorker : null;
    container?.addEventListener("message", onMessage);
    return () => {
      window.clearInterval(timer);
      document.removeEventListener("visibilitychange", refreshIfVisible);
      window.removeEventListener("online", refreshIfVisible);
      container?.removeEventListener("message", onMessage);
    };
  }, []);

  const current = urgent[0] ?? null;
  const sound = useSiren(current?.id ?? null);
  // /alerts is where alerts are handled: it lists every alert with its own acknowledge
  // button, so there the banner keeps only the siren control instead of covering the list.
  const onAlertsPage = pathname === "/alerts";

  return (
    <>
      {current && !onAlertsPage && (
        <UrgentAlert
          key={current.id}
          alert={current}
          index={1}
          total={urgent.length}
          sound={sound}
          onAck={() => void alertStore().acknowledge(current.id)}
        />
      )}
      {current && onAlertsPage && <UrgentSoundBar count={urgent.length} sound={sound} />}
      {!onAlertsPage && advance.length > 0 && (
        <div className="mx-auto flex w-full max-w-3xl flex-col gap-3 px-4 pt-4">
          {advance.map((alert) => (
            <AdvanceAlert key={alert.id} alert={alert} onHide={() => alertStore().hide(alert.id)} />
          ))}
        </div>
      )}
    </>
  );
}

interface SoundControl {
  state: SoundState;
  /** Start (or restart after "mute") from a tap, which browsers accept as permission. */
  play(): void;
  mute(): void;
}

/**
 * The siren plays while an urgent alert is shown, until it is acknowledged or muted. Muting
 * holds for that alert only: the next urgent alert sounds again.
 */
function useSiren(alertId: number | null): SoundControl {
  // createSiren() touches no browser API until start().
  const [siren] = useState<Siren>(() => createSiren());
  const [state, setState] = useState<SoundState>("idle");
  const [mutedId, setMutedId] = useState<number | null>(null);

  useEffect(() => siren.onChange(setState), [siren]);

  useEffect(() => {
    if (alertId === null || alertId === mutedId) siren.stop();
    else void siren.start();
  }, [siren, alertId, mutedId]);

  useEffect(() => () => siren.stop(), [siren]);

  return {
    state,
    play() {
      setMutedId(null);
      void siren.start();
      vibrate("high");
    },
    mute() {
      setMutedId(alertId);
      siren.stop();
    },
  };
}

function UrgentAlert({
  alert,
  index,
  total,
  sound,
  onAck,
}: {
  alert: ActiveAlert;
  index: number;
  total: number;
  sound: SoundControl;
  onAck: () => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const title = useRef<HTMLHeadingElement>(null);

  useEffect(() => {
    // A modal dialog sits above everything (the map too) and makes the page behind inert.
    const element = dialog.current;
    if (element && !element.open) element.showModal();
    // Start reading at the title, not on a button that a stray tap or Enter would press.
    title.current?.focus();
    vibrate("high");
    return () => element?.close();
  }, []);

  const titleId = `urgent-alert-${alert.id}-title`;
  const messageId = `urgent-alert-${alert.id}-message`;
  return (
    <dialog
      ref={dialog}
      data-testid="alert-banner"
      data-alert-id={alert.id}
      role="alertdialog"
      aria-labelledby={titleId}
      aria-describedby={messageId}
      // Escape must not dismiss an urgent alert: it needs an acknowledgement.
      onCancel={(event) => event.preventDefault()}
      className="m-0 h-dvh max-h-none w-full max-w-none overflow-y-auto border-0 bg-red-800 p-0 text-white backdrop:bg-red-950"
    >
      <div className="mx-auto flex min-h-full w-full max-w-3xl flex-col gap-4 px-4 py-6">
        <p className="flex items-center gap-2 text-xl font-extrabold" data-testid="alert-banner-label">
          <TierIcon tier="high" className="size-8 shrink-0" />
          <span>{t("banner.urgentLabel")}</span>
          {total > 1 && <span className="font-bold">({t("banner.counter", { index, total })})</span>}
        </p>
        <h2
          ref={title}
          id={titleId}
          tabIndex={-1}
          className="text-3xl font-extrabold leading-tight outline-none"
          data-testid="alert-banner-title"
        >
          {t("banner.title", { name: alert.name_th })}
        </h2>
        <AlertLabels alert={alert} />
        <p id={messageId} className="text-xl leading-relaxed" data-testid="alert-banner-message">
          {alert.message_th}
        </p>

        <SoundControls sound={sound} />

        <button
          type="button"
          data-testid="alert-ack"
          onClick={onAck}
          className="min-h-16 w-full rounded-2xl border-4 border-red-950 bg-white px-4 text-2xl font-extrabold text-red-900 hover:bg-red-50 focus-visible:outline-4 focus-visible:outline-offset-2 focus-visible:outline-white"
        >
          {t("banner.ack")}
        </button>
        <p className="text-center">{t("banner.ackHint")}</p>

        <AlertActions alert={alert} className="rounded-2xl bg-white p-4 text-slate-900" />
        <p className="leading-relaxed">{t("common.officialNotice")}</p>
      </div>
    </dialog>
  );
}

/**
 * Mute while the siren plays; otherwise turn it on. When the browser blocked autoplay, the
 * "turn on sound" button is large and explained: its tap is what browsers accept.
 */
function SoundControls({ sound }: { sound: SoundControl }) {
  if (sound.state === "unsupported") return null;
  if (sound.state === "playing") {
    return (
      <button
        type="button"
        data-testid="alert-sound"
        data-sound={sound.state}
        onClick={sound.mute}
        className="inline-flex min-h-12 items-center justify-center gap-2 self-start rounded-xl border-2 border-white px-4 font-bold hover:bg-red-900"
      >
        <SpeakerOffIcon className="size-6" />
        {t("banner.soundOff")}
      </button>
    );
  }
  const blocked = sound.state === "blocked";
  return (
    <>
      {blocked && (
        <p className="font-bold" data-testid="alert-sound-blocked">
          {t("banner.soundBlocked")}
        </p>
      )}
      <button
        type="button"
        data-testid="alert-sound"
        data-sound={sound.state}
        onClick={sound.play}
        className={`inline-flex items-center justify-center gap-2 rounded-xl border-2 border-white font-extrabold hover:bg-red-900 ${
          blocked ? "min-h-16 w-full text-2xl" : "min-h-12 self-start px-4"
        }`}
      >
        <SpeakerIcon className="size-7" />
        {t("banner.soundOn")}
      </button>
    </>
  );
}

/** On /alerts: urgent alerts are acknowledged in the list; this keeps the siren in reach. */
function UrgentSoundBar({ count, sound }: { count: number; sound: SoundControl }) {
  useEffect(() => {
    vibrate("high");
  }, []);
  return (
    <div
      role="alert"
      data-testid="alert-sound-bar"
      className="sticky top-0 z-30 bg-red-800 text-white shadow-md"
    >
      <div className="mx-auto flex w-full max-w-3xl flex-col gap-3 px-4 py-3">
        <p className="flex items-start gap-2 text-lg font-extrabold leading-snug">
          <TierIcon tier="high" className="mt-0.5 size-7 shrink-0" />
          {t("banner.pendingOnPage", { count })}
        </p>
        <SoundControls sound={sound} />
      </div>
    </div>
  );
}

function AdvanceAlert({ alert, onHide }: { alert: ActiveAlert; onHide: () => void }) {
  const titleId = `advance-alert-${alert.id}-title`;
  return (
    <section
      role="status"
      aria-labelledby={titleId}
      data-testid="advance-alert"
      data-alert-id={alert.id}
      className="flex flex-col gap-3 rounded-2xl border-2 border-l-[10px] border-amber-800 bg-amber-50 p-4 text-amber-950 shadow-sm"
      style={{ borderLeftColor: TIER_STYLES.medium.fill }}
    >
      <h2 id={titleId} className="flex items-start gap-2 text-xl font-bold leading-snug">
        <TierIcon tier="medium" className="mt-1 size-6 shrink-0" />
        {t("banner.advanceTitle", { name: alert.name_th })}
      </h2>
      <div>
        <TierBadge tier="medium" />
      </div>
      <AlertLabels alert={alert} />
      <p className="leading-relaxed">{alert.message_th}</p>
      <AlertActions alert={alert} />
      <div className="flex flex-wrap gap-3">
        <Link
          href={`/area/${alert.area_id}`}
          className="inline-flex min-h-11 items-center gap-1 rounded-xl border-2 border-amber-900 px-4 font-bold hover:bg-amber-100"
        >
          {t("alerts.openArea")}
          <ArrowRightIcon />
        </Link>
        <button
          type="button"
          data-testid="advance-hide"
          onClick={onHide}
          className="inline-flex min-h-11 items-center rounded-xl px-4 font-bold underline underline-offset-4 hover:bg-amber-100"
        >
          {t("banner.hide")}
        </button>
      </div>
    </section>
  );
}
