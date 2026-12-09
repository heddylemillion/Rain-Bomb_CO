/**
 * The warning siren and vibration for urgent alerts, played only while the app is open
 * (CLAUDE.md section 7). The siren is synthesised with the Web Audio API, so there is no
 * audio file: one oscillator whose pitch a slow second oscillator sweeps up and down.
 *
 * Browsers only start audio after the person has interacted with the page (autoplay
 * policy). start() reports "blocked" when that is the case, and the alert banner then shows
 * a large button whose tap starts it (docs/adr/007-alerts-and-push.md).
 */

export interface SirenSettings {
  /** Middle of the sweep, Hz. */
  baseHz: number;
  /** How far the sweep goes above and below baseHz, Hz. */
  depthHz: number;
  /** Sweeps per second (up and down once). */
  sweepHz: number;
  /** 0-1. Kept moderate: a sawtooth at full scale is painful in an earpiece. */
  volume: number;
  /** Fade in and out, seconds, so starting and stopping does not click. */
  fadeSeconds: number;
}

export const SIREN: SirenSettings = { baseHz: 950, depthHz: 350, sweepHz: 0.5, volume: 0.22, fadeSeconds: 0.05 };

/** The lowest and highest pitch of the siren. */
export function sirenRange(settings: SirenSettings = SIREN): { lowHz: number; highHz: number } {
  return { lowHz: settings.baseHz - settings.depthHz, highHz: settings.baseHz + settings.depthHz };
}

/**
 * navigator.vibrate patterns (ms on, off, on, ...). The urgent one is long and insistent, the
 * advance one short. Chrome ignores vibrate() until the person has tapped the page, and
 * Safari has no vibrate() at all, so vibration is only ever an extra.
 */
export const VIBRATION: Readonly<Record<"high" | "medium", readonly number[]>> = {
  high: [500, 200, 500, 200, 500, 600, 500, 200, 500, 200, 500],
  medium: [200, 100, 200],
};

/** Total length of a vibration pattern, ms. */
export function patternLength(pattern: readonly number[]): number {
  return pattern.reduce((total, part) => total + part, 0);
}

/** Vibrate where the browser supports it; false where it does not or refuses. */
export function vibrate(tier: "high" | "medium", nav: Pick<Navigator, "vibrate"> | undefined = globalNavigator()): boolean {
  if (!nav || typeof nav.vibrate !== "function") return false;
  try {
    return nav.vibrate([...VIBRATION[tier]]);
  } catch {
    return false;
  }
}

function globalNavigator(): Navigator | undefined {
  return typeof navigator === "undefined" ? undefined : navigator;
}

// ---------------------------------------------------------------------------------------

/** idle: silent. playing: audible. blocked: needs a tap first. unsupported: no Web Audio. */
export type SoundState = "idle" | "playing" | "blocked" | "unsupported";

/** The part of AudioContext the siren uses, so tests can pass a fake. */
export interface AudioContextLike {
  readonly state: AudioContextState | "interrupted";
  readonly currentTime: number;
  readonly destination: AudioNode;
  createOscillator(): OscillatorNode;
  createGain(): GainNode;
  resume(): Promise<void>;
}

/** How long start() waits for resume() before calling the sound blocked (it can hang). */
export const RESUME_TIMEOUT_MS = 400;

/** Safari 16.4+: lets the siren play although the ringer switch is on silent. */
type AudioSessionNavigator = Navigator & { audioSession?: { type: string } };

export interface Siren {
  readonly state: SoundState;
  /**
   * Start the siren. Call it again from a tap when it reported "blocked". Resolves to the
   * new state; never rejects.
   */
  start(): Promise<SoundState>;
  /** Silence it (fades out). Safe to call at any time. */
  stop(): void;
  /** Called whenever the state changes. */
  onChange(listener: (state: SoundState) => void): () => void;
}

function defaultAudioContext(): AudioContextLike | null {
  if (typeof window === "undefined") return null;
  const Ctor =
    window.AudioContext ?? (window as Window & { webkitAudioContext?: typeof AudioContext }).webkitAudioContext;
  return Ctor ? new Ctor() : null;
}

function audioSession(): { type: string } | undefined {
  return typeof navigator === "undefined" ? undefined : (navigator as AudioSessionNavigator).audioSession;
}

export function createSiren(
  createContext: () => AudioContextLike | null = defaultAudioContext,
  settings: SirenSettings = SIREN,
): Siren {
  let context: AudioContextLike | null = null;
  let nodes: { tone: OscillatorNode; sweep: OscillatorNode; level: GainNode } | null = null;
  let state: SoundState = "idle";
  const listeners = new Set<(state: SoundState) => void>();

  function setState(next: SoundState) {
    if (next === state) return;
    state = next;
    for (const listener of listeners) listener(next);
  }

  function build(ctx: AudioContextLike) {
    const now = ctx.currentTime;
    const tone = ctx.createOscillator();
    tone.type = "sawtooth";
    tone.frequency.setValueAtTime(settings.baseHz, now);
    const sweep = ctx.createOscillator();
    sweep.type = "triangle";
    sweep.frequency.setValueAtTime(settings.sweepHz, now);
    const depth = ctx.createGain();
    depth.gain.setValueAtTime(settings.depthHz, now);
    sweep.connect(depth);
    depth.connect(tone.frequency);
    const level = ctx.createGain();
    level.gain.setValueAtTime(0, now);
    level.gain.linearRampToValueAtTime(settings.volume, now + settings.fadeSeconds);
    tone.connect(level);
    level.connect(ctx.destination);
    tone.start(now);
    sweep.start(now);
    return { tone, sweep, level };
  }

  // A function, not an inline comparison: the state changes while resume() is awaited.
  const running = (ctx: AudioContextLike) => ctx.state === "running";

  async function resumed(ctx: AudioContextLike): Promise<boolean> {
    if (running(ctx)) return true;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const timeout = new Promise<void>((resolve) => {
      timer = setTimeout(resolve, RESUME_TIMEOUT_MS);
    });
    try {
      await Promise.race([ctx.resume().catch(() => undefined), timeout]);
    } finally {
      clearTimeout(timer);
    }
    return running(ctx);
  }

  return {
    get state() {
      return state;
    },

    async start() {
      if (state === "playing" || state === "unsupported") return state;
      try {
        context ??= createContext();
      } catch {
        context = null;
      }
      if (!context) {
        setState("unsupported");
        return state;
      }
      const session = audioSession();
      if (session) session.type = "playback";
      nodes ??= build(context);
      const isRunning = await resumed(context);
      // stop() may have been called while waiting.
      if (!nodes) return state;
      setState(isRunning ? "playing" : "blocked");
      return state;
    },

    stop() {
      const current = nodes;
      nodes = null;
      if (current && context) {
        const now = context.currentTime;
        try {
          current.level.gain.cancelScheduledValues(now);
          current.level.gain.setValueAtTime(current.level.gain.value, now);
          current.level.gain.linearRampToValueAtTime(0, now + settings.fadeSeconds);
          current.tone.stop(now + settings.fadeSeconds);
          current.sweep.stop(now + settings.fadeSeconds);
        } catch {
          // Already stopped.
        }
      }
      const session = audioSession();
      if (session) session.type = "auto";
      if (state !== "unsupported") setState("idle");
    },

    onChange(listener) {
      listeners.add(listener);
      return () => listeners.delete(listener);
    },
  };
}
