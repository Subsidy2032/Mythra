"use client";

import type { Model } from "@/lib/api";
import { modelKey, modelOptionText } from "@/lib/project-form";

/**
 * The options of a model select (the project form's and the take panel's): the models that can run first, then those
 * that can't, disabled, each saying why in a few words (modelOptionText), with the API's own words as its title. The
 * few words go by the kind of reason the API gives: a public demo runs only the mock models, a server without a
 * client's libraries, or without the Ollama that the local text model runs on (as with a release's images), can't run
 * its models, and a provider's models need its API key. The edit form leaves out a type's own model that can't run,
 * which it keeps as an option that can be chosen (keptModels).
 */
export function ModelOptions({ models }: { models: Model[] }) {
  const ordered = [
    ...models.filter((model) => model.unavailable === null),
    ...models.filter((model) => model.unavailable !== null),
  ];
  return ordered.map((model) => {
    const key = modelKey({ platform: model.platform, modelId: model.id });
    return (
      <option key={key} value={key} disabled={model.unavailable !== null} title={model.unavailable ?? undefined}>
        {modelOptionText(model)}
      </option>
    );
  });
}
