"use client";

import { usePathname } from "next/navigation";

import type { Theme } from "@/lib/theme";
import { capitalized, DEFAULT_NAMES } from "@/lib/workflow";

import { AppIcon } from "./app-icon";
import { Icon } from "./icon";
import { LeaveLink } from "./leave-link";
import styles from "./app-bar.module.css";
import { useShownNames } from "./names";
import { ThemeSwitch } from "./theme-switch";

// Each page's name, shown after the app's, by its path (a scene's has its number), with what the project's workflow
// calls a project and a scene; a page without one shows the app's name alone.
const TITLES: [RegExp, (project: string, scene: string) => string][] = [
  [/^\/new-project$/, () => "New project"],
  [/^\/settings$/, () => "Settings"],
  [/^\/projects\/[^/]+$/, (project) => capitalized(project)],
  [/^\/projects\/[^/]+\/edit$/, (project) => `Edit ${project}`],
  [/^\/projects\/[^/]+\/scenes\/(\d+)$/, (_, scene) => `${capitalized(scene)} $1`],
  [/^\/projects\/[^/]+\/scenes\/(\d+)\/script$/, (_, scene) => `${capitalized(scene)} $1 script`],
];

/**
 * The bar at the top of the logged-in pages: the app's name, which leads home, the page's, the link to the settings, and
 * the theme switch. A public demo has no settings: it says it's a demo instead, and where to get Mythra to run it with
 * real providers. Its links ask first while the page's form has unsaved changes (LeaveLink).
 * theme: the one the user chose, if any. demo: in a public demo, what its "Demo" mark says of it and where Mythra's
 * source is; null otherwise.
 */
export function AppBar({ theme, demo }: { theme: Theme | null; demo: { note: string; sourceUrl: string } | null }) {
  const pathname = usePathname();
  const names = useShownNames() ?? DEFAULT_NAMES;
  const [path, name] = TITLES.find(([path]) => path.test(pathname)) ?? [];
  const title = path && name && pathname.replace(path, name(names.project, names.scene));
  return (
    <header className={styles.appBar}>
      <LeaveLink href="/" className={styles.brand}>
        <AppIcon size={28} />
        Mythra
      </LeaveLink>
      {title && <span className={styles.crumb}>{title}</span>}
      <nav className={styles.nav} aria-label="App">
        {demo !== null ? (
          <>
            <a href={demo.sourceUrl} className={styles.source} title="Run Mythra yourself with real providers">
              Run it yourself
            </a>
            <span className={styles.demo} title={demo.note}>
              Demo
            </span>
          </>
        ) : (
          <LeaveLink
            href="/settings"
            className={styles.navLink}
            aria-label="Settings"
            title="Settings"
            aria-current={pathname === "/settings" ? "page" : undefined}
          >
            <Icon name="settings" size={18} />
          </LeaveLink>
        )}
        <ThemeSwitch chosen={theme} />
      </nav>
    </header>
  );
}
