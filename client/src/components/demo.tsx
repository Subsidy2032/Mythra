"use client";

import { createContext, useContext, type ReactNode } from "react";

import type { Demo } from "@/lib/api";

const DemoContext = createContext<Demo | null>(null);
const GuestContext = createContext(false);

/**
 * What a guest may use when this is a public demo (GET /deployment), and whether the person is one (guest) rather than
 * someone with an account, for everything on the logged-in pages.
 */
export function DemoProvider({ demo, guest, children }: { demo: Demo | null; guest: boolean; children: ReactNode }) {
  return (
    <DemoContext.Provider value={demo}>
      <GuestContext.Provider value={guest}>{children}</GuestContext.Provider>
    </DemoContext.Provider>
  );
}

/** What a guest may use when this is a public demo; null otherwise. */
export function useDemo(): Demo | null {
  return useContext(DemoContext);
}

/** Whether the person is a demo's guest, who is deleted after a while with everything they made. */
export function useGuest(): boolean {
  return useContext(GuestContext);
}
