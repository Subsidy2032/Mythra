import type { ReactNode } from "react";

import styles from "./action-bar.module.css";

/**
 * A form's bar kept at the bottom of the window: why it can't be sent (error), or else what it holds so far
 * (summary), then its buttons. notice: something to know before sending it, with what to do about it, in a row above,
 * which isn't there while it renders nothing.
 */
export function ActionBar({
  notice,
  error,
  summary,
  children,
}: {
  notice?: ReactNode;
  error?: string | null;
  summary: ReactNode;
  children: ReactNode;
}) {
  return (
    <footer className={styles.bar}>
      {notice && <div className={styles.notice}>{notice}</div>}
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
