"use client";

import { useDemo } from "@/components/demo";
import { Icon } from "@/components/icon";
import { LeaveLink } from "@/components/leave-link";
import { ModelOptions } from "@/components/model-options";
import { Section } from "@/components/section";
import type { Model } from "@/lib/api";
import { modelLabel } from "@/lib/models";
import {
  chosenModel,
  defaultModelNote,
  keptModels,
  modelKey,
  modelRef,
  modelsInUse,
  type ModelChoices,
  type ModelRef,
  type ModelType,
  type OwnModels,
  type Seeds,
} from "@/lib/project-form";

import styles from "./project-form.module.css";
import { useRules } from "./rules";
import { SeedField } from "./suggestions";

/**
 * A model for each type that has one to offer; every step of the type uses it. A saved project's steps keep the models
 * they have until one is chosen here for their type: where those are different, or one that isn't offered any more or
 * can't run here, an option of its own keeps them and a note says so. A new project is told where a type's default
 * can't run here, since another was chosen for it. Each type has a seed too, which everything its model makes uses
 * (unless an entry or an output has its own), so redoing something makes it the same way; empty for a new seed each
 * time.
 */
export function ModelChooser({
  models,
  unoffered,
  types: usedTypes,
  own,
  chosen,
  onChoose,
  seeds,
  onSeed,
}: {
  models: Model[];
  // Those no client lists, which can't be chosen: for the note on a type's default that is one, and whether one that a
  // saved project uses takes a seed.
  unoffered: Model[];
  // The types of model the project's workflow uses; only those are offered.
  types: ModelType[];
  // The models a saved project's steps use; none for a new project.
  own?: OwnModels;
  // Those chosen in the form.
  chosen: ModelChoices;
  // With null, a type's steps keep their own.
  onChoose: (type: ModelType, model: ModelRef | null) => void;
  seeds: Seeds;
  onSeed: (type: ModelType, seed: number | null) => void;
}) {
  const demo = useDemo();
  const types = useRules().model_types.filter(
    (type) => usedTypes.includes(type) && models.some((model) => model.type === type),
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
            here says why: a provider&apos;s need its API key, set in{" "}
            <LeaveLink href="/settings#api-keys">Settings</LeaveLink>, and most local ones need libraries this server may
            not have.
          </>
        )
      }
    >
      <div className={styles.models}>
        {types.map((type) => {
          const choice = chosen[type];
          const label = modelLabel(type);
          const inUse = modelsInUse(own, chosen, type);
          const kept = keptModels(models, own?.[type] ?? [], choice);
          // Whether a retired model takes one isn't known, so nothing is said of it.
          const seedless = inUse.every((model) => {
            const known = chosenModel([...models, ...unoffered], model);
            return known && !known.supports_seed;
          });
          const newNote = own || demo ? null : defaultModelNote([...models, ...unoffered], type, choice);
          const note = kept?.note ?? newNote;
          return (
            <div key={type} className={styles.model}>
              <label>
                <span className={styles.modelName}>
                  <Icon name={label.icon} size={16} />
                  {label.name}
                </span>
                {label.makes && <span className={styles.modelMakes}>{label.makes}</span>}
                <select
                  value={(choice || !kept) && inUse[0] ? modelKey(inUse[0]) : ""}
                  aria-describedby={note ? `model-note-${type}` : undefined}
                  onChange={(event) => onChoose(type, event.target.value ? modelRef(event.target.value) : null)}
                >
                  {kept && <option value="">{kept.option}</option>}
                  {/* Its own model that can't run is the option above, not one of those that can't be chosen. */}
                  <ModelOptions models={models.filter((model) => model.type === type && model !== kept?.listed)} />
                </select>
              </label>
              {note && (
                <span id={`model-note-${type}`} className={styles.modelNote}>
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
              {seedless && <span className={styles.modelMakes}>This model doesn&apos;t take a seed.</span>}
            </div>
          );
        })}
      </div>
    </Section>
  );
}
