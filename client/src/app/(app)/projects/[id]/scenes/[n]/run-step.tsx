"use client";

import controls from "@/components/controls.module.css";
import { Icon } from "@/components/icon";
import type { StepInfo } from "@/lib/api";
import { locationOf } from "@/lib/scene-board";
import type { Offer, StepOffer } from "@/lib/step-offer";

import { makeReferences } from "../../actions";
import { useRefusal, useRun } from "../../use-run";
import { runScene } from "./actions";
import { MakeButton } from "./make-button";
import styles from "./scene.module.css";

/**
 * The ▶ beside a step, which makes the outputs of it that can be made now, asking first when that costs (MakeButton).
 * offer: what those are, or null for nothing, which shows no ▶.
 */
export function RunStep({
  projectId,
  scene,
  step,
  offer,
}: {
  projectId: string;
  scene: number;
  step: StepInfo;
  offer: StepOffer | null;
}) {
  const { pending, error, run } = useRun();
  const refusal = useRefusal(error, pending, offer !== null);
  // Only what the title counts, and with the model that was to make it, whatever has changed since the page was loaded:
  // also for what was free, and so went without a question.
  const make = ({ outputs, model }: Offer) =>
    run(() => {
      if (step.scope === "asset") {
        return makeReferences(projectId, scene, model, outputs.map(({ step, target }) => ({ step, target })));
      }
      const only = {
        model,
        outputs: outputs.map(({ target }) => {
          const location = locationOf(target);
          return { shot: target.shot, effect: target.effect, ...(location !== null && { location }) };
        }),
      };
      return runScene(projectId, scene, { action: "run", step: step.name, only });
    });
  const label = step.label.toLowerCase();
  return (
    <>
      <MakeButton
        offer={offer}
        question={`Make ${label}?`}
        make={make}
        className={styles.stripRun}
        title={offer?.title ?? ""}
        disabled={pending}
      >
        {pending ? "…" : <Icon name="play" size={12} />}
        <span className={styles.visuallyHidden}>Make {label}</span>
      </MakeButton>
      {offer && refusal && (
        <span className={controls.error} role="alert">
          {refusal}
        </span>
      )}
    </>
  );
}
