import { Head, Html, Main, NextScript } from "next/document";

import { THEME_BOOTSTRAP_SCRIPT } from "@/hooks/useTheme";

export default function Document() {
  return (
    <Html lang="en">
      <Head />
      <body>
        {/* Applies the saved light/dark theme before first paint (no flash). */}
        <script dangerouslySetInnerHTML={{ __html: THEME_BOOTSTRAP_SCRIPT }} />
        <Main />
        <NextScript />
      </body>
    </Html>
  );
}
