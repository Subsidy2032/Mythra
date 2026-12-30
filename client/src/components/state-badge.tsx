"use client";

import { createContext, useContext, type ReactNode } from "react";

import type { StateInfo } from "@/lib/api";
import { stateLabel, type CellState } from "@/lib/scene-board";

import styles from "./state-badge.module.css";

const StatesContext = createContext<StateInfo[] | undefined>(undefined);

/**
 * What the API calls each state an output can be in (GET /project-rules' states), for every badge under it: the pages
 * that show outputs give it with the rules they load. A badge outside one says a state by its name, as it does with
 * an API that gives none.
 */
export function StatesProvider({ states, children }: { states: StateInfo[]; children: ReactNode }) {
  return <StatesContext.Provider value={states}>{children}</StatesContext.Provider>;
}

/**
 * Where an output stands, as a colored dot and its word: done, failed, out of date, making… The word is the API's for
 * its own states, and the board's for those it works out (stateLabel in src/lib/scene-board.ts).
 */
export function StateBadge({ state, compact = false }: { state: CellState; compact?: boolean }) {
  const label = stateLabel(useContext(StatesContext), state);
  return (
    <span className={`${styles.badge} ${compact ? styles.compact : ""}`} data-state={state} title={label}>
      <span className={styles.dot} aria-hidden />
      <span className={compact ? styles.hidden : undefined}>{label}</span>
    </span>
  );
}
