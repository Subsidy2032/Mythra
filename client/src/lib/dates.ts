/**
 * Times from the API, said in a time zone that's always given: without one, the server would say them by its own clock
 * and the browser by the viewer's, and React refuses a page whose first render differs from what the server sent. In
 * components, useTimeZone gives it.
 */

/** The day, such as "Jan 2, 2027". */
export function formatDay(at: string, timeZone: string): string {
  return new Intl.DateTimeFormat("en", { dateStyle: "medium", timeZone }).format(new Date(at));
}

/** The day and the time, such as "Jan 2, 2027, 5:51 PM". */
export function formatMoment(at: string, timeZone: string): string {
  return new Intl.DateTimeFormat("en", { dateStyle: "medium", timeStyle: "short", timeZone }).format(new Date(at));
}
