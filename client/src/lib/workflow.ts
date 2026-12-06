import type { Names, ProjectRules, ResolvedWorkflow } from "./api";

/**
 * The rules as a project uses them: its workflow's steps, in the order it runs them, in place of every step. A step the
 * rules don't know (a client older than the server) is left out.
 */
export function rulesFor(rules: ProjectRules, workflow: ResolvedWorkflow): ProjectRules {
  const byName = new Map(rules.steps.map((step) => [step.name, step]));
  return { ...rules, steps: workflow.steps.flatMap((name) => byName.get(name) ?? []) };
}

/** A name with its first letter capitalized, for a heading or the start of a sentence: "scene" → "Scene". */
export function capitalized(name: string): string {
  return name.charAt(0).toUpperCase() + name.slice(1);
}

/** What a workflow calls a project and a scene, for projects made before workflows had names. */
export const DEFAULT_NAMES: Names = { project: "project", projects: "projects", scene: "scene", scenes: "scenes" };
