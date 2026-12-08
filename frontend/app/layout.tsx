import type { Metadata } from "next";
import th from "@/messages/th.json";
import "./globals.css";

export const metadata: Metadata = {
  title: th.app.title,
  description: th.app.description,
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html lang="th">
      <body>{children}</body>
    </html>
  );
}
