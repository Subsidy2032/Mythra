import { STATE_LABELS, type CellState } from "@/lib/scene-board";

import styles from "./state-badge.module.css";

/** Where an output stands, as a colored dot and its word: done, failed, out of date, making… */
export function StateBadge({ state, compact = false }: { state: CellState; compact?: boolean }) {
  return (
    <span className={`${styles.badge} ${compact ? styles.compact : ""}`} data-state={state} title={STATE_LABELS[state]}>
      <span className={styles.dot} aria-hidden />
      <span className={compact ? styles.hidden : undefined}>{STATE_LABELS[state]}</span>
    </span>
  );
}
