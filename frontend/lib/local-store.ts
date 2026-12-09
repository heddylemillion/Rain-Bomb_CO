/**
 * What this device remembers between visits (localStorage): the tambons it follows and the
 * alerts acknowledged on it. Nothing personal is stored (CLAUDE.md iron rule 8).
 *
 * Storage can be missing or throw (private mode, storage full, blocked cookies), so every
 * read falls back to null and every write reports failure instead of throwing: a warning
 * must still be shown when the device cannot remember anything.
 */

/** The part of the Storage interface used here, so tests can pass a plain object. */
export type KeyValueStore = Pick<Storage, "getItem" | "setItem" | "removeItem">;

/** window.localStorage, or null where it is unavailable (server, blocked storage). */
export function browserStorage(): KeyValueStore | null {
  try {
    return typeof window === "undefined" ? null : window.localStorage;
  } catch {
    return null; // Safari with storage blocked throws on access
  }
}

/** The parsed JSON at `key`, or null when it is missing, unreadable or not JSON. */
export function readJson(storage: KeyValueStore | null, key: string): unknown {
  if (!storage) return null;
  try {
    const raw = storage.getItem(key);
    return raw === null ? null : (JSON.parse(raw) as unknown);
  } catch {
    return null;
  }
}

/** Store `value` as JSON at `key`; false when it could not be stored. */
export function writeJson(storage: KeyValueStore | null, key: string, value: unknown): boolean {
  if (!storage) return false;
  try {
    storage.setItem(key, JSON.stringify(value));
    return true;
  } catch {
    return false;
  }
}

/** A map-backed KeyValueStore for tests and for when real storage is unavailable. */
export function memoryStore(initial: Record<string, string> = {}): KeyValueStore {
  const data = new Map(Object.entries(initial));
  return {
    getItem: (key) => data.get(key) ?? null,
    setItem: (key, value) => void data.set(key, String(value)),
    removeItem: (key) => void data.delete(key),
  };
}
