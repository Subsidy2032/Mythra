import { Icon } from "@/components/icon";
import { StateBadge } from "@/components/state-badge";
import type { StepProgress } from "@/lib/scene-board";

import { ActionButton } from "../../action-button";
import { makeReferences } from "../../actions";
import { runScene, runTargets } from "./actions";
import styles from "./scene.module.css";

/**
 * The steps in the order a scene runs them, each with how many of its outputs are done; one with outputs it could
 * make now has a button that makes them, so the scene can be made a step at a time and checked in between.
 */
export function StepStrip({ projectId, scene, progress }: { projectId: string; scene: number; busy: boolean; progress: StepProgress[] }) {
  return (
    <nav className={styles.strip} aria-label="Steps">
      <ol>
        {progress.map(({ step, done, total, state, runnable, waiting }) => {
          // A run of the whole step fails while some of its outputs wait, so then each that can is run on its own.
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
              {runnable.length > 0 && (
                <ActionButton
                  action={run}
                  className={styles.stripRun}
                  title={`Make ${runnable.length === 1 ? "the one" : `the ${runnable.length}`} ${step.label.toLowerCase()} that can be made now`}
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
