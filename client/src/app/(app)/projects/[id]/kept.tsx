"use client";

import { createContext, useContext, useEffect, useState, type ReactNode } from "react";

import { sayLoaded, type Gone } from "@/lib/kept";

const GoneContext = createContext<Gone | null>(null);

/** Why what's changed on this page can't be saved any more, as the page was last loaded; null while it can. */
export const useGone = () => useContext(GoneContext);

/** What a page showed (children), still there after it was loaded again without any, and why it was (gone): see keeping. */
export function Kept({ gone = null, children }: { gone?: Gone | null; children?: ReactNode }) {
  const [kept, setKept] = useState(children);
  if (children && children !== kept) setKept(children);
  useEffect(() => {
    sayLoaded();
    // Opened meanwhile, in another tab, there's nothing to keep.
    if (!kept) window.location.reload();
  }, [kept, gone]);
  return <GoneContext value={gone}>{kept}</GoneContext>;
}
