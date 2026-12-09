/**
 * UI text. Every user-facing string lives in messages/th.json (CLAUDE.md section 10); code
 * refers to it by a dot-separated key that the type checker verifies.
 *
 *   t("tier.high.label")                         -> the Thai for "high risk"
 *   t("common.updatedAt", { time: "17:02" })     -> "updated at 17:02", in Thai
 *
 * Placeholders are written {name}. A placeholder without a value is left as it is, so a
 * mistake shows up on screen instead of crashing a warning page.
 */

import th from "@/messages/th.json";

type Messages = typeof th;

/** "a.b.c" for every string at path a -> b -> c. Groups are not keys. */
type Leaves<T, Prefix extends string = ""> = {
  [K in keyof T & string]: T[K] extends string
    ? `${Prefix}${K}`
    : T[K] extends object
      ? Leaves<T[K], `${Prefix}${K}.`>
      : never;
}[keyof T & string];

export type MessageKey = Leaves<Messages>;
export type MessageParams = Readonly<Record<string, string | number>>;

function lookup(key: string): string | undefined {
  let node: unknown = th;
  for (const part of key.split(".")) {
    if (node === null || typeof node !== "object" || !Object.hasOwn(node, part)) return undefined;
    node = (node as Record<string, unknown>)[part];
  }
  return typeof node === "string" ? node : undefined;
}

/** Whether `key` names a message (not a group). For checks on keys that arrive as data. */
export function hasMessage(key: string): key is MessageKey {
  return lookup(key) !== undefined;
}

/** Fill {placeholders} in `template`. Values are inserted literally. */
export function interpolate(template: string, params: MessageParams): string {
  return template.replace(/\{(\w+)\}/g, (placeholder, name: string) =>
    Object.hasOwn(params, name) ? String(params[name]) : placeholder,
  );
}

/** The message for `key`, with `params` filled in. */
export function t(key: MessageKey, params?: MessageParams): string {
  // The key type guarantees a message; the fallback only guards against a stale build.
  const template = lookup(key) ?? key;
  return params ? interpolate(template, params) : template;
}
