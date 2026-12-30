import { expect, it } from "vitest";

import { allStopping, alsoFollowing, dismissed, heard, opened, reloaded, toTell } from "@/lib/live-jobs";
import { apiJob } from "@/test/models";

const running = apiJob({ id: 5, status: "running" });
const failed = apiJob({ id: 5, status: "failed", error: "The speech model is down" });
const next = apiJob({ id: 6 });

it("follows a job the page was loaded again without until it's known how it ended", () => {
  const known = reloaded(opened([running]), []);
  expect([known.jobs, known.following, toTell(known)]).toEqual([[], [5], []]);

  const told = heard(known, [5], { active: [], finished: [failed] });
  // Nothing left to ask about, which stops the polling.
  expect([told.following, toTell(told)]).toEqual([[], [failed]]);
});

it("tells a failure once, also when a page loaded while the job ran comes after it", () => {
  const told = heard(opened([running]), [5], { active: [], finished: [failed] });
  const late = reloaded(told, [running]);
  expect([late.jobs, late.following]).toEqual([[running], [5]]);
  const again = heard(late, [5], { active: [], finished: [failed] });
  expect([again.jobs, again.following, toTell(again)]).toEqual([[], [], [failed]]);

  // Nor after it was dismissed.
  const read = reloaded(dismissed(again, 5), [running]);
  expect(toTell(heard(read, [5], { active: [], finished: [failed] }))).toEqual([]);
});

it("lets go of jobs that succeeded, were cancelled or are gone, telling nothing", () => {
  const jobs = [5, 6, 7].map((id) => apiJob({ id }));
  const finished = [apiJob({ id: 5, status: "succeeded" }), apiJob({ id: 6, status: "cancelled" })];
  const known = heard(opened(jobs), [5, 6, 7], { active: [], finished });
  expect([known.jobs, known.following, toTell(known)]).toEqual([[], [], []]);
});

it("goes on following a job queued while a check was under way, and those the check found", () => {
  const known = alsoFollowing(opened([running]), [6]);
  expect(known.following).toEqual([5, 6]);
  const other = apiJob({ id: 7 });
  const told = heard(known, [5], { active: [other], finished: [failed] });
  expect([told.jobs, told.following, toTell(told)]).toEqual([[other], [6, 7], [failed]]);
});

it("changes nothing when the jobs queued are followed already, so the next check isn't put off", () => {
  const known = opened([running, next]);
  expect(alsoFollowing(known, [6])).toBe(known);
  expect(alsoFollowing(known, [])).toBe(known);
});

it("has nothing left to stop only once every unfinished job was asked to", () => {
  const stopped = apiJob({ id: 5, status: "running", cancel_requested: true });
  expect(allStopping([stopped])).toBe(true);
  expect(allStopping([stopped, apiJob({ id: 7, status: "running", cancel_requested: true })])).toBe(true);
  // One started since can still be stopped, and so can one that waits.
  expect(allStopping([stopped, apiJob({ id: 6, status: "running" })])).toBe(false);
  expect(allStopping([stopped, next])).toBe(false);
  expect(allStopping([running])).toBe(false);
});
