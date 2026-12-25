// A project's graphics (logos, end cards) as the client handles them.

import { nameWords } from "@/lib/project-form";

/**
 * A name for a graphic uploaded from a file: the file's name without its extension, with - and _ as spaces, and a
 * number after it when it's the same as one of taken, the names of the project's graphics. "Graphic" for a name with no
 * letters or digits.
 */
export function graphicName(fileName: string, taken: string[]): string {
  const base = fileName.replace(/\.[^.]*$/, "").replace(/[-_]+/g, " ").replace(/\s+/g, " ").trim();
  const name = nameWords(base) ? base : "Graphic";
  const words = new Set(taken.map(nameWords));
  for (let number = 1; ; number += 1) {
    const candidate = number === 1 ? name : `${name} ${number}`;
    if (!words.has(nameWords(candidate))) return candidate;
  }
}

/** A colour as #rrggbb, as a colour field gives it and the API keeps it. */
export function isColor(value: string): boolean {
  return /^#[0-9a-f]{6}$/.test(value);
}
