"use client";

import controls from "@/components/controls.module.css";

import { askForPlan } from "./actions";
import styles from "./settings.module.css";
import { useSave } from "./use-save";

/** Asks the provider for its plan again, rather than using what it said within the hour. */
export function CheckPlan({ platform }: { platform: string }) {
  const { pending, error, save } = useSave();
  return (
    <div className={styles.actions}>
      <button type="button" className={controls.secondary} disabled={pending} onClick={() => save(() => askForPlan(platform))}>
        {pending ? "Asking…" : "Check again"}
      </button>
      {error && <p className={styles.error}>{error}</p>}
    </div>
  );
}
