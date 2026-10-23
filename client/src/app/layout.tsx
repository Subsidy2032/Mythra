import type { Metadata } from "next";

import { getChosenTheme } from "@/lib/chosen-theme";

import "./globals.css";

export const metadata: Metadata = {
  title: "Mythra",
};

export default async function RootLayout({ children }: LayoutProps<"/">) {
  // Without a chosen theme, globals.css follows the system's.
  const theme = await getChosenTheme();
  return (
    <html lang="en" data-theme={theme ?? undefined}>
      <body>{children}</body>
    </html>
  );
}
