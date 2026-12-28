"use client";

import { useRouter } from "next/navigation";
import { useState, useTransition } from "react";

import controls from "@/components/controls.module.css";
import { Icon } from "@/components/icon";
import { Section } from "@/components/section";
import type { DefaultModel, Model } from "@/lib/api";
import { modelLabel } from "@/lib/models";
import { modelKey, modelRef, type ModelType } from "@/lib/project-form";
import { asSentence } from "@/lib/sentences";

import { chooseDefaultModel } from "./actions";
import styles from "./settings.module.css";

const keyOf = (model: Model) => modelKey({ platform: model.platform, modelId: model.id });

/**
 * The model new projects take for each type, saved as soon as another is chosen. Only models that can run are offered;
 * a default that can't run any more stays shown, saying why, until another is chosen.
 */
export function DefaultModels({ defaults, models }: { defaults: DefaultModel[]; models: Model[] }) {
  return (
    <Section
      id="default-models"
      icon="models"
      title="Default models"
      hint="The model a new project takes for each part of the movie. Projects that exist keep the models they chose."
    >
      <div className={`${styles.models} ${controls.fields}`}>
        {defaults.map((each) => (
          <DefaultModelField
            key={each.type}
            type={each.type}
            current={each.model}
            models={models.filter((model) => model.type === each.type && model.unavailable === null)}
          />
        ))}
      </div>
    </Section>
  );
}

function DefaultModelField({ type, current, models }: { type: ModelType; current: Model | null; models: Model[] }) {
  const router = useRouter();
  const [pending, startPending] = useTransition();
  const [error, setError] = useState<string | null>(null);
  const label = modelLabel(type);
  // The current default, offered too when it can't run, so the select shows it.
  const offered = current && !models.some((model) => keyOf(model) === keyOf(current)) ? [current, ...models] : models;
  function choose(key: string) {
    const { platform, modelId } = modelRef(key);
    startPending(async () => {
      const result = await chooseDefaultModel(type, { platform, model_id: modelId });
      setError(result?.error ?? null);
      if (!result?.error) router.refresh();
    });
  }
  return (
    <div className={styles.model}>
      <label>
        <span className={styles.modelName}>
          <Icon name={label.icon} size={16} />
          {label.name}
        </span>
        {label.makes && <span className={styles.modelMakes}>{label.makes}</span>}
        <select
          value={current ? keyOf(current) : ""}
          disabled={pending || offered.length === 0}
          // A refresh or Back mustn't put back what the state doesn't have (Fields start afresh in docs/client.md).
          autoComplete="off"
          onChange={(event) => choose(event.target.value)}
        >
          {!current && <option value="">None</option>}
          {offered.map((model) => (
            <option key={keyOf(model)} value={keyOf(model)} disabled={model.unavailable !== null}>
              {model.id} ({model.platform})
            </option>
          ))}
        </select>
      </label>
      {current?.unavailable && <p className={styles.warning}>{asSentence(current.unavailable)} Choose another.</p>}
      {offered.length === 0 && <p className={styles.modelMakes}>No {label.name.toLowerCase()} model can run.</p>}
      {error && (
        <p className={styles.error} role="alert">
          {error}
        </p>
      )}
    </div>
  );
}
