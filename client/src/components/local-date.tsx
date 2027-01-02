"use client";

import { useSyncExternalStore } from "react";

import { formatDay } from "@/lib/dates";

// The browser's time zone doesn't change while a page is open, so there's nothing to listen for.
const never = () => () => {};

/**
 * The viewer's time zone, to say times by their clock. The server doesn't know it, so what it sends, and the page's
 * first render, which has to be the same, go by UTC; the viewer's takes over right after.
 */
export function useTimeZone(): string {
  return useSyncExternalStore(
    never,
    () => Intl.DateTimeFormat().resolvedOptions().timeZone,
    () => "UTC",
  );
}

/** The day something happened (an API time), by the viewer's clock. */
export function LocalDate({ at }: { at: string }) {
  return <>{formatDay(at, useTimeZone())}</>;
}
