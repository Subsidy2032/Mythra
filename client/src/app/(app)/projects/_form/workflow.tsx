"use client";

import { Section } from "@/components/section";
import type { Workflow } from "@/lib/api";

import styles from "./project-form.module.css";

/**
 * The workflow a project runs (which steps make it, and what makes each kind of sound) and the options it picks for
 * the workflow's choices, each shown with what it means. A choice the project hasn't picked uses its default.
 */
export function WorkflowChooser({
  workflows,
  workflow,
  choices,
  onChoose,
  saved,
}: {
  workflows: Workflow[];
  workflow: string;
  choices: Record<string, string>;
  onChoose: (workflow: string, choices: Record<string, string>) => void;
  // Whether the project is saved, so a change puts what was made otherwise out of date.
  saved: boolean;
}) {
  const chosen = workflows.find((each) => each.id === workflow);
  const picked = (choiceId: string, fallback: string) => choices[choiceId] ?? fallback;
  return (
    <Section
      id="workflow"
      icon="workflow"
      title="Workflow"
      hint={
        saved
          ? "How it's made: which steps run, and what makes each kind of sound. Changing it keeps every take; what's made differently now is out of date."
          : "How it's made: which steps run, and what makes each kind of sound."
      }
    >
      <div className={styles.models}>
        {workflows.length > 1 && (
          <div className={styles.model}>
            <label>
              <span className={styles.modelName}>Kind of project</span>
              {chosen?.description && <span className={styles.modelMakes}>{chosen.description}</span>}
              <select
                name="workflow-picker"
                value={workflow}
                onChange={(event) => {
                  const next = workflows.find((each) => each.id === event.target.value);
                  // Its own choices start at their defaults.
                  if (next) onChoose(next.id, Object.fromEntries(next.choices.map((each) => [each.id, each.default])));
                }}
              >
                {workflows.map((each) => (
                  <option key={each.id} value={each.id}>
                    {each.name}
                  </option>
                ))}
              </select>
            </label>
          </div>
        )}
        {chosen?.choices.map((choice) => {
          const value = picked(choice.id, choice.default);
          const option = choice.options.find((each) => each.id === value);
          return (
            <div key={choice.id} className={styles.model}>
              <label>
                <span className={styles.modelName}>{choice.label}</span>
                <select
                  name={`choice-picker.${choice.id}`}
                  value={value}
                  onChange={(event) => onChoose(workflow, { ...choices, [choice.id]: event.target.value })}
                >
                  {choice.options.map((each) => (
                    <option key={each.id} value={each.id}>
                      {each.label}
                    </option>
                  ))}
                </select>
              </label>
              {option?.description && <span className={styles.modelMakes}>{option.description}</span>}
            </div>
          );
        })}
      </div>
    </Section>
  );
}
