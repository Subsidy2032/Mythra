import { expect, it } from "vitest";

import {
  allStopping,
  alsoFollowing,
  anyEnded,
  asksAgain,
  canAskAgain,
  dismissed,
  heard,
  jobIds,
  opened,
  refusalOf,
  reloaded,
  toTell,
  turnedAway,
  type LiveJobs,
} from "@/lib/live-jobs";
import { apiJob } from "@/test/models";

const running = apiJob({ id: 5, status: "running" });
const failed = apiJob({ id: 5, status: "failed", error: "The speech model is down" });
const next = apiJob({ id: 6 });

it("follows a job the page was loaded again without until it's known how it ended", () => {
  const known = reloaded(opened([running]), []);
  expect([known.jobs, known.following, toTell(known)]).toEqual([[], [5], []]);

  const told = heard(known, [5], { active: [], finished: [failed], unanswered: [] });
  // Nothing left to ask about, which stops the polling.
  expect([told.following, toTell(told)]).toEqual([[], [failed]]);
});

it("tells a failure once, also when a page loaded while the job ran comes after it", () => {
  const told = heard(opened([running]), [5], { active: [], finished: [failed], unanswered: [] });
  const late = reloaded(told, [running]);
  expect([late.jobs, late.following]).toEqual([[running], [5]]);
  const again = heard(late, [5], { active: [], finished: [failed], unanswered: [] });
  expect([again.jobs, again.following, toTell(again)]).toEqual([[], [], [failed]]);

  // Nor after it was dismissed.
  const read = reloaded(dismissed(again, 5), [running]);
  expect(toTell(heard(read, [5], { active: [], finished: [failed], unanswered: [] }))).toEqual([]);
});

it("lets go of jobs that succeeded, were cancelled or are gone, telling nothing", () => {
  const jobs = [5, 6, 7].map((id) => apiJob({ id }));
  const finished = [apiJob({ id: 5, status: "succeeded" }), apiJob({ id: 6, status: "cancelled" })];
  const known = heard(opened(jobs), [5, 6, 7], { active: [], finished, unanswered: [] });
  expect([known.jobs, known.following, toTell(known)]).toEqual([[], [], []]);
});

it("goes on following a job the API couldn't tell of, telling nothing of it until it can", () => {
  const jobs = [4, 5, 6].map((id) => apiJob({ id, status: "running" }));
  const [first] = jobs;
  const done = apiJob({ id: 5, status: "succeeded" });
  const known = heard(opened(jobs), [4, 5, 6], { active: [first], finished: [done], unanswered: [6] });
  // The next check asks about it again, with the one that still runs.
  expect([known.jobs, known.following, toTell(known)]).toEqual([[first], [6, 4], []]);

  const down = apiJob({ id: 6, status: "failed", error: "The speech model is down" });
  const told = heard(known, [6, 4], { active: [first], finished: [down], unanswered: [] });
  expect([told.jobs, told.following, toTell(told)]).toEqual([[first], [4], [down]]);
});

it("takes a job for ended only once the API can tell of it", () => {
  expect(anyEnded([5, 6], { active: [running, next], finished: [], unanswered: [] })).toBe(false);
  // Nothing new while it can't, so the page isn't refreshed with every check.
  expect(anyEnded([5, 6], { active: [running], finished: [], unanswered: [6] })).toBe(false);
  expect(anyEnded([6], { active: [], finished: [], unanswered: [6] })).toBe(false);
  // Finished, or gone with its scene.
  expect(anyEnded([5, 6], { active: [next], finished: [failed], unanswered: [] })).toBe(true);
  expect(anyEnded([5, 6], { active: [running], finished: [], unanswered: [] })).toBe(true);
});

it("takes an answer that names no job it couldn't tell of, as an older route's doesn't, for none", () => {
  // While the client is being updated, a page can be newer than the route that answers it.
  const older = { active: [running], finished: [failed] } as LiveJobs;
  expect(anyEnded([5], older)).toBe(false);
  expect(anyEnded([5, 6], older)).toBe(true);
  const told = heard(opened([running, next]), [5, 6], older);
  expect([told.jobs, told.following, toTell(told)]).toEqual([[running], [5], [failed]]);
});

it("goes on following a job queued while a check was under way, and those the check found", () => {
  const known = alsoFollowing(opened([running]), [6]);
  expect(known.following).toEqual([5, 6]);
  const other = apiJob({ id: 7 });
  const told = heard(known, [5], { active: [other], finished: [failed], unanswered: [] });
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

it("can ask a job to stop again while it's unfinished and wasn't asked, if the last \"Stop\" was for it", () => {
  const stopped = apiJob({ id: 5, status: "running", cancel_requested: true });
  expect(canAskAgain([running, next], [5, 6])).toBe(true);
  // The one that was asked finishes what it's making; the other can still be asked.
  expect(canAskAgain([stopped, next], [5, 6])).toBe(true);
  expect(canAskAgain([stopped], [5, 6])).toBe(false);
  // Those it was for have finished, or left with their scene: one queued since isn't what it was about.
  expect(canAskAgain([apiJob({ id: 7 })], [5, 6])).toBe(false);
  expect(canAskAgain([], [5, 6])).toBe(false);
  expect(canAskAgain([next, apiJob({ id: 7 })], [5, 6])).toBe(true);
});

it("reads the jobs' numbers from an address, leaving out what can't be one", () => {
  expect([null, "", "4,5", "4,x,0"].map(jobIds)).toEqual([[], [], [4, 5], [4]]);
});

it("takes a refused session for where a page would send the person, and any other answer for nothing about it", () => {
  expect([refusalOf(401), refusalOf(403)]).toEqual(["/login", "/change-password"]);
  expect([200, 404, 409, 500, 502].map(refusalOf)).toEqual([null, null, null, null, null]);
});

it("asks again by itself with a session, and while refused only after a check that got no answer", () => {
  // With a session: whatever the check came to, but a refusal, or that the project isn't there.
  expect([null, 200, 409, 500].map((status) => asksAgain(null, status))).toEqual([true, true, true, true]);
  expect([401, 403, 404].map((status) => asksAgain(null, status))).toEqual([false, false, false]);
  // Refused: a request that failed, an answer that can't be read, or a server's failure says nothing of the session.
  expect([null, 200, 500, 502, 503, 504].map((status) => asksAgain("/login", status))).toEqual(Array(6).fill(true));
  expect(asksAgain("/change-password", 500)).toBe(true);
  // Refused again, or an answer that would come again: a project that isn't the person's any more.
  expect([401, 403, 404, 422].map((status) => asksAgain("/login", status))).toEqual([false, false, false, false]);
});

it("stops at a refused session, keeping what it followed, until a check is answered or the page loads again", () => {
  const known = opened([running]);
  expect(known.refusal).toBeNull();
  const away = turnedAway(known, "/login");
  expect([away.refusal, away.jobs, away.following]).toEqual(["/login", [running], [5]]);
  // Refused again, nothing is new, so nothing is drawn again.
  expect(turnedAway(away, "/login")).toBe(away);
  expect(turnedAway(away, "/change-password").refusal).toBe("/change-password");

  expect(heard(away, [5], { active: [running], finished: [], unanswered: [] }).refusal).toBeNull();
  expect(reloaded(away, [running]).refusal).toBeNull();
});
