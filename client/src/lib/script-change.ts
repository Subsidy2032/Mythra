import type { Script } from "@/lib/api";

/**
 * The project's rules a script take wasn't written with (nor changed with for every shot), in the project's order:
 * those added or reworded since, which applying the rules to it would keep its shots to. A take written before rules
 * were kept has none of them.
 */
export function rulesNotKept(script: Script | null, rules: string[]): string[] {
  const kept = new Set(script?.rules ?? []);
  return rules.filter((rule) => !kept.has(rule));
}

/** "rule" or "rules", after a count. */
export const rulesWord = (count: number) => (count === 1 ? "rule" : "rules");
