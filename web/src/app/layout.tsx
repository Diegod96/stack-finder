import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "Stack Finder",
  description: "Find the right tool and plan for your project",
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}
