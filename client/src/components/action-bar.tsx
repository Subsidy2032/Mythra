import type { ReactNode } from "react";

import styles from "./action-bar.module.css";

/**
 * A form's bar kept at the bottom of the window: why it can't be sent (error), or else what it holds so far
 * (summary), then its buttons.
 */
export function ActionBar({ error, summary, children }: { error?: string | null; summary: ReactNode; children: ReactNode }) {
  return (
    <footer className={styles.bar}>
      {error ? (
        <p className={styles.error} role="alert">
          {error}
        </p>
      ) : (
        <p className={styles.summary}>{summary}</p>
      )}
      <div className={styles.actions}>{children}</div>
    </footer>
  );
}
