import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "Stack Finder",
  description: "Find the right tool and plan for your project",
};

/** The person's choice of light or dark, before anything is painted. It holds nothing about them. */
const THEME = `try{var t=localStorage.getItem("theme");if(t==="dark"||t==="light")document.documentElement.dataset.theme=t}catch(e){}`;

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    // The script below sets the theme before React looks at the page.
    <html lang="en" suppressHydrationWarning>
      <head>
        <script dangerouslySetInnerHTML={{ __html: THEME }} />
      </head>
      <body>{children}</body>
    </html>
  );
}
