"use client";

import { useEffect, useState, type ReactNode } from "react";

import { Icon, type IconName } from "./icon";
import styles from "./rail.module.css";

/** A form's section, for the rail beside it; count: how many it has, for those that list things. */
export type RailItem = { id: string; label: string; icon: IconName; count?: number };

/**
 * The id of the section being read: the first, in the form's order, of those in the upper part of the window. Each
 * change says only which sections came in or went out, so the ones in it are kept; taking the last one to come in
 * kept a short section marked after the window jumped past it.
 */
function useActiveSection(ids: string[]): string {
  const [active, setActive] = useState(ids[0]);
  const joined = ids.join(" ");
  useEffect(() => {
    const order = joined.split(" ");
    const inBand = new Set<string>();
    const observer = new IntersectionObserver(
      (entries) => {
        for (const entry of entries) {
          if (entry.isIntersecting) inBand.add(entry.target.id);
          else inBand.delete(entry.target.id);
        }
        const first = order.find((id) => inBand.has(id));
        if (first) setActive(first);
      },
      // A band from just under the app bar to 40% down the window.
      { rootMargin: "-80px 0px -60% 0px" },
    );
    for (const id of order) {
      const section = document.getElementById(id);
      if (section) observer.observe(section);
    }
    return () => observer.disconnect();
  }, [joined]);
  return active;
}

/**
 * A long form's page: a rail of its sections (Section, numbered the same way) that marks the one being read, beside
 * the form; a row of chips above it on narrow screens. title: what the rail lists.
 */
export function RailLayout({ title, items, children }: { title: string; items: RailItem[]; children: ReactNode }) {
  const active = useActiveSection(items.map(({ id }) => id));
  return (
    <div className={styles.layout}>
      <nav className={styles.rail} aria-label="Sections">
        <p className={styles.title}>{title}</p>
        {items.map(({ id, label, icon, count }, index) => (
          <a
            key={id}
            href={`#${id}`}
            className={`${styles.link} ${id === active ? styles.active : ""}`}
            aria-current={id === active ? "location" : undefined}
          >
            <span className={styles.number}>{String(index + 1).padStart(2, "0")}</span>
            <Icon name={icon} size={16} />
            <span className={styles.label}>{label}</span>
            {count !== undefined && <span className={styles.count}>{count}</span>}
          </a>
        ))}
      </nav>
      <main className={styles.main}>{children}</main>
    </div>
  );
}
