"use client";

import { useContext, useEffect } from "react";

import { LostContext } from "./leave-link";

/**
 * Asks before the page is left while its form has unsaved changes. The browser asks when it's reloaded, closed, or
 * another address opened; it doesn't see moving within the app, for which the links out ask in a dialog (LeaveLink),
 * which is told here what leaving would lose. saving: a save is under way, which leaving doesn't stop. notSaved and
 * stillSaving: how the dialog says each. alsoLost: what else leaving loses.
 * The browser's listener is only there while something is unsaved, so an untouched form's page can still be kept for
 * Back.
 */
export function useLeaveWarning(
  unsaved: boolean,
  {
    saving,
    notSaved = "Your changes aren't saved",
    stillSaving = "Your changes are still being saved",
    alsoLost = "",
  }: { saving: boolean; notSaved?: string; stillSaving?: string; alsoLost?: string },
) {
  const tell = useContext(LostContext);
  const losing = saving
    ? `${stillSaving}. Leaving doesn't stop that, but you won't be told if it fails.`
    : `${notSaved}: leaving loses what's filled in here${alsoLost}.`;
  const lost = unsaved ? losing : null;
  useEffect(() => {
    if (!unsaved) return;
    const ask = (event: BeforeUnloadEvent) => event.preventDefault();
    window.addEventListener("beforeunload", ask);
    return () => window.removeEventListener("beforeunload", ask);
  }, [unsaved]);
  useEffect(() => {
    tell(lost);
    return () => tell(null);
  }, [tell, lost]);
}
