import type { Names, ProjectRules, ResolvedWorkflow, StepInfo } from "./api";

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

/**
 * The step that makes each shot's keyframe, the still its video starts from, which shows the shot until its clip plays;
 * undefined for a workflow without keyframes. A shot without one (where they're optional) has no poster.
 */
export function keyframeStep(steps: StepInfo[]): StepInfo | undefined {
  return steps.find((step) => step.frame === "first");
}

/**
 * The step that makes each staged shot's plate, the empty place from its camera that its keyframe is drawn on: a
 * shot's image that isn't one of its frames. Undefined for a project that isn't staged in 3D.
 */
export function plateStep(steps: StepInfo[]): StepInfo | undefined {
  return steps.find((step) => step.scope === "shot" && step.media === "image" && step.frame === null);
}

/** The step that stages a scene in its location's set, a layout of the scene. Undefined for a project that isn't staged in 3D. */
export function stagingStep(steps: StepInfo[]): StepInfo | undefined {
  return steps.find((step) => step.scope === "scene" && step.media === "layout");
}

/** The step that makes each location's set, a layout of the place. Undefined for a project that isn't staged in 3D. */
export function setStep(steps: StepInfo[]): StepInfo | undefined {
  return steps.find((step) => step.scope === "asset" && step.media === "layout");
}
