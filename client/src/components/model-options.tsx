"use client";

import type { Model } from "@/lib/api";
import { modelKey } from "@/lib/project-form";

import { useDemo } from "./demo";

/**
 * The options of a model select (the project form's and the take panel's): the models that can run first, then those
 * that can't, disabled, each saying why in a few words, with the API's own words as its title. In a public demo, only
 * the mock models run, so the others aren't in it; otherwise what keeps a listed model from running is its provider's
 * API key.
 */
export function ModelOptions({ models }: { models: Model[] }) {
  const demo = useDemo();
  const why = demo ? ", not in this demo" : ", needs an API key";
  const ordered = [
    ...models.filter((model) => model.unavailable === null),
    ...models.filter((model) => model.unavailable !== null),
  ];
  return ordered.map((model) => {
    const key = modelKey({ platform: model.platform, modelId: model.id });
    return (
      <option key={key} value={key} disabled={model.unavailable !== null} title={model.unavailable ?? undefined}>
        {model.id} ({model.platform}){model.is_default ? ", default" : ""}
        {model.unavailable !== null ? why : ""}
      </option>
    );
  });
}
