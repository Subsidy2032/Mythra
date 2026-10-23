/** A hue from a project's ID, so its poster keeps its own color wherever it's shown. */
export function hueOf(id: string): number {
  let hash = 0;
  for (const char of id) hash = (hash * 31 + char.charCodeAt(0)) % 360;
  return hash;
}
