import { describe, expect, it } from "vitest";

import { isTerminalChatEvent, parseChatEvents } from "@/lib/chat-stream";

describe("parseChatEvents", () => {
  it("parses complete JSON events and keeps an incomplete tail", () => {
    const result = parseChatEvents(
      'event: token\ndata: {"text":"ฝน"}\n\nevent: do',
    );

    expect(result.events).toEqual([{ name: "token", data: { text: "ฝน" } }]);
    expect(result.remainder).toBe("event: do");
  });

  it("accepts CRLF separators and multiple data lines", () => {
    const result = parseChatEvents('event: done\r\ndata: {"ok":\r\ndata: true}\r\n\r\n');

    expect(result.events).toEqual([{ name: "done", data: { ok: true } }]);
    expect(result.remainder).toBe("");
  });
});

describe("isTerminalChatEvent", () => {
  it("recognizes done and error events but not tokens", () => {
    expect(isTerminalChatEvent({ name: "done", data: {} })).toBe(true);
    expect(isTerminalChatEvent({ name: "error", data: {} })).toBe(true);
    expect(isTerminalChatEvent({ name: "token", data: { text: "partial" } })).toBe(false);
  });
});
