const DAY = 24 * 60 * 60 * 1000;

/**
 * How long a scene in the trash is still kept, from the time it's deleted for good (until, as the API gives it), in
 * whole days left, rounded down: a date would be another one in another time zone, and the scene goes partway through
 * it. It goes by the clock (now), so a page works it out once, on the server, and the browser shows what that says.
 */
export function keptFor(until: string, now = Date.now()): string {
  const days = Math.floor((Date.parse(until) - now) / DAY);
  if (days < 1) return "Kept for less than a day";
  return `Kept for ${days} more day${days === 1 ? "" : "s"}`;
}
