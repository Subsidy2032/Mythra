import "server-only";

import { cookies } from "next/headers";

import { isTheme, THEME_COOKIE, type Theme } from "@/lib/theme";

/** The theme the user chose, or null to follow the system's. */
export async function getChosenTheme(): Promise<Theme | null> {
  const theme = (await cookies()).get(THEME_COOKIE)?.value;
  return isTheme(theme) ? theme : null;
}
