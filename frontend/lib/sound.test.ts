import { afterEach, describe, expect, it, vi } from "vitest";

import {
  type AudioContextLike,
  createSiren,
  patternLength,
  RESUME_TIMEOUT_MS,
  SIREN,
  sirenRange,
  vibrate,
  VIBRATION,
} from "@/lib/sound";

describe("siren settings", () => {
  it("sweeps within a clearly audible, not piercing, range", () => {
    const { lowHz, highHz } = sirenRange();
    expect(lowHz).toBeGreaterThanOrEqual(400);
    expect(highHz).toBeLessThanOrEqual(2000);
    expect(highHz - lowHz).toBeGreaterThanOrEqual(400); // a sweep you notice, not a beep
    expect(SIREN.volume).toBeGreaterThan(0);
    expect(SIREN.volume).toBeLessThanOrEqual(0.3);
  });

  it("is computed from the settings", () => {
    expect(sirenRange({ ...SIREN, baseHz: 1000, depthHz: 200 })).toEqual({ lowHz: 800, highHz: 1200 });
  });
});

describe("vibration", () => {
  it("is longer and more insistent for urgent alerts", () => {
    expect(VIBRATION.high.length).toBeGreaterThan(VIBRATION.medium.length);
    expect(patternLength(VIBRATION.high)).toBeGreaterThan(patternLength(VIBRATION.medium));
    // Chrome caps a pattern at 10 s.
    expect(patternLength(VIBRATION.high)).toBeLessThanOrEqual(10_000);
  });

  it("vibrates where supported and is a no-op elsewhere", () => {
    const nav = { vibrate: vi.fn(() => true) };
    expect(vibrate("high", nav)).toBe(true);
    expect(nav.vibrate).toHaveBeenCalledWith([...VIBRATION.high]);
    expect(vibrate("high", {} as Navigator)).toBe(false);
    expect(vibrate("medium", undefined)).toBe(false);
    expect(vibrate("medium", { vibrate: () => { throw new Error("blocked"); } })).toBe(false);
  });
});

// ---------------------------------------------------------------------------------------

function fakeParam() {
  return {
    value: 0,
    setValueAtTime: vi.fn(),
    linearRampToValueAtTime: vi.fn(),
    cancelScheduledValues: vi.fn(),
  };
}

function fakeContext({ startsRunning = false, resumeWorks = true, resumeHangs = false } = {}) {
  const oscillators: Array<{ type: string; frequency: ReturnType<typeof fakeParam>; start: ReturnType<typeof vi.fn>; stop: ReturnType<typeof vi.fn>; connect: ReturnType<typeof vi.fn> }> = [];
  const gains: Array<{ gain: ReturnType<typeof fakeParam>; connect: ReturnType<typeof vi.fn> }> = [];
  const destination = { kind: "destination" };
  const context = {
    state: startsRunning ? "running" : "suspended",
    currentTime: 1,
    destination,
    createOscillator: vi.fn(() => {
      const node = { type: "sine", frequency: fakeParam(), start: vi.fn(), stop: vi.fn(), connect: vi.fn() };
      oscillators.push(node);
      return node;
    }),
    createGain: vi.fn(() => {
      const node = { gain: fakeParam(), connect: vi.fn() };
      gains.push(node);
      return node;
    }),
    resume: vi.fn(() => {
      if (resumeHangs) return new Promise<void>(() => {});
      if (resumeWorks) context.state = "running";
      return Promise.resolve();
    }),
  };
  return { context, oscillators, gains, destination, asLike: context as unknown as AudioContextLike };
}

describe("createSiren", () => {
  afterEach(() => {
    vi.useRealTimers();
  });

  it("plays a swept tone into the speakers", async () => {
    const fake = fakeContext({ startsRunning: true });
    const siren = createSiren(() => fake.asLike);
    expect(siren.state).toBe("idle");
    expect(await siren.start()).toBe("playing");

    const [tone, sweep] = fake.oscillators;
    expect(tone.start).toHaveBeenCalled();
    expect(sweep.start).toHaveBeenCalled();
    expect(tone.frequency.setValueAtTime).toHaveBeenCalledWith(SIREN.baseHz, 1);
    expect(sweep.frequency.setValueAtTime).toHaveBeenCalledWith(SIREN.sweepHz, 1);
    // sweep -> depth gain -> tone pitch; tone -> level -> speakers
    const [depth, level] = fake.gains;
    expect(sweep.connect).toHaveBeenCalledWith(depth);
    expect(depth.connect).toHaveBeenCalledWith(tone.frequency);
    expect(depth.gain.setValueAtTime).toHaveBeenCalledWith(SIREN.depthHz, 1);
    expect(tone.connect).toHaveBeenCalledWith(level);
    expect(level.connect).toHaveBeenCalledWith(fake.destination);
    // Fades in rather than clicking on.
    expect(level.gain.setValueAtTime).toHaveBeenCalledWith(0, 1);
    expect(level.gain.linearRampToValueAtTime).toHaveBeenCalledWith(SIREN.volume, 1 + SIREN.fadeSeconds);
  });

  it("resumes a suspended context and plays when the browser allows it", async () => {
    const fake = fakeContext({ startsRunning: false, resumeWorks: true });
    expect(await createSiren(() => fake.asLike).start()).toBe("playing");
    expect(fake.context.resume).toHaveBeenCalled();
  });

  it("reports blocked when autoplay is not allowed, then plays from a tap", async () => {
    const fake = fakeContext({ resumeWorks: false });
    const siren = createSiren(() => fake.asLike);
    const changes: string[] = [];
    siren.onChange((state) => changes.push(state));
    expect(await siren.start()).toBe("blocked");

    fake.context.resume.mockImplementation(() => {
      fake.context.state = "running";
      return Promise.resolve();
    });
    expect(await siren.start()).toBe("playing");
    expect(changes).toEqual(["blocked", "playing"]);
    // The same tone is resumed, not a second one stacked on it.
    expect(fake.oscillators).toHaveLength(2);
  });

  it("does not wait forever for a resume that never settles", async () => {
    vi.useFakeTimers();
    const fake = fakeContext({ resumeHangs: true });
    const started = createSiren(() => fake.asLike).start();
    await vi.advanceTimersByTimeAsync(RESUME_TIMEOUT_MS);
    expect(await started).toBe("blocked");
  });

  it("fades out and stops on stop(), and can start again with new nodes", async () => {
    const fake = fakeContext({ startsRunning: true });
    const siren = createSiren(() => fake.asLike);
    await siren.start();
    siren.stop();
    expect(siren.state).toBe("idle");
    const [tone, sweep] = fake.oscillators;
    expect(tone.stop).toHaveBeenCalledWith(1 + SIREN.fadeSeconds);
    expect(sweep.stop).toHaveBeenCalledWith(1 + SIREN.fadeSeconds);
    expect(fake.gains[1].gain.linearRampToValueAtTime).toHaveBeenLastCalledWith(0, 1 + SIREN.fadeSeconds);

    expect(await siren.start()).toBe("playing");
    expect(fake.oscillators).toHaveLength(4);
    expect(fake.context.createOscillator).toHaveBeenCalledTimes(4);
  });

  it("stays silent when stopped while waiting for the browser", async () => {
    const fake = fakeContext({ resumeWorks: true });
    const siren = createSiren(() => fake.asLike);
    const started = siren.start();
    siren.stop();
    expect(await started).toBe("idle");
  });

  it("is unsupported without Web Audio, and never throws", async () => {
    expect(await createSiren(() => null).start()).toBe("unsupported");
    const throwing = createSiren(() => {
      throw new Error("too many contexts");
    });
    expect(await throwing.start()).toBe("unsupported");
    expect(() => throwing.stop()).not.toThrow();
    expect(() => createSiren(() => null).stop()).not.toThrow();
  });

  it("creates the audio context only once", async () => {
    const fake = fakeContext({ startsRunning: true });
    const create = vi.fn(() => fake.asLike);
    const siren = createSiren(create);
    await siren.start();
    siren.stop();
    await siren.start();
    expect(create).toHaveBeenCalledTimes(1);
  });
});
