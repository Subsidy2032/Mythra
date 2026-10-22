"use client";

import type { Model } from "@/lib/api";
import { modelKey, modelRef, type ModelChoices, type ModelRef, type ModelType } from "@/lib/project-form";

import styles from "./new-project.module.css";
import { useRules } from "./rules";

// What each type's model makes (the steps that use it, in server/production/steps/). A type without a label here is
// shown by its name.
const MODEL_LABELS: Record<ModelType, string> = {
  text: "Text: scripts and suggestions",
  image: "Image: reference images and keyframes",
  video: "Video",
  speech: "Speech: voices",
  music: "Music",
  sound: "Sound: effects and ambience",
  lipsync: "Lip sync",
};

/** A model for each type that has one that can run; every step of the type uses it. */
export function ModelChooser({
  models,
  chosen,
  onChoose,
}: {
  models: Model[];
  chosen: ModelChoices;
  onChoose: (type: ModelType, model: ModelRef) => void;
}) {
  const types = useRules().model_types.filter((type) => models.some((model) => model.type === type));
  return (
    <section className={styles.section} aria-label="Models">
      <header>
        <h2>Models</h2>
        <p className={styles.hint}>Which model makes each part of the movie. Only models that can run are offered.</p>
      </header>
      <div className={styles.models}>
        {types.map((type) => {
          const choice = chosen[type];
          return (
            <label key={type}>
              {MODEL_LABELS[type] ?? type}
              <select
                value={choice ? modelKey(choice) : ""}
                onChange={(event) => onChoose(type, modelRef(event.target.value))}
              >
                {models
                  .filter((model) => model.type === type)
                  .map((model) => {
                    const key = modelKey({ platform: model.platform, modelId: model.id });
                    return (
                      <option key={key} value={key}>
                        {model.id} ({model.platform}){model.is_default ? ", default" : ""}
                      </option>
                    );
                  })}
              </select>
            </label>
          );
        })}
      </div>
    </section>
  );
}
