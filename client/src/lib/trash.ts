const DAY = 24 * 60 * 60 * 1000;

/**
 * How long a scene or a project in the trash is still kept, from the time it's deleted for good (until, as the API gives it), in
 * whole days left, rounded down: a date would be another one in another time zone, and it goes partway through
 * that one. now: when it's asked.
 */
export function keptFor(until: string, now: number): string {
  const days = Math.floor((Date.parse(until) - now) / DAY);
  if (days < 1) return "Kept for less than a day";
  return `Kept for ${days} more day${days === 1 ? "" : "s"}`;
}
