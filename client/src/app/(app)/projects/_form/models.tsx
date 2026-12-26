"use client";

import Link from "next/link";

import { useDemo } from "@/components/demo";
import { Icon } from "@/components/icon";
import { ModelOptions } from "@/components/model-options";
import { Section } from "@/components/section";
import type { Model } from "@/lib/api";
import { modelLabel } from "@/lib/models";
import {
  chosenModel,
  defaultModelNote,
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

/**
 * A model for each type that has one that can run; every step of the type uses it. Each type has a seed too, which
 * everything its model makes uses (unless an entry or an output has its own), so redoing something makes it the same
 * way; empty for a new seed each time. A new project is told where a type's default can't run here, since another was
 * chosen for it.
 */
export function ModelChooser({
  models,
  types: used,
  chosen,
  onChoose,
  seeds,
  onSeed,
  saved,
}: {
  models: Model[];
  // The types of model the project's workflow uses; only those are offered.
  types: ModelType[];
  chosen: ModelChoices;
  onChoose: (type: ModelType, model: ModelRef) => void;
  seeds: Seeds;
  onSeed: (type: ModelType, seed: number | null) => void;
  // Whether the project is saved: it keeps its own models, so only a new one is told about a default that can't run.
  saved: boolean;
}) {
  const demo = useDemo();
  const types = useRules().model_types.filter(
    (type) => used.includes(type) && models.some((model) => model.type === type),
  );
  return (
    <Section
      id="models"
      icon="models"
      title="Models"
      hint={
        demo ? (
          <>
            Which model makes each part of the movie, and the seed it makes everything with. This demo runs only the mock
            models, which make placeholders; the others are listed to show what Mythra works with.
          </>
        ) : (
          <>
            Which model makes each part of the movie, and the seed it makes everything with. A model that can&apos;t run
            here says why: a provider&apos;s need its API key, set in <Link href="/settings#api-keys">Settings</Link>, and
            most local ones need libraries this server may not have.
          </>
        )
      }
    >
      <div className={styles.models}>
        {types.map((type) => {
          const choice = chosen[type];
          const label = modelLabel(type);
          const seedable = !!chosenModel(models, choice)?.supports_seed;
          const note = saved || demo ? null : defaultModelNote(models, type, choice);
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
                  aria-describedby={note ? `default-${type}` : undefined}
                  onChange={(event) => onChoose(type, modelRef(event.target.value))}
                >
                  <ModelOptions models={models.filter((model) => model.type === type)} />
                </select>
              </label>
              {note && (
                <span id={`default-${type}`} className={styles.modelNote}>
                  {note}
                </span>
              )}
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
