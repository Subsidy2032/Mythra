import type { StepInfo, StepModel, UnavailableKind } from "@/lib/api";
import { andList } from "@/lib/project-form";
import { asSentence } from "@/lib/sentences";

/** A model that some of a project's steps use and that can't run here, as the project's page says it. */
export type ModelThatCantRun = {
  // What tells it from the others: "kling/kling-4.0".
  key: string;
  // The steps that use it, by their labels: "Reference images and Keyframe".
  steps: string;
  // "kling-4.0 (kling)", as the model selects name it.
  model: string;
  // The API's reason, as a sentence.
  reason: string;
  kind: UnavailableKind | null;
};

/**
 * The models of a project's steps (GET /projects/{id}/models) that can't run here, each once, with every step that uses
 * it, in the order the API lists them. steps: the project's steps, for their labels; a step the client doesn't know
 * goes by its name.
 */
export function modelsThatCantRun(models: StepModel[], steps: StepInfo[]): ModelThatCantRun[] {
  const labels = new Map(steps.map((step) => [step.name, step.label]));
  const found = new Map<string, Omit<ModelThatCantRun, "steps"> & { steps: string[] }>();
  for (const each of models) {
    if (each.unavailable === null) continue;
    const key = `${each.platform}/${each.model_id}`;
    const model = found.get(key) ?? {
      key,
      steps: [],
      model: `${each.model_id} (${each.platform})`,
      reason: asSentence(each.unavailable),
      kind: each.unavailable_kind,
    };
    model.steps.push(labels.get(each.step) ?? each.step);
    found.set(key, model);
  }
  return [...found.values()].map((model) => ({ ...model, steps: andList(model.steps) }));
}
