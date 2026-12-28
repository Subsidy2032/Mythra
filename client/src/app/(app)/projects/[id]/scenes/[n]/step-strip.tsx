import { Icon } from "@/components/icon";
import { StateBadge } from "@/components/state-badge";
import type { Names } from "@/lib/api";
import { stepRunTitle, type StepProgress } from "@/lib/scene-board";

import { ActionButton } from "../../action-button";
import { makeReferences } from "../../actions";
import { runScene, runTargets } from "./actions";
import styles from "./scene.module.css";

/**
 * The steps in the order a scene runs them, each with how many of its outputs are done; one with outputs it could
 * make now has a button that makes them, so the scene can be made a step at a time and checked in between. The button
 * says how many it makes, and what the step refuses to make as the scene is now, with why; with nothing else to make,
 * it's disabled.
 */
export function StepStrip({
  projectId,
  scene,
  progress,
  names,
}: {
  projectId: string;
  scene: number;
  busy: boolean;
  progress: StepProgress[];
  names: Names;
}) {
  return (
    <nav className={styles.strip} aria-label="Steps">
      <ol>
        {progress.map((each) => {
          const { step, done, total, state, runnable, refused, waiting } = each;
          // A run of the whole step goes past what the step refuses to make, and its job then says why that's left. It
          // would go past what waits too, but end failed for it, and show it as queued until then, though the button
          // doesn't promise it, so while some outputs wait, each that can be made is run on its own.
          const run =
            step.scope === "asset"
              ? makeReferences.bind(null, projectId, runnable.map(({ status }) => ({ step: status.step, target: status.target })))
              : waiting === 0
                ? runScene.bind(null, projectId, scene, { action: "run", step: step.name })
                : runTargets.bind(
                    null,
                    projectId,
                    scene,
                    step.name,
                    runnable.map(({ status }) => ({ shot: status.target.shot, effect: status.target.effect })),
                  );
          return (
            <li key={step.name} className={styles.stripStep} data-state={state ?? undefined}>
              {state && <StateBadge state={state} compact />}
              <span className={styles.stripLabel}>{step.label}</span>
              <span className={styles.stripCount}>
                {done}/{total}
              </span>
              {runnable.length + refused.length > 0 && (
                <ActionButton
                  action={run}
                  className={styles.stripRun}
                  title={stepRunTitle(each, names.scene)}
                  disabled={!runnable.length}
                  pendingLabel="…"
                >
                  <Icon name="play" size={12} />
                  <span className={styles.visuallyHidden}>Make {step.label.toLowerCase()}</span>
                </ActionButton>
              )}
            </li>
          );
        })}
      </ol>
    </nav>
  );
}
