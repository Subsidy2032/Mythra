"use client";

import { createContext, useContext, type ReactNode } from "react";

import type { Demo } from "@/lib/api";

const DemoContext = createContext<Demo | null>(null);

/** What a guest may use when this is a public demo (GET /deployment), for everything on the logged-in pages. */
export function DemoProvider({ demo, children }: { demo: Demo | null; children: ReactNode }) {
  return <DemoContext.Provider value={demo}>{children}</DemoContext.Provider>;
}

/** What a guest may use when this is a public demo; null otherwise. */
export function useDemo(): Demo | null {
  return useContext(DemoContext);
}
