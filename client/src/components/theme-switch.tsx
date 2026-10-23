"use client";

import { useState } from "react";

import { THEME_COOKIE, type Theme } from "@/lib/theme";

import styles from "./app-bar.module.css";
import { Icon, type IconName } from "./icon";

const ONE_YEAR_SECONDS = 365 * 24 * 60 * 60;

// null: follow the system's theme.
const OPTIONS: { theme: Theme | null; label: string; icon: IconName }[] = [
  { theme: "light", label: "Light theme", icon: "sun" },
  { theme: "dark", label: "Dark theme", icon: "moon" },
  { theme: null, label: "System theme", icon: "monitor" },
];

/** Shows the theme chosen, or the system's for null, and keeps the choice for the pages rendered from now on. */
function applyTheme(theme: Theme | null) {
  const root = document.documentElement;
  if (theme) {
    root.dataset.theme = theme;
    document.cookie = `${THEME_COOKIE}=${theme}; path=/; max-age=${ONE_YEAR_SECONDS}; samesite=lax`;
  } else {
    delete root.dataset.theme;
    document.cookie = `${THEME_COOKIE}=; path=/; max-age=0; samesite=lax`;
  }
}

/**
 * Chooses the light or dark theme, or the system's, and keeps the choice in a cookie so pages are rendered in it from
 * then on. chosen: the choice the page was rendered with. It shows the choice rather than the theme shown, so the
 * server, which can't know the system's theme, renders it as it will stay.
 */
export function ThemeSwitch({ chosen: initial }: { chosen: Theme | null }) {
  const [chosen, setChosen] = useState(initial);

  function choose(theme: Theme | null) {
    applyTheme(theme);
    setChosen(theme);
  }

  return (
    <div className={styles.themeSwitch} role="group" aria-label="Theme">
      {OPTIONS.map(({ theme, label, icon }) => (
        <button
          key={label}
          type="button"
          onClick={() => choose(theme)}
          aria-pressed={theme === chosen}
          aria-label={label}
          title={label}
        >
          <Icon name={icon} size={16} />
        </button>
      ))}
    </div>
  );
}
