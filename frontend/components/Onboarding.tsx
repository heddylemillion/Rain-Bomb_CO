"use client";

import { type ReactNode, type RefObject, use, useEffect, useRef, useState, useSyncExternalStore } from "react";
import { browser } from "react-dom";

import {
  AddToHomeIcon,
  BellIcon,
  BellOffIcon,
  CheckIcon,
  DownloadIcon,
  InfoIcon,
  ShareIcon,
  SpeakerIcon,
  WarningIcon,
} from "@/components/icons";
import { SimulatedBadge } from "@/components/SimulatedBadge";
import { alertStore } from "@/lib/alerts";
import { browserApi } from "@/lib/browser-api";
import { formatList, formatTime } from "@/lib/format";
import { type MessageKey, t } from "@/lib/i18n";
import { browserStorage } from "@/lib/local-store";
import type { AreaChoice } from "@/lib/loaders";
import {
  browserPushDevice,
  disablePush,
  enablePush,
  fetchVapidKey,
  loadFollowedAreas,
  type PushSnapshot,
  pushStore,
  saveFollowedAreas,
  sendTestNotification,
  UNKNOWN_PUSH,
} from "@/lib/push";
import {
  type BrowserCapabilities,
  browserCapabilities,
  formatVersion,
  hasInstallPrompt,
  parseSwMessage,
  promptInstall,
  type PushSupport,
  pushSupport,
  subscribeInstallPrompt,
} from "@/lib/pwa";
import { createSiren, vibrate } from "@/lib/sound";

const subscribePush = (listener: () => void) => pushStore().subscribe(listener);
const pushSnapshot = () => pushStore().getSnapshot();
const serverPush = () => UNKNOWN_PUSH;

/** How long the "test the siren" button plays it. */
const SOUND_TEST_SECONDS = 3;

type Notice = { tone: "ok" | "info" | "error"; text: string } | null;

/**
 * The three onboarding steps (CLAUDE.md section 7, BUILD_PLAN phase 6): install the app,
 * choose tambons and turn notifications on, send a test notification. Which instructions
 * apply depends on the phone (iPhone, Android, computer), so this renders in the browser
 * only (use(browser()) suspends on the server; the page shows its loading text until then).
 */
export function Onboarding({ areas }: { areas: AreaChoice[] | null }) {
  use(browser("The onboarding steps depend on the phone and browser."));
  const [caps] = useState<BrowserCapabilities>(browserCapabilities);
  const support = pushSupport(caps);
  const push = useSyncExternalStore(subscribePush, pushSnapshot, serverPush);
  const [testReceived, setTestReceived] = useState(false);

  useEffect(() => {
    void pushStore().refresh();
    const container = "serviceWorker" in navigator ? navigator.serviceWorker : null;
    const onMessage = (event: MessageEvent) => {
      const message = parseSwMessage(event.data);
      if (message?.kind === "push" && message.payload.type === "test") setTestReceived(true);
    };
    container?.addEventListener("message", onMessage);
    return () => container?.removeEventListener("message", onMessage);
  }, []);

  return (
    <ol className="flex flex-col gap-4" data-testid="onboarding-steps" data-support={support} data-os={caps.platform.os}>
      <Step number={1} title={t("onboarding.install.title")} done={caps.standalone} testId="step-install">
        <InstallStep caps={caps} />
      </Step>
      <Step number={2} title={t("onboarding.enable.title")} done={push.state === "on"} testId="step-enable">
        <EnableStep areas={areas} support={support} push={push} />
      </Step>
      <Step number={3} title={t("onboarding.test.title")} done={testReceived} testId="step-test">
        <TestStep push={push} received={testReceived} />
      </Step>
    </ol>
  );
}

function Step({
  number,
  title,
  done,
  testId,
  children,
}: {
  number: number;
  title: string;
  done: boolean;
  testId: string;
  children: ReactNode;
}) {
  return (
    <li
      data-testid={testId}
      data-done={done}
      className="flex flex-col gap-3 rounded-2xl border-2 border-slate-300 bg-white p-4 shadow-sm"
    >
      <div className="flex items-start gap-3">
        <span
          aria-hidden="true"
          className={`flex size-10 shrink-0 items-center justify-center rounded-full text-xl font-extrabold text-white ${
            done ? "bg-green-700" : "bg-slate-900"
          }`}
        >
          {done ? <CheckIcon className="size-7" /> : number}
        </span>
        <div>
          <p className="font-bold text-slate-700">{t("onboarding.stepLabel", { number })}</p>
          <h2 className="text-xl font-bold leading-snug">{title}</h2>
        </div>
      </div>
      {done && (
        <p className="flex items-center gap-2 font-bold text-green-900" data-testid="step-done">
          <CheckIcon className="size-6 shrink-0" />
          {t("onboarding.stepDone")}
        </p>
      )}
      {children}
    </li>
  );
}

function Message({ notice, testId }: { notice: Notice; testId: string }) {
  // Always rendered, so screen readers announce changes (a live region must exist first).
  const tone = notice?.tone ?? "info";
  const Icon = tone === "ok" ? CheckIcon : tone === "error" ? WarningIcon : InfoIcon;
  const style =
    tone === "ok"
      ? "border-green-800 bg-green-50 text-green-950"
      : tone === "error"
        ? "border-red-800 bg-red-50 text-red-950"
        : "border-slate-400 bg-slate-50 text-slate-900";
  return (
    <div role="status" data-testid={testId} data-tone={notice ? tone : undefined}>
      {notice && (
        <p className={`flex items-start gap-2 rounded-xl border-2 p-3 font-bold leading-snug ${style}`}>
          <Icon className="mt-0.5 size-6 shrink-0" />
          <span>{notice.text}</span>
        </p>
      )}
    </div>
  );
}

const PRIMARY_BUTTON =
  "inline-flex min-h-14 w-full items-center justify-center gap-2 rounded-2xl bg-blue-800 px-4 text-xl font-extrabold text-white hover:bg-blue-900 disabled:opacity-70";
const SECONDARY_BUTTON =
  "inline-flex min-h-12 items-center justify-center gap-2 rounded-xl border-2 border-blue-800 px-4 font-bold text-blue-800 hover:bg-blue-50 disabled:opacity-70";

// ---------------------------------------------------------------------------------------
// Step 1: install

const subscribeInstall = (listener: () => void) => subscribeInstallPrompt(listener);
const noInstallPrompt = () => false;

function InstallStep({ caps }: { caps: BrowserCapabilities }) {
  const canPrompt = useSyncExternalStore(subscribeInstall, hasInstallPrompt, noInstallPrompt);
  const [notice, setNotice] = useState<Notice>(null);
  const { platform } = caps;

  if (caps.standalone) {
    return <p data-testid="install-done">{t("onboarding.install.installed")}</p>;
  }

  const installButton = canPrompt && (
    <button
      type="button"
      data-testid="install-button"
      className={PRIMARY_BUTTON}
      onClick={async () => {
        const outcome = await promptInstall();
        if (outcome === "accepted") setNotice({ tone: "ok", text: t("onboarding.install.installAccepted") });
      }}
    >
      <DownloadIcon className="size-7" />
      {t("onboarding.install.installButton")}
    </button>
  );

  if (platform.os === "ios") {
    const tooOld = pushSupport(caps) === "ios-too-old" && platform.iosVersion;
    return (
      <div className="flex flex-col gap-3" data-testid="install-ios">
        {tooOld && (
          <p className="flex items-start gap-2 font-bold text-red-900" data-testid="ios-too-old">
            <WarningIcon className="mt-1 size-6 shrink-0" />
            {t("onboarding.install.iosTooOld", { version: formatVersion(platform.iosVersion!) })}
          </p>
        )}
        <p className="leading-relaxed">{t("onboarding.install.iosBody")}</p>
        {platform.iosBrowser === "other" && (
          <p className="flex items-start gap-2 font-bold text-amber-950" data-testid="ios-other-browser">
            <WarningIcon className="mt-1 size-6 shrink-0" />
            {t("onboarding.install.iosOtherBrowser")}
          </p>
        )}
        <h3 className="text-lg font-bold">{t("onboarding.install.iosStepsTitle")}</h3>
        <ol className="flex flex-col gap-3" data-testid="ios-steps">
          <IosStep number={1}>{t("onboarding.install.iosStep1")}</IosStep>
          <IosStep number={2} icon={<ShareIcon className="size-7 text-blue-800" />}>
            {t("onboarding.install.iosStep2")}
          </IosStep>
          <IosStep number={3} icon={<AddToHomeIcon className="size-7 text-blue-800" />}>
            {t("onboarding.install.iosStep3")}
          </IosStep>
          <IosStep number={4}>{t("onboarding.install.iosStep4")}</IosStep>
        </ol>
        <p className="text-slate-800" data-testid="ios-version-note">
          {t("onboarding.install.iosVersionNote")}
        </p>
      </div>
    );
  }

  return (
    <div className="flex flex-col gap-3" data-testid={platform.os === "android" ? "install-android" : "install-other"}>
      <p className="leading-relaxed">
        {t(platform.os === "android" ? "onboarding.install.androidBody" : "onboarding.install.otherBody")}
      </p>
      {installButton}
      {platform.os === "android" && !canPrompt && <p className="leading-relaxed">{t("onboarding.install.androidManual")}</p>}
      <Message notice={notice} testId="install-message" />
    </div>
  );
}

function IosStep({ number, icon, children }: { number: number; icon?: ReactNode; children: ReactNode }) {
  return (
    <li className="flex items-start gap-3">
      <span
        aria-hidden="true"
        className="flex size-8 shrink-0 items-center justify-center rounded-full border-2 border-slate-900 font-bold"
      >
        {number}
      </span>
      <span className="flex flex-1 items-start gap-2 leading-snug">
        <span>{children}</span>
        {icon}
      </span>
    </li>
  );
}

// ---------------------------------------------------------------------------------------
// Step 2: choose tambons and turn notifications on

const BLOCKERS: Partial<Record<PushSupport, MessageKey>> = {
  "ios-needs-install": "onboarding.enable.needsInstall",
  "ios-too-old": "onboarding.enable.tooOld",
  unsupported: "onboarding.enable.unsupported",
};

/** Fetch the VAPID key into `holder`; a failed fetch clears it, so the next tap tries again. */
function fetchKeyInto(holder: RefObject<Promise<string | null> | null>): Promise<string | null> {
  const pending = fetchVapidKey(browserApi());
  holder.current = pending;
  pending.catch(() => {
    if (holder.current === pending) holder.current = null;
  });
  return pending;
}

function EnableStep({
  areas,
  support: pushSupported,
  push,
}: {
  areas: AreaChoice[] | null;
  support: PushSupport;
  push: PushSnapshot;
}) {
  const [selected, setSelected] = useState<number[]>(() => {
    const known = new Set(areas?.map((area) => area.id));
    return loadFollowedAreas(browserStorage()).filter((id) => known.has(id));
  });
  const [following, setFollowing] = useState<number[]>(() => loadFollowedAreas(browserStorage()));
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<Notice>(null);
  // Fetched when the page opens, so the tap goes straight to the permission prompt.
  const vapidKey = useRef<Promise<string | null> | null>(null);

  useEffect(() => {
    if (pushSupported === "supported") void fetchKeyInto(vapidKey).catch(() => undefined);
  }, [pushSupported]);

  const blocker = BLOCKERS[pushSupported];
  if (blocker) {
    return (
      <p className="flex items-start gap-2 font-bold text-amber-950" data-testid="enable-blocked">
        <BellOffIcon className="mt-1 size-6 shrink-0" />
        {t(blocker)}
      </p>
    );
  }
  if (!areas) {
    return (
      <div className="flex flex-col gap-3">
        <p className="flex items-start gap-2 font-bold text-red-900" role="alert" data-testid="areas-unavailable">
          <WarningIcon className="mt-1 size-6 shrink-0" />
          {t("onboarding.enable.areasUnavailable")}
        </p>
        <a href="/onboarding" className={SECONDARY_BUTTON + " self-start"}>
          {t("common.retry")}
        </a>
      </div>
    );
  }

  const isOn = push.state === "on";
  const names = (ids: readonly number[]) =>
    formatList(areas.filter((area) => ids.includes(area.id)).map((area) => area.name));

  const getKey = () => vapidKey.current ?? fetchKeyInto(vapidKey);

  async function turnOn() {
    if (selected.length === 0) {
      setNotice({ tone: "error", text: t("onboarding.enable.noAreaChosen") });
      return;
    }
    setBusy(true);
    setNotice({ tone: "info", text: t("onboarding.enable.working") });
    const outcome = await enablePush(browserApi(), browserPushDevice, getKey, selected);
    if (outcome.status === "on") {
      saveFollowedAreas(browserStorage(), outcome.areaIds);
      setFollowing(outcome.areaIds);
      void alertStore().refresh(); // the banner shows the followed tambons' alerts
      setNotice({
        tone: "ok",
        text: isOn ? t("onboarding.enable.saved") : t("onboarding.enable.on", { areas: names(outcome.areaIds) }),
      });
    } else {
      const key: Record<typeof outcome.status, MessageKey> = {
        denied: "onboarding.enable.denied",
        dismissed: "onboarding.enable.dismissed",
        "server-off": "onboarding.enable.serverOff",
        failed: "onboarding.enable.failed",
      };
      setNotice({ tone: "error", text: t(key[outcome.status]) });
    }
    await pushStore().refresh();
    setBusy(false);
  }

  async function turnOff() {
    setBusy(true);
    const outcome = await disablePush(browserApi(), browserPushDevice);
    setNotice(
      outcome === "off"
        ? { tone: "info", text: t("onboarding.enable.off") }
        : { tone: "error", text: t("onboarding.enable.failed") },
    );
    await pushStore().refresh();
    setBusy(false);
  }

  const followingNames = isOn ? names(following) : "";
  return (
    <div className="flex flex-col gap-3">
      {isOn && (
        <p className="flex items-start gap-2 font-bold text-green-900" data-testid="enable-on">
          <BellIcon className="mt-1 size-6 shrink-0" />
          {followingNames
            ? t("onboarding.enable.on", { areas: followingNames })
            : t("onboarding.enable.onUnknownAreas")}
        </p>
      )}
      {/* Unless the message below just said so. */}
      {push.state === "blocked" && notice === null && (
        <p className="flex items-start gap-2 font-bold text-red-900" data-testid="enable-denied">
          <BellOffIcon className="mt-1 size-6 shrink-0" />
          {t("onboarding.enable.denied")}
        </p>
      )}
      <fieldset className="flex flex-col gap-2" data-testid="area-choices">
        <legend className="mb-2 font-bold">{t("onboarding.enable.chooseAreas")}</legend>
        {areas.map((area) => (
          <label
            key={area.id}
            className="flex min-h-12 cursor-pointer items-center gap-3 rounded-xl border-2 border-slate-300 px-3 py-2 has-checked:border-blue-800 has-checked:bg-blue-50"
          >
            <input
              type="checkbox"
              className="size-6 shrink-0 accent-blue-800"
              checked={selected.includes(area.id)}
              data-area-id={area.id}
              onChange={(event) =>
                setSelected((current) =>
                  event.target.checked ? [...current, area.id] : current.filter((id) => id !== area.id),
                )
              }
            />
            <span className="flex flex-1 flex-wrap items-center gap-x-2 gap-y-1">
              <span className="font-bold">{area.name}</span>
              <span className="text-slate-700">{t("area.location", { district: area.district, province: area.province })}</span>
              <SimulatedBadge simulated={area.simulated} />
            </span>
          </label>
        ))}
      </fieldset>
      <button type="button" data-testid="enable-button" className={PRIMARY_BUTTON} disabled={busy} onClick={turnOn}>
        <BellIcon className="size-7" />
        {t(isOn ? "onboarding.enable.update" : "onboarding.enable.button")}
      </button>
      {isOn && (
        <button
          type="button"
          data-testid="disable-button"
          className={SECONDARY_BUTTON + " self-start"}
          disabled={busy}
          onClick={turnOff}
        >
          <BellOffIcon />
          {t("onboarding.enable.disable")}
        </button>
      )}
      <Message notice={notice} testId="enable-message" />
    </div>
  );
}

// ---------------------------------------------------------------------------------------
// Step 3: test

function TestStep({ push, received }: { push: PushSnapshot; received: boolean }) {
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<Notice>(null);
  const [soundNotice, setSoundNotice] = useState<Notice>(null);
  const [siren] = useState(() => createSiren());

  useEffect(() => () => siren.stop(), [siren]);

  async function sendTest() {
    if (!push.endpoint) return;
    setBusy(true);
    setNotice({ tone: "info", text: t("onboarding.test.sending") });
    const outcome = await sendTestNotification(browserApi(), push.endpoint);
    switch (outcome.status) {
      case "sent":
        setNotice({ tone: "ok", text: t("onboarding.test.sent", { time: formatTime(outcome.sentAt) }) });
        break;
      case "gone":
        // The push service dropped it: drop the browser's copy too, so step 2 subscribes anew.
        await disablePush(browserApi(), browserPushDevice);
        await pushStore().refresh();
        setNotice({ tone: "error", text: t("onboarding.test.gone") });
        break;
      case "not-subscribed":
        setNotice({ tone: "error", text: t("onboarding.test.notSubscribed") });
        break;
      case "refused":
        setNotice({ tone: "error", text: t("onboarding.test.refused") });
        break;
      case "server-off":
        setNotice({ tone: "error", text: t("onboarding.enable.serverOff") });
        break;
      default:
        setNotice({ tone: "error", text: t("onboarding.test.failed") });
    }
    setBusy(false);
  }

  async function testSound() {
    vibrate("high");
    const state = await siren.start();
    if (state === "playing") {
      setSoundNotice({ tone: "ok", text: t("onboarding.test.soundPlaying", { seconds: SOUND_TEST_SECONDS }) });
      window.setTimeout(() => siren.stop(), SOUND_TEST_SECONDS * 1000);
    } else {
      siren.stop();
      setSoundNotice({
        tone: "error",
        text: t(state === "unsupported" ? "onboarding.test.soundUnsupported" : "onboarding.test.soundBlocked"),
      });
    }
  }

  return (
    <div className="flex flex-col gap-3">
      {push.state === "on" && push.endpoint ? (
        <>
          <p className="leading-relaxed">{t("onboarding.test.body")}</p>
          <button type="button" data-testid="test-button" className={PRIMARY_BUTTON} disabled={busy} onClick={sendTest}>
            <BellIcon className="size-7" />
            {t("onboarding.test.button")}
          </button>
          <Message notice={notice} testId="test-message" />
          {received && (
            <p className="flex items-start gap-2 font-bold text-green-900" data-testid="test-received">
              <CheckIcon className="mt-1 size-6 shrink-0" />
              {t("onboarding.test.received")}
            </p>
          )}
          {notice?.tone === "ok" && !received && <p className="text-slate-800">{t("onboarding.test.notReceivedHint")}</p>}
        </>
      ) : (
        <p className="text-slate-800" data-testid="test-needs-subscription">
          {t("onboarding.test.needsSubscription")}
        </p>
      )}
      <button type="button" data-testid="sound-test-button" className={SECONDARY_BUTTON + " self-start"} onClick={testSound}>
        <SpeakerIcon />
        {t("onboarding.test.soundButton")}
      </button>
      <Message notice={soundNotice} testId="sound-message" />
      <p className="text-slate-800">{t("onboarding.test.soundNote")}</p>
    </div>
  );
}
