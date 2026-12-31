import { StateBadge } from "@/components/state-badge";
import type { RemakeOffer } from "@/lib/remakes";
import type { StepProgress } from "@/lib/scene-board";
import type { StepOffer } from "@/lib/step-offer";

import { RemakeStep } from "./remake-step";
import { RunStep } from "./run-step";
import styles from "./scene.module.css";

/**
 * The steps in the order a scene runs them, each with how many of its outputs are done; one with outputs it could
 * make now has a button that makes them, so the scene can be made a step at a time and checked in between. The button
 * says how many it makes and what they cost, and what the step refuses to make as the scene is now, with why; with
 * nothing else to make, it's disabled. offers: by step, what its button makes (RunStep). remakes: by step, its outputs
 * in use that another model made, which a ↻ makes again (RemakeStep), with the costs' currency; remakesWait: why it
 * can't now, or null.
 */
export function StepStrip({
  projectId,
  scene,
  progress,
  offers,
  remakes,
  remakesWait,
  currency,
}: {
  projectId: string;
  scene: number;
  busy: boolean;
  progress: StepProgress[];
  offers: Record<string, StepOffer | null>;
  remakes: Record<string, RemakeOffer | null>;
  remakesWait: string | null;
  currency: string;
}) {
  return (
    <nav className={styles.strip} aria-label="Steps">
      <ol>
        {progress.map(({ step, done, total, state }) => (
          <li key={step.name} className={styles.stripStep} data-state={state ?? undefined}>
            {state && <StateBadge state={state} compact />}
            <span className={styles.stripLabel}>{step.label}</span>
            <span className={styles.stripCount}>
              {done}/{total}
            </span>
            <RunStep projectId={projectId} scene={scene} step={step} offer={offers[step.name]} />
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
        ))}
      </ol>
    </nav>
  );
}
