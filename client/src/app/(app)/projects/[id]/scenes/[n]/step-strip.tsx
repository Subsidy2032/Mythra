import { Icon } from "@/components/icon";
import { StateBadge } from "@/components/state-badge";
import type { Names } from "@/lib/api";
import type { RemakeOffer } from "@/lib/remakes";
import { stepRun, stepRunTitle, type StepProgress } from "@/lib/scene-board";

import { ActionButton } from "../../action-button";
import { makeReferences } from "../../actions";
import { runScene, runTargets } from "./actions";
import { RemakeStep } from "./remake-step";
import styles from "./scene.module.css";

/**
 * The steps in the order a scene runs them, each with how many of its outputs are done; one with outputs it could
 * make now has a button that makes them, so the scene can be made a step at a time and checked in between. The button
 * says how many it makes, and what the step refuses to make as the scene is now, with why; with nothing else to make,
 * it's disabled. remakes: by step, its outputs in use that another model made, which a ↻ makes again (RemakeStep), with
 * the costs' currency; remakesWait: why it can't now, or null.
 */
export function StepStrip({
  projectId,
  scene,
  progress,
  names,
  remakes,
  remakesWait,
  currency,
}: {
  projectId: string;
  scene: number;
  busy: boolean;
  progress: StepProgress[];
  names: Names;
  remakes: Record<string, RemakeOffer | null>;
  remakesWait: string | null;
  currency: string;
}) {
  return (
    <nav className={styles.strip} aria-label="Steps">
      <ol>
        {progress.map((each) => {
          const { step, done, total, state, refused } = each;
          // What the button queues, by the rule its title goes by (stepRun): one run of the whole step, or a run of
          // each output it counts.
          const { makes, whole } = stepRun(each);
          const run =
            step.scope === "asset"
              ? makeReferences.bind(null, projectId, makes.map(({ status }) => ({ step: status.step, target: status.target })))
              : whole
                ? runScene.bind(null, projectId, scene, { action: "run", step: step.name })
                : runTargets.bind(
                    null,
                    projectId,
                    scene,
                    step.name,
                    makes.map(({ status }) => ({ shot: status.target.shot, effect: status.target.effect })),
                  );
          return (
            <li key={step.name} className={styles.stripStep} data-state={state ?? undefined}>
              {state && <StateBadge state={state} compact />}
              <span className={styles.stripLabel}>{step.label}</span>
              <span className={styles.stripCount}>
                {done}/{total}
              </span>
              {makes.length + refused.length > 0 && (
                <ActionButton
                  action={run}
                  className={styles.stripRun}
                  title={stepRunTitle(each, names.scene)}
                  disabled={!makes.length}
                  pendingLabel="…"
                >
                  <Icon name="play" size={12} />
                  <span className={styles.visuallyHidden}>Make {step.label.toLowerCase()}</span>
                </ActionButton>
              )}
              {step.name in remakes && (
                <RemakeStep
                  projectId={projectId}
                  scene={scene}
                  step={step}
                  steps={progress.map((every) => every.step)}
                  offer={remakes[step.name]}
                  currency={currency}
                  waits={remakesWait}
                />
              )}
            </li>
          );
        })}
      </ol>
    </nav>
  );
}
