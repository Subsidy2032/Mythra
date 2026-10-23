"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

import type { Theme } from "@/lib/theme";

import { AppIcon } from "./app-icon";
import styles from "./app-bar.module.css";
import { ThemeSwitch } from "./theme-switch";

// Each page's name, shown after the app's, by path; a page without one shows the app's name alone.
const TITLES: Record<string, string> = {
  "/projects/new": "New project",
};

/**
 * The bar at the top of the logged-in pages: the app's name, which leads home, the page's, and the theme switch.
 * theme: the one the user chose, if any.
 */
export function AppBar({ theme }: { theme: Theme | null }) {
  const title = TITLES[usePathname()];
  return (
    <header className={styles.appBar}>
      <Link href="/" className={styles.brand}>
        <AppIcon size={28} />
        Mythra
      </Link>
      {title && <span className={styles.crumb}>{title}</span>}
      <ThemeSwitch chosen={theme} />
    </header>
  );
}
