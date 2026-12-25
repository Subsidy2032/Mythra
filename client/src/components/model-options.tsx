"use client";

import type { Model, UnavailableKind } from "@/lib/api";
import { modelKey } from "@/lib/project-form";

// What a disabled option says after the model's name, by the kind of reason the API gives.
const WHY: Partial<Record<UnavailableKind, string>> = {
  not_run: ", not in this demo",
  not_installed: ", not installed here",
  api_key: ", needs an API key",
};

/**
 * The options of a model select (the project form's and the take panel's): the models that can run first, then those
 * that can't, disabled, each saying why in a few words, with the API's own words as its title. The few words go by
 * the kind of reason the API gives: a public demo runs only the mock models, a server without a client's libraries,
 * or without the Ollama that the local text model runs on (as with a release's images), can't run its models, and a
 * provider's models need its API key.
 */
export function ModelOptions({ models }: { models: Model[] }) {
  const ordered = [
    ...models.filter((model) => model.unavailable === null),
    ...models.filter((model) => model.unavailable !== null),
  ];
  return ordered.map((model) => {
    const key = modelKey({ platform: model.platform, modelId: model.id });
    const why = (model.unavailable_kind && WHY[model.unavailable_kind]) ?? ", can't run";
    return (
      <option key={key} value={key} disabled={model.unavailable !== null} title={model.unavailable ?? undefined}>
        {model.id} ({model.platform}){model.is_default ? ", default" : ""}
        {model.unavailable !== null ? why : ""}
      </option>
    );
  });
}
