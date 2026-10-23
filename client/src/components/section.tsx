import type { ReactNode } from "react";

import { Icon, type IconName } from "./icon";
import styles from "./section.module.css";

/**
 * One part of a form, as a card with a numbered header. The number comes from a CSS counter, so it follows the
 * sections shown; the rail beside the form (RailLayout) numbers them the same way. id: the rail's link to it.
 */
export function Section({
  id,
  icon,
  title,
  hint,
  children,
}: {
  id: string;
  icon: IconName;
  title: string;
  hint?: ReactNode;
  children: ReactNode;
}) {
  return (
    <section id={id} className={styles.section} aria-label={title}>
      <header className={styles.header}>
        <span className={styles.icon}>
          <Icon name={icon} size={20} />
        </span>
        <span className={styles.number} aria-hidden />
        <h2>{title}</h2>
        {hint && <p className={styles.hint}>{hint}</p>}
      </header>
      {children}
    </section>
  );
}
