"use client";

import { useEffect } from "react";

/**
 * Has the browser ask before the page is left (reloaded, closed, or another address opened) while the form has
 * unsaved changes. Moving within the app isn't seen by the browser; a form's own links out ask themselves (LeaveLink).
 * The listener is only there while something is unsaved, so an untouched form's page can still be kept for Back.
 */
export function useLeaveWarning(unsaved: boolean) {
  useEffect(() => {
    if (!unsaved) return;
    const ask = (event: BeforeUnloadEvent) => event.preventDefault();
    window.addEventListener("beforeunload", ask);
    return () => window.removeEventListener("beforeunload", ask);
  }, [unsaved]);
}
