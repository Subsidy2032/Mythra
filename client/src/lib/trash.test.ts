import { expect, it } from "vitest";

import { keptFor } from "./trash";

it.each([
  ["2027-01-30T12:00:00Z", "Kept for 30 more days"],
  // Rounded down, so it's never said to be there on a day it's gone.
  ["2027-01-30T11:59:59Z", "Kept for 29 more days"],
  ["2027-01-02T12:00:00Z", "Kept for 2 more days"],
  ["2027-01-02T11:59:59Z", "Kept for 1 more day"],
  ["2027-01-01T11:59:59Z", "Kept for less than a day"],
  // Its time is up, and no worker has been by yet.
  ["2026-12-31T11:00:00Z", "Kept for less than a day"],
  // The same moment, as the API writes it with another offset.
  ["2027-01-02T14:00:00+02:00", "Kept for 2 more days"],
])("a scene in the trash until %s: %s", (until, says) => {
  expect(keptFor(until, Date.parse("2026-12-31T12:00:00Z"))).toBe(says);
});
