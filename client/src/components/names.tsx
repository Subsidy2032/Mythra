"use client";

import { createContext, useContext, useEffect, useSyncExternalStore, type ReactNode } from "react";

import type { Names } from "@/lib/api";
import { DEFAULT_NAMES } from "@/lib/workflow";

const NamesContext = createContext<Names>(DEFAULT_NAMES);

// The names of the project the page shows, for the app bar, which is outside the page: null on other pages.
let shown: Names | null = null;
const listeners = new Set<() => void>();

function show(names: Names | null) {
  shown = names;
  listeners.forEach((listener) => listener());
}

/**
 * What the project's workflow calls a project and a scene ("film" and "scene", "series" and "clip"), for everything
 * under it (useNames), and for the app bar while the page is shown.
 */
export function NamesProvider({ names, children }: { names: Names; children: ReactNode }) {
  useEffect(() => {
    show(names);
    return () => show(null);
  }, [names]);
  return <NamesContext.Provider value={names}>{children}</NamesContext.Provider>;
}

/** What the project's workflow calls a project and a scene. */
export function useNames(): Names {
  return useContext(NamesContext);
}

/** The names of the project the page shows, or null on a page without one. */
export function useShownNames(): Names | null {
  return useSyncExternalStore(
    (listener) => {
      listeners.add(listener);
      return () => listeners.delete(listener);
    },
    () => shown,
    () => null,
  );
}
