"use client";

import Link from "next/link";
import { Fragment } from "react";

import { ConfirmDialog } from "@/components/confirm-dialog";
import controls from "@/components/controls.module.css";
import { useNames } from "@/components/names";
import type { SceneScript } from "@/lib/script-change";

import { applyRules } from "./actions";
import styles from "./project.module.css";
import { useRun } from "./use-run";

/** Scenes by their places, each opening its script's takes: "scenes 1, 2 and 4". */
function Scenes({ projectId, scripts }: { projectId: string; scripts: SceneScript[] }) {
  const names = useNames();
  return (
    <>
      {scripts.length === 1 ? names.scene : names.scenes}{" "}
      {scripts.map(({ scene, place }, index) => (
        <Fragment key={scene}>
          {index > 0 && (index === scripts.length - 1 ? " and " : ", ")}
          <Link href={`/projects/${encodeURIComponent(projectId)}/scenes/${scene}?output=script`}>{place}</Link>
        </Fragment>
      ))}
    </>
  );
}

/**
 * Which scripts were written before some of the project's rules (scriptsBeforeRules), over the scenes, with a way to
 * apply the rules to all of them, which asks first. cost: what that costs in words, or null when it costs nothing or
 * isn't known.
 */
export function ApplyRules({
  projectId,
  rules,
  apply,
  again,
  cost,
}: {
  projectId: string;
  rules: string[];
  apply: SceneScript[];
  again: SceneScript[];
  cost: string | null;
}) {
  const names = useNames();
  const { pending, error, run } = useRun();
  const one = apply.length === 1;
  const which = one ? `${names.scene} ${apply[0].place}` : `${apply.length} ${names.scenes}`;
  return (
    <aside className={styles.rulesNote} aria-label="Scripts written before a rule">
      <p>
        The {one ? "script" : "scripts"} of <Scenes projectId={projectId} scripts={apply} /> {one ? "was" : "were"}{" "}
        written before {rules.length === 1 ? "a rule" : "some of the project's rules"}:
      </p>
      <ul>
        {rules.map((rule) => (
          <li key={rule}><bdi>{rule}</bdi></li>
        ))}
      </ul>
      {again.length > 0 && (
        <p>
          The {again.length === 1 ? "script" : "scripts"} of <Scenes projectId={projectId} scripts={again} />{" "}
          {again.length === 1 ? "has to be written again, which keeps it" : "have to be written again, which keeps them"}{" "}
          to every rule.
        </p>
      )}
      <ConfirmDialog
        title={`Apply the rules to ${which}?`}
        confirm="Apply the rules"
        cancel="Not now"
        danger={false}
        onConfirm={() => run(() => applyRules(projectId, apply.map(({ scene, take }) => ({ scene, take }))))}
        trigger={(open) => (
          <button type="button" className={controls.secondary} disabled={pending} onClick={open}>
            {pending ? "Queuing…" : `Apply to ${one ? which : `these ${which}`}`}
          </button>
        )}
      >
        <p>
          The text model rewrites the shots that don&apos;t keep to the project&apos;s rules, with one call for{" "}
          {one ? "the script" : "each script"}
          {cost && `, ${cost}${one ? "" : " in all"}`}.
        </p>
        <ul>
          {!one && <li>The scripts are changed one after another.</li>}
          <li>While a script is changed, nothing else in the {names.project} can be changed or made.</li>
          <li>
            What&apos;s made from a rewritten shot, such as its keyframe and video, goes out of date. Making it again
            calls its model, at a cost.
          </li>
          <li>The takes the scripts have now are kept.</li>
        </ul>
      </ConfirmDialog>
      {error && (
        <span className={controls.error} role="alert">
          {error}
        </span>
      )}
    </aside>
  );
}
