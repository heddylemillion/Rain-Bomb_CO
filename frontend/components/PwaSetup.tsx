"use client";

import { useRouter } from "next/navigation";
import { useEffect } from "react";

import { browserApi } from "@/lib/browser-api";
import { browserStorage } from "@/lib/local-store";
import { browserPushDevice, loadFollowedAreas, pushStore, resyncSubscription } from "@/lib/push";
import { captureInstallPrompt, parseSwMessage, registerServiceWorker } from "@/lib/pwa";

/**
 * App-wide PWA set-up, once per load (in the layout; renders nothing):
 * - registers the service worker (public/sw.js), which shows push notifications;
 * - keeps the browser's install prompt for the onboarding page's "install" button;
 * - opens the page a tapped notification points to (the worker asks an open window to);
 * - sends this device's subscription and tambons again, in case the browser renewed it;
 * - re-reads the push state when the app is shown again (settings may have changed).
 */
export function PwaSetup() {
  const router = useRouter();

  useEffect(() => {
    const stopCapture = captureInstallPrompt();
    let active = true;

    void (async () => {
      const registration = await registerServiceWorker();
      if (!active || !registration) return;
      const { state } = await pushStore().refresh();
      if (active && state === "on") {
        await resyncSubscription(browserApi(), browserPushDevice, loadFollowedAreas(browserStorage()));
      }
    })();

    const container = "serviceWorker" in navigator ? navigator.serviceWorker : null;
    const onMessage = (event: MessageEvent) => {
      const message = parseSwMessage(event.data);
      if (message?.kind === "navigate") router.push(message.url);
    };
    container?.addEventListener("message", onMessage);
    container?.startMessages();

    const onVisible = () => {
      if (document.visibilityState === "visible") void pushStore().refresh();
    };
    document.addEventListener("visibilitychange", onVisible);

    return () => {
      active = false;
      stopCapture();
      container?.removeEventListener("message", onMessage);
      document.removeEventListener("visibilitychange", onVisible);
    };
  }, [router]);

  return null;
}
