import type { Job, SceneSummary, Script } from "@/lib/api";
import { needsWork } from "@/lib/scene-board";

/**
 * The project's rules a script take wasn't written with (nor changed with for every shot), in the project's order:
 * those added or reworded since, which applying the rules to it would keep its shots to. A take written before rules
 * were kept has none of them.
 */
export function rulesNotKept(script: Pick<Script, "rules"> | null, rules: string[]): string[] {
  const kept = new Set(script?.rules ?? []);
  return rules.filter((rule) => !kept.has(rule));
}

/** "rule" or "rules", after a count. */
export const rulesWord = (count: number) => (count === 1 ? "rule" : "rules");

/**
 * What changing a script take without words does: keeps its shots to the project's rules, where it has any, and fits
 * them to the set the take was written before (set: whose set that is, or null for a take that fits its own). button:
 * what does it; hint: what leaving the words empty is for. Null when neither asks for a change, so it needs words.
 */
export function withoutWords(rules: string[], set: string | null): { button: string; hint: string } | null {
  if (rules.length && set !== null) {
    return {
      button: "Apply the rules and fit it to the set",
      hint: "or leave it empty to apply the rules and fit it to the set",
    };
  }
  if (rules.length) return { button: "Apply the rules", hint: "or leave it empty to apply the rules" };
  if (set !== null) return { button: "Fit it to the set", hint: "or leave it empty to fit it to the set" };
  return null;
}

/** A scene's script in use: the scene's number, its place among the project's scenes, and the take. */
export type SceneScript = { scene: number; place: number; take: number };

/**
 * Whether one of the project's unfinished jobs is writing or changing the scene's script, or is to. A run of the whole
 * scene writes it only when it needs work.
 */
function scriptComing(jobs: Job[], { number, script }: SceneSummary): boolean {
  return jobs.some(
    (job) =>
      job.scene === number &&
      (job.step === "script" || (job.kind === "run_all" && script !== null && needsWork(script.state))),
  );
}

/**
 * The scripts written before some of the project's rules, and those rules, in the project's order: those the rules can
 * be applied to (apply), and those that have to be written again (again: out of date, or their last writing failed),
 * which keeps them to every rule. A change would count one of those as up to date, so they're left out of it. One a job
 * is writing or changing, or is to, is in neither. scenes: all of the project's, in order; jobs: those that haven't
 * finished.
 */
export function scriptsBeforeRules(
  scenes: SceneSummary[],
  rules: string[],
  jobs: Job[],
): { rules: string[]; apply: SceneScript[]; again: SceneScript[] } {
  const before = scenes.flatMap((scene, index) => {
    const { number, script } = scene;
    const notKept = script ? rulesNotKept(script, rules) : [];
    if (!script || !notKept.length || scriptComing(jobs, scene)) return [];
    return [{ script: { scene: number, place: index + 1, take: script.take }, notKept, again: needsWork(script.state) }];
  });
  const apply = before.filter((each) => !each.again);
  const unkept = new Set(apply.flatMap((each) => each.notKept));
  return {
    rules: rules.filter((rule) => unkept.has(rule)),
    apply: apply.map((each) => each.script),
    again: before.filter((each) => each.again).map((each) => each.script),
  };
}
