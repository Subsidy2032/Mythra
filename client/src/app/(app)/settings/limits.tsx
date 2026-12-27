"use client";

import { useState, type FormEvent } from "react";

import controls from "@/components/controls.module.css";
import { Section } from "@/components/section";
import type { LimitFields, LimitInfo, LimitTable } from "@/lib/api";

import { clearLimit, saveLimit } from "./actions";
import { sourceOf } from "./prices";
import styles from "./settings.module.css";
import { Unused } from "./unused";
import { useSave } from "./use-save";

const FIELDS: { key: keyof LimitFields; label: string }[] = [
  { key: "at_once", label: "At once" },
  { key: "per_minute", label: "Per minute" },
  { key: "per_day", label: "Per day" },
];

/**
 * How much each model may be used, by this deployment's accounts' plans: how many requests run at once, and how many
 * start in a minute or a day. Models in a group share its limit. Workers use a change from their next start of a
 * generation.
 */
export function Limits({ table }: { table: LimitTable }) {
  return (
    <Section
      id="limits"
      icon="gauge"
      title="Limits"
      hint="How many requests each provider takes from this deployment's accounts: at once, and in a minute or a day. An empty field keeps the list's; a model the list doesn't name runs one at a time."
    >
      <Unused settings={table.unused.filter((each) => each.kind === "limit")} />
      <div className={`${styles.limits} ${controls.fields}`}>
        <div className={styles.limitHead} aria-hidden>
          <span>Group or model</span>
          {FIELDS.map(({ key, label }) => (
            <span key={key}>{label}</span>
          ))}
          <span />
        </div>
        {[...table.groups, ...table.models].map((info) => (
          <LimitRow key={info.name} info={info} />
        ))}
      </div>
    </Section>
  );
}

function LimitRow({ info }: { info: LimitInfo }) {
  const { pending, error, save } = useSave();
  const initial = Object.fromEntries(FIELDS.map(({ key }) => [key, info.own?.[key] == null ? "" : String(info.own[key])]));
  const [values, setValues] = useState<Record<string, string>>(initial);
  const changed = FIELDS.some(({ key }) => values[key] !== initial[key]);
  const [problem, setProblem] = useState<string | null>(null);
  function submit(event: FormEvent) {
    event.preventDefault();
    const fields: Partial<LimitFields> = {};
    for (const { key } of FIELDS) {
      const value = values[key].trim();
      if (!value) continue;
      const count = Number(value);
      if (!Number.isInteger(count) || count < 1) return setProblem("A limit is a whole number, 1 or more.");
      fields[key] = count;
    }
    setProblem(null);
    save(() => saveLimit(info.name, fields));
  }
  return (
    <form
      className={styles.limit}
      onSubmit={submit}
      role="group"
      aria-label={info.name}
      // A refresh or Back mustn't put back what the state doesn't have (Fields start afresh in docs/client.md).
      autoComplete="off"
    >
      <div className={styles.limitName}>
        <span className={styles.modelName}>
          {/* A model's name may break after its platform, before the rest has to break anywhere. */}
          {info.name.split("/").map((part, index) => (
            <span key={index}>
              {index > 0 && (
                <>
                  /<wbr />
                </>
              )}
              {part}
            </span>
          ))}
        </span>
        {info.models.length > 0 && <span className={styles.modelMakes}>Shared by {info.models.join(", ")}</span>}
        {info.own && <span className={styles.modelMakes}>{sourceOf(info.own, info.updated_by, info.updated_at)}</span>}
        {info.problem && <span className={styles.warning}>{info.problem}</span>}
      </div>
      {FIELDS.map(({ key, label }) => (
        <label key={key}>
          <span className={styles.limitLabel}>{label}</span>
          <input
            inputMode="numeric"
            value={values[key]}
            placeholder={String(info.file?.[key] ?? (key === "at_once" ? 1 : "None"))}
            disabled={pending}
            onChange={(event) => setValues({ ...values, [key]: event.target.value })}
          />
        </label>
      ))}
      <div className={styles.limitActions}>
        {changed && (
          <button type="submit" className={`${controls.primary} ${styles.small}`} disabled={pending}>
            Save
          </button>
        )}
        {info.own && !changed && (
          <button
            type="button"
            className={`${controls.secondary} ${styles.small}`}
            disabled={pending}
            onClick={() => save(() => clearLimit(info.name))}
          >
            Use the list&apos;s
          </button>
        )}
      </div>
      {(problem || error) && (
        <p className={styles.error} role="alert">
          {problem || error}
        </p>
      )}
    </form>
  );
}
