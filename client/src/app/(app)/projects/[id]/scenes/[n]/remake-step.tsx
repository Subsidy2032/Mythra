"use client";

import { useState } from "react";

import { ConfirmDialog } from "@/components/confirm-dialog";
import controls from "@/components/controls.module.css";
import { Icon } from "@/components/icon";
import { useNumbering } from "@/components/numbering";
import type { StepInfo } from "@/lib/api";
import { aboutCost } from "@/lib/costs";
import { andList } from "@/lib/project-form";
import { madeFirst, putOutOfDate, remakeRequest, type RemakeOffer } from "@/lib/remakes";
import { outOfDateNotice, outOfDateWith } from "@/lib/scene-board";

import { useRun } from "../../use-run";
import { runScene } from "./actions";
import styles from "./scene.module.css";

// With more outputs than these, they can be ticked or unticked together.
const FEW = 4;

/**
 * The ↻ beside a step some of whose outputs in use another model made: it lists them, each with a tick and what a take
 * costs with the step's model now, says what the new takes can put out of date, and makes those ticked again as one job.
 * offer: what there is to make again (null for nothing, which shows no ↻). steps: the workflow's, for what goes out of
 * date. waits: why it can't be asked for now, or null.
 *
 * What's asked for is what was shown when the question was opened, whatever the page learns while it's open: the job
 * makes nothing that isn't so any more by its turn (Making again what another model made in docs/api.md).
 */
export function RemakeStep({
  projectId,
  scene,
  step,
  steps,
  offer,
  currency,
  waits,
}: {
  projectId: string;
  scene: number;
  step: StepInfo;
  steps: StepInfo[];
  offer: RemakeOffer | null;
  currency: string;
  waits: string | null;
}) {
  const numbering = useNumbering();
  const { pending, error, run } = useRun();
  // The offer the open question is about, and the outputs unticked in it, by key.
  const [asked, setAsked] = useState<RemakeOffer | null>(null);
  const [unticked, setUnticked] = useState<string[]>([]);
  const shown = asked ?? offer;
  if (!shown) return error && <Failed error={error} />;

  const { model, outputs, later } = shown;
  // The model that made them, said once where one made them all, so a long list stays short; else beside each.
  const [maker, ...makers] = new Set(outputs.map(({ madeBy }) => madeBy));
  const chosen = outputs.filter(({ key }) => !unticked.includes(key));
  const keys = chosen.map(({ key }) => key);
  const cost = {
    cost: chosen.reduce((sum, { perTake }) => sum + (perTake ?? 0), 0),
    unknown: chosen.filter(({ perTake }) => perTake === null).length,
  };
  const outOfDate = outOfDateWith(
    putOutOfDate(shown, keys).map((each) => ({ ...each, asks: null, kept_by: [] })),
    steps,
    numbering,
  );
  const price = aboutCost(cost, currency);
  const first = madeFirst(shown, keys);
  const edited = chosen.filter((each) => each.edited).map(({ name }) => name);
  return (
    <>
      <ConfirmDialog
        title={`Make these again with ${model}?`}
        confirm={chosen.length ? `Make ${chosen.length} again` : "Make again"}
        cancel="Not now"
        danger={false}
        confirmDisabled={!chosen.length || waits !== null}
        onConfirm={() => run(() => runScene(projectId, scene, remakeRequest(shown, keys)))}
        onClose={() => setAsked(null)}
        trigger={(open) =>
          offer && (
            <button
              type="button"
              className={styles.stripRemake}
              onClick={() => {
                setAsked(offer);
                setUnticked([]);
                open();
              }}
              disabled={pending || waits !== null}
              title={waits ?? `${offer.outputs.length} made by another model: choose which to make again with ${offer.model}`}
            >
              {pending ? "…" : <Icon name="redo" size={12} />}
              <span className={styles.visuallyHidden}>{step.label} made by another model</span>
            </button>
          )
        }
      >
        <fieldset className={styles.runChoice}>
          <legend>
            {step.label} made by {makers.length ? "other models" : maker}
          </legend>
          {outputs.map(({ key, name, madeBy, perTake }) => (
            <label key={key}>
              <input
                type="checkbox"
                checked={!unticked.includes(key)}
                onChange={(event) =>
                  setUnticked(event.target.checked ? unticked.filter((each) => each !== key) : [...unticked, key])
                }
                // A refresh or Back mustn't put back what the state doesn't have (Fields start afresh in docs/client.md).
                autoComplete="off"
              />
              <span className={styles.remakeWhat}>
                <span>{name}</span>{" "}
                {makers.length > 0 && <span className={styles.remakeMaker}>made by {madeBy}</span>}{" "}
                <span className={styles.runPrice}>
                  {perTake === null ? "cost not known" : aboutCost({ cost: perTake, unknown: 0 }, currency)}
                </span>
              </span>
            </label>
          ))}
          {outputs.length > FEW && (
            <button
              type="button"
              className={styles.link}
              onClick={() => setUnticked(chosen.length ? outputs.map(({ key }) => key) : [])}
            >
              {chosen.length ? "Untick all" : "Tick all"}
            </button>
          )}
        </fieldset>
        {price && (
          <p>{cost.unknown === chosen.length ? "What that costs isn't known." : `That's ${price}, at one take of each.`}</p>
        )}
        {waits && <p>{waits}.</p>}
        {outOfDate && <p>{outOfDateNotice("The new takes can put out of date", outOfDate)}</p>}
        {first.length > 0 && (
          <p>
            Some of what these are made from was made by another model too ({andList(first)}). To make that again as well,
            do it first, since it can put these out of date.
          </p>
        )}
        {edited.length > 0 && (
          <p>
            What you changed in the editor stays with the takes it was made on, so the new{" "}
            {edited.length === 1 ? "clip" : "clips"} of {andList(edited)} {edited.length === 1 ? "plays" : "play"} as the
            script plans {edited.length === 1 ? "it" : "them"}.
          </p>
        )}
        {later > 0 && (
          <p>
            {later} more made by another model can be made again once what {later === 1 ? "it waits" : "they wait"} for is
            done.
          </p>
        )}
        <p>
          Each new take is used once it&apos;s made, and the one there is now is kept. Takes you uploaded, cropped or
          changed by describing the change aren&apos;t listed, and stay in use. It stops as soon as making one fails.
        </p>
      </ConfirmDialog>
      {error && <Failed error={error} />}
    </>
  );
}

function Failed({ error }: { error: string }) {
  return (
    <span className={controls.error} role="alert">
      {error}
    </span>
  );
}
