"use client";

import controls from "@/components/controls.module.css";
import type { UnusedSetting } from "@/lib/api";

import { forgetSetting } from "./actions";
import styles from "./settings.module.css";
import { useSave } from "./use-save";

/** Settings this deployment saved that can't be used now (their group or model is gone), with why, to forget. */
export function Unused({ settings }: { settings: UnusedSetting[] }) {
  const { pending, error, save } = useSave();
  if (!settings.length) return null;
  return (
    <div className={styles.unused} role="alert">
      <p>Some of what was set here can&apos;t be used now, and the list&apos;s is used instead:</p>
      <ul>
        {settings.map((each) => (
          <li key={`${each.kind}:${each.name}`}>
            <strong>{each.name}</strong>: {each.reason}{" "}
            <button
              type="button"
              className={controls.secondary}
              disabled={pending}
              onClick={() => save(() => forgetSetting(each.kind, each.name))}
            >
              Forget it
            </button>
          </li>
        ))}
      </ul>
      {error && <p className={styles.error}>{error}</p>}
    </div>
  );
}
