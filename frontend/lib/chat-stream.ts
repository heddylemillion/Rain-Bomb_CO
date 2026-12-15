export interface ChatSseEvent {
  name: string;
  data: unknown;
}

export interface ParsedChatEvents {
  events: ChatSseEvent[];
  remainder: string;
}

export function isTerminalChatEvent(event: ChatSseEvent): boolean {
  return event.name === "done" || event.name === "error";
}

/** Parse complete SSE events from a buffer while retaining an incomplete trailing event. */
export function parseChatEvents(input: string): ParsedChatEvents {
  const buffer = input.replace(/\r\n/g, "\n");
  const events: ChatSseEvent[] = [];
  let remainder = buffer;

  while (true) {
    const boundary = remainder.indexOf("\n\n");
    if (boundary < 0) break;
    const block = remainder.slice(0, boundary);
    remainder = remainder.slice(boundary + 2);
    let name = "message";
    const data: string[] = [];
    for (const line of block.split("\n")) {
      if (line.startsWith("event:")) name = line.slice(6).trim();
      if (line.startsWith("data:")) data.push(line.slice(5).trimStart());
    }
    if (data.length > 0) events.push({ name, data: JSON.parse(data.join("\n")) as unknown });
  }
  return { events, remainder };
}
