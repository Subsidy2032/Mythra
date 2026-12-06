// A project's graphics (logos, end cards) as the client handles them.

import { idFromName } from "@/lib/project-form";

/**
 * A name for a graphic uploaded from a file: the file's name without its extension, with - and _ as spaces, and a
 * number after it when its ID (made from the name, as the API makes it) is one of taken. "Graphic" for a name with no
 * letters or digits.
 */
export function graphicName(fileName: string, taken: string[]): string {
  const base = fileName.replace(/\.[^.]*$/, "").replace(/[-_]+/g, " ").replace(/\s+/g, " ").trim();
  const name = idFromName(base, "_") ? base : "Graphic";
  for (let number = 1; ; number += 1) {
    const candidate = number === 1 ? name : `${name} ${number}`;
    if (!taken.includes(idFromName(candidate, "_"))) return candidate;
  }
}

/** A colour as #rrggbb, as a colour field gives it and the API keeps it. */
export function isColor(value: string): boolean {
  return /^#[0-9a-f]{6}$/.test(value);
}
