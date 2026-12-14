"use client";

import { type FormEvent, useEffect, useRef, useState } from "react";

import type { AreaFeature } from "@/lib/api";
import { ApiError } from "@/lib/api";
import { browserApi } from "@/lib/browser-api";
import { isTerminalChatEvent, parseChatEvents } from "@/lib/chat-stream";
import { t } from "@/lib/i18n";

interface ChatMessage {
  role: "user" | "assistant";
  content: string;
}

function appendToLastAssistant(
  messages: ChatMessage[],
  update: (content: string) => string,
): ChatMessage[] {
  const last = messages.at(-1);
  if (!last || last.role !== "assistant") return messages;
  return [...messages.slice(0, -1), { ...last, content: update(last.content) }];
}

function getChatSessionId(): string {
  const key = "rainburst-chat-session";
  let id = sessionStorage.getItem(key);
  if (!id) {
    id = crypto.randomUUID();
    sessionStorage.setItem(key, id);
  }
  return id;
}

export function ChatWindow() {
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [draft, setDraft] = useState("");
  const [areas, setAreas] = useState<AreaFeature[]>([]);
  const [areaId, setAreaId] = useState("");
  const [pending, setPending] = useState(false);
  const [areaError, setAreaError] = useState("");
  const [requestError, setRequestError] = useState("");
  const transcript = useRef<HTMLDivElement>(null);

  useEffect(() => {
    void browserApi()
      .listAreas()
      .then((response) => setAreas(response.features))
      .catch(() => setAreaError(t("chat.areaUnavailable")));
  }, []);

  useEffect(() => {
    transcript.current?.scrollTo({ top: transcript.current.scrollHeight, behavior: "smooth" });
  }, [messages]);

  async function sendMessage(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const message = draft.trim();
    if (!message || pending) return;
    const sessionId = getChatSessionId();
    setMessages((current) => [...current, { role: "user", content: message }, { role: "assistant", content: "" }]);
    setDraft("");
    setPending(true);
    setRequestError("");
    try {
      const response = await browserApi().streamChat({
        session_id: sessionId,
        message,
        ...(areaId ? { area_id: Number(areaId) } : {}),
      });
      if (!response.body) throw new Error(t("chat.noResponse"));
      const reader = response.body.getReader();
      const decoder = new TextDecoder();
      let buffer = "";
      let finished = false;
      let receivedTerminalEvent = false;
      while (!finished) {
        const { done, value } = await reader.read();
        buffer += decoder.decode(value, { stream: !done });
        const parsed = parseChatEvents(buffer);
        buffer = parsed.remainder;
        for (const item of parsed.events) {
          if (isTerminalChatEvent(item)) receivedTerminalEvent = true;
          if (!item.data || typeof item.data !== "object") continue;
          const data = item.data as { text?: unknown; message?: unknown };
          if (item.name === "token" && typeof data.text === "string") {
            setMessages((current) =>
              appendToLastAssistant(current, (content) => content + data.text),
            );
          } else if (item.name === "error") {
            setMessages((current) =>
              appendToLastAssistant(
                current,
                () => (typeof data.message === "string" ? data.message : t("chat.requestFailed")),
              ),
            );
            finished = true;
          } else if (item.name === "done") {
            finished = true;
          }
        }
        if (done) {
          if (!receivedTerminalEvent) throw new Error(t("chat.requestFailed"));
          finished = true;
        }
      }
    } catch (error) {
      const message =
        error instanceof ApiError && error.status === 503
          ? t("chat.notConfigured")
          : t("chat.requestFailed");
      setMessages((current) => appendToLastAssistant(current, () => message));
      setRequestError(message);
    } finally {
      setPending(false);
    }
  }

  return (
    <section className="flex flex-col gap-4">
      <label className="flex flex-col gap-1 text-lg font-bold" htmlFor="chat-area">
        {t("chat.areaLabel")}
      </label>
      <select
        id="chat-area"
        className="min-h-12 rounded-lg border border-slate-400 bg-white px-3 text-lg"
        value={areaId}
        onChange={(event) => setAreaId(event.target.value)}
      >
        <option value="">{t("chat.noArea")}</option>
        {areas.map((area) => (
          <option value={area.id} key={area.id}>
            {area.properties.name_th}
          </option>
        ))}
      </select>
      {areaError ? <p role="status">{areaError}</p> : null}
      <div
        ref={transcript}
        className="flex max-h-[55dvh] min-h-64 flex-col gap-3 overflow-y-auto rounded-lg border border-slate-300 bg-white p-3"
        aria-live="polite"
        aria-label={t("chat.transcript")}
      >
        {messages.length === 0 ? <p className="text-slate-700">{t("chat.empty")}</p> : null}
        {messages.map((item, index) => (
          <article
            className={`max-w-[95%] whitespace-pre-wrap rounded-lg px-3 py-2 ${
              item.role === "user" ? "self-end bg-blue-100" : "self-start bg-slate-100"
            }`}
            key={`${index}-${item.role}`}
          >
            <h2 className="font-bold">
              {item.role === "user" ? t("chat.you") : t("chat.assistant")}
            </h2>
            <p>{item.content || (pending && index === messages.length - 1 ? t("chat.thinking") : "")}</p>
          </article>
        ))}
      </div>
      {requestError ? <p role="alert">{requestError}</p> : null}
      <form className="flex flex-col gap-2" onSubmit={(event) => void sendMessage(event)}>
        <label className="text-lg font-bold" htmlFor="chat-message">
          {t("chat.messageLabel")}
        </label>
        <textarea
          id="chat-message"
          className="min-h-24 rounded-lg border border-slate-400 bg-white p-3 text-lg"
          value={draft}
          onChange={(event) => setDraft(event.target.value)}
          maxLength={2000}
          required
        />
        <button
          className="min-h-12 self-end rounded-lg bg-blue-800 px-5 font-bold text-white disabled:opacity-60"
          type="submit"
          disabled={pending || !draft.trim()}
        >
          {pending ? t("chat.sending") : t("chat.send")}
        </button>
      </form>
      <p className="text-sm text-slate-700">{t("chat.notice")}</p>
    </section>
  );
}
