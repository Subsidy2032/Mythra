// The theme the user chose with the app bar's switch (src/components/theme-switch.tsx), kept in a cookie so the root
// layout (src/app/layout.tsx) renders pages in it. Without the cookie, pages follow the system's theme.
export const THEME_COOKIE = "mythra_theme";
export const THEMES = ["light", "dark"] as const;
export type Theme = (typeof THEMES)[number];

export const isTheme = (value: string | undefined): value is Theme => THEMES.includes(value as Theme);
