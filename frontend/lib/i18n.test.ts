import { readdirSync, readFileSync, statSync } from "node:fs";
import { join, relative, sep } from "node:path";
import { fileURLToPath } from "node:url";

import { describe, expect, expectTypeOf, it } from "vitest";

import { hasMessage, interpolate, type MessageKey, t } from "@/lib/i18n";
import th from "@/messages/th.json";

describe("t", () => {
  it("returns the message for a key", () => {
    expect(t("app.title")).toBe(th.app.title);
  });

  it("fills {placeholders} with the given values", () => {
    expect(t("common.updatedAt", { time: "9 ธ.ค. เวลา 17:02 น." })).toBe(
      th.common.updatedAt.replace("{time}", "9 ธ.ค. เวลา 17:02 น."),
    );
  });

  it("accepts numbers as values", () => {
    expect(t("score.outOf", { score: 82 })).toBe(th.score.outOf.replace("{score}", "82"));
  });

  it("only takes keys that exist", () => {
    expectTypeOf<"app.title">().toExtend<MessageKey>();
    expectTypeOf<"tier.high.label">().toExtend<MessageKey>();
    // Groups are not messages, and unknown keys are rejected by the type checker.
    expectTypeOf<"tier">().not.toExtend<MessageKey>();
    expectTypeOf<"app.nope">().not.toExtend<MessageKey>();
  });
});

describe("interpolate", () => {
  it("replaces every occurrence", () => {
    expect(interpolate("{a} และ {a} กับ {b}", { a: 1, b: "สอง" })).toBe("1 และ 1 กับ สอง");
  });

  it("leaves a placeholder without a value as it is", () => {
    expect(interpolate("คะแนน {score} จาก {max}", { score: 5 })).toBe("คะแนน 5 จาก {max}");
  });

  it("does not treat a value as a pattern", () => {
    expect(interpolate("{a}", { a: "$& {b}" })).toBe("$& {b}");
  });
});

describe("hasMessage", () => {
  it("is true for a message and false for a group or an unknown key", () => {
    expect(hasMessage("app.title")).toBe(true);
    expect(hasMessage("app")).toBe(false);
    expect(hasMessage("app.title.more")).toBe(false);
    expect(hasMessage("nope")).toBe(false);
  });
});

// ---------------------------------------------------------------------------------------
// Source checks: every Thai string lives in messages/th.json (CLAUDE.md section 10).

const ROOT = fileURLToPath(new URL("..", import.meta.url));
const SKIPPED_DIRS = new Set(["node_modules", ".next", ".next-e2e", "messages", "e2e", "cache"]);
/** Generated from the backend's OpenAPI, whose descriptions quote the Thai badge texts. */
const GENERATED = new Set(["lib/api-schema.d.ts"]);
const THAI = /[฀-๿]/;

function sourceFiles(dir: string): string[] {
  return readdirSync(dir).flatMap((name) => {
    const path = join(dir, name);
    if (statSync(path).isDirectory()) {
      return SKIPPED_DIRS.has(name) || name.startsWith(".") ? [] : sourceFiles(path);
    }
    return /\.(ts|tsx)$/.test(name) ? [path] : [];
  });
}

const files = sourceFiles(ROOT)
  .map((path) => relative(ROOT, path).split(sep).join("/"))
  .filter((path) => !GENERATED.has(path) && !/\.test\.tsx?$/.test(path));

describe("sources", () => {
  it("finds the app's source files", () => {
    expect(files).toContain("lib/i18n.ts");
    expect(files).toContain("app/page.tsx");
  });

  it("contain no Thai text outside messages/th.json", () => {
    const offenders = files.flatMap((path) =>
      readFileSync(join(ROOT, path), "utf8")
        .split("\n")
        .flatMap((line, index) => (THAI.test(line) ? [`${path}:${index + 1}: ${line.trim()}`] : [])),
    );
    expect(offenders, "move these strings to messages/th.json").toEqual([]);
  });

  it("use only message keys that exist", () => {
    // t("a.b"), and message keys handed around as data: { key: "a.b" }, titleKey: "a.b", ...
    // Every message sits in a group, so a key always has a dot.
    const patterns = [/\bt\(\s*["'`](\w+(?:\.\w+)+)["'`]/g, /\b\w*[kK]ey:\s*["'](\w+(?:\.\w+)+)["']/g];
    const used = new Set<string>();
    for (const path of files) {
      const text = readFileSync(join(ROOT, path), "utf8");
      for (const pattern of patterns) {
        for (const match of text.matchAll(pattern)) used.add(match[1]);
      }
    }
    expect(used.size).toBeGreaterThan(10);
    expect([...used].filter((key) => !hasMessage(key))).toEqual([]);
  });
});

describe("messages/th.json", () => {
  function leaves(node: unknown, prefix = ""): [string, unknown][] {
    if (node === null || typeof node !== "object") return [[prefix, node]];
    return Object.entries(node).flatMap(([key, value]) => leaves(value, prefix ? `${prefix}.${key}` : key));
  }

  it("holds only non-empty strings", () => {
    const bad = leaves(th).filter(([, value]) => typeof value !== "string" || value.trim() === "");
    expect(bad).toEqual([]);
  });

  it("uses only {simple} placeholders", () => {
    const bad = leaves(th).filter(
      ([, value]) => typeof value === "string" && /\{(?!\w+\})|\{\s/.test(value),
    );
    expect(bad).toEqual([]);
  });
});
