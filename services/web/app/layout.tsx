import type { ReactNode } from "react";

import "./globals.css";

// Per-page <title>/description come from the content doc (see generateMetadata in
// app/[[...slug]]/page.tsx); this is only the fallback for non-tenant routes.
export const metadata = {
  title: "AI Site Factory",
  description: "Multi-tenant SSR frontend — one deployment, many sites.",
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}
