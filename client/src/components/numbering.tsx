"use client";

import { createContext, useContext, useMemo, type ReactNode } from "react";

import type { Numbering } from "@/lib/api";
import { sceneLabels, type SceneLabels } from "@/lib/numbering";

const NumberingContext = createContext<{ numbering: Numbering; scene: number | null }>({ numbering: [], scene: null });

/**
 * How the project's scenes, shots and sound effects are numbered (src/lib/numbering.ts), for everything under it, with
 * the scene the page shows, if any, whose shots and effects useSceneLabels names.
 */
export function NumberingProvider({
  numbering,
  scene = null,
  children,
}: {
  numbering: Numbering;
  scene?: number | null;
  children: ReactNode;
}) {
  const value = useMemo(() => ({ numbering, scene }), [numbering, scene]);
  return <NumberingContext.Provider value={value}>{children}</NumberingContext.Provider>;
}

/** How the project's scenes, shots and sound effects are numbered. */
export function useNumbering(): Numbering {
  return useContext(NumberingContext).numbering;
}

/** What the shots and sound effects of the scene the page shows are called: "Shot 3", "Effect 2". */
export function useSceneLabels(): SceneLabels {
  const { numbering, scene } = useContext(NumberingContext);
  return useMemo(() => sceneLabels(numbering, scene ?? 0), [numbering, scene]);
}
