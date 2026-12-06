"use client";

import { Icon, type IconName } from "@/components/icon";
import { Section } from "@/components/section";
import type { Model } from "@/lib/api";
import {
  chosenModel,
  modelKey,
  modelRef,
  type ModelChoices,
  type ModelRef,
  type ModelType,
  type Seeds,
} from "@/lib/project-form";

import styles from "./project-form.module.css";
import { useRules } from "./rules";
import { SeedField } from "./suggestions";

// What each type's model makes (the steps that use it, in server/production/steps/). A type without a label here is
// shown by its name.
const MODEL_LABELS: Record<ModelType, { name: string; makes: string; icon: IconName }> = {
  text: { name: "Text", makes: "Scripts and suggestions", icon: "document" },
  image: { name: "Image", makes: "Reference images and keyframes", icon: "image" },
  video: { name: "Video", makes: "Shots from keyframes", icon: "video" },
  speech: { name: "Speech", makes: "Voices", icon: "narrator" },
  music: { name: "Music", makes: "Music tracks", icon: "track" },
  sound: { name: "Sound", makes: "Effects and ambience", icon: "sound" },
  lipsync: { name: "Lip sync", makes: "Mouths matched to speech", icon: "lipsync" },
};

/**
 * A model for each type that has one that can run; every step of the type uses it. Each type has a seed too, which
 * everything its model makes uses (unless an entry or an output has its own), so redoing something makes it the same
 * way; empty for a new seed each time.
 */
export function ModelChooser({
  models,
  types: used,
  chosen,
  onChoose,
  seeds,
  onSeed,
}: {
  models: Model[];
  // The types of model the project's workflow uses; only those are offered.
  types: ModelType[];
  chosen: ModelChoices;
  onChoose: (type: ModelType, model: ModelRef) => void;
  seeds: Seeds;
  onSeed: (type: ModelType, seed: number | null) => void;
}) {
  const types = useRules().model_types.filter(
    (type) => used.includes(type) && models.some((model) => model.type === type),
  );
  return (
    <Section
      id="models"
      icon="models"
      title="Models"
      hint="Which model makes each part of the movie, and the seed it makes everything with. Only models that can run are offered."
    >
      <div className={styles.models}>
        {types.map((type) => {
          const choice = chosen[type];
          const label = MODEL_LABELS[type] ?? { name: type, makes: "", icon: "models" };
          const seedable = !!chosenModel(models, choice)?.supports_seed;
          return (
            <div key={type} className={styles.model}>
              <label>
                <span className={styles.modelName}>
                  <Icon name={label.icon} size={16} />
                  {label.name}
                </span>
                {label.makes && <span className={styles.modelMakes}>{label.makes}</span>}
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
              {/* Kept, and still editable, while the model takes none, for when one that does is chosen. */}
              <SeedField
                label={`the ${label.name.toLowerCase()} model`}
                seed={seeds[type] ?? null}
                onSeed={(seed) => onSeed(type, seed)}
                placeholder="New each time"
              />
              {!seedable && <span className={styles.modelMakes}>This model doesn&apos;t take a seed.</span>}
            </div>
          );
        })}
      </div>
    </Section>
  );
}
