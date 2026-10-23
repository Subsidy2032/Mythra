"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

import { AppIcon } from "./app-icon";
import styles from "./app-bar.module.css";

// Each page's name, shown after the app's, by path; a page without one shows the app's name alone.
const TITLES: Record<string, string> = {
  "/projects/new": "New project",
};

/** The bar at the top of the logged-in pages: the app's name, which leads home, and the page's. */
export function AppBar() {
  const title = TITLES[usePathname()];
  return (
    <header className={styles.appBar}>
      <Link href="/" className={styles.brand}>
        <AppIcon size={28} />
        Mythra
      </Link>
      {title && <span className={styles.crumb}>{title}</span>}
    </header>
  );
}
