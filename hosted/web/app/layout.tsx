import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "Prune",
  description: "Find the agents your multi-agent system does not need.",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}
