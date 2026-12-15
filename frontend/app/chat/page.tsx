import type { Metadata } from "next";

import { ChatWindow } from "@/components/ChatWindow";
import { t } from "@/lib/i18n";

export const metadata: Metadata = {
  title: t("chat.pageTitle"),
};

export default function ChatPage() {
  return (
    <main className="mx-auto flex w-full max-w-3xl flex-col gap-4 px-4 py-4">
      <h1 className="text-2xl font-bold leading-snug">{t("chat.title")}</h1>
      <p className="text-lg leading-relaxed">{t("chat.intro")}</p>
      <ChatWindow />
    </main>
  );
}
