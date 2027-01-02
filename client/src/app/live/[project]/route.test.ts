import { afterEach, beforeEach, expect, it, vi } from "vitest";

import { ApiError, getJob, listJobs, type Job } from "@/lib/api";
import { SESSION_COOKIE } from "@/lib/session-cookie";
import { apiJob } from "@/test/models";
import { jar } from "@/test/next";

import { GET } from "./route";

vi.mock("next/headers", async () => (await import("@/test/next")).headersMock);
vi.mock("@/lib/api", async (importOriginal) => {
  const { ApiError } = await importOriginal<typeof import("@/lib/api")>();
  return { ApiError, getJob: vi.fn(), listJobs: vi.fn() };
});

const RUNNING = apiJob({ id: 4, status: "running" });
const FAILED = apiJob({ id: 5, status: "failed", error: "The speech model is down" });

/** What the API says of each job asked about by its ID: the job, or the error it answers or fails with. */
let answers: Record<number, Job | Error>;

beforeEach(() => {
  jar.clear();
  jar.set(SESSION_COOKIE, "t1");
  answers = { 5: FAILED };
  vi.mocked(listJobs).mockReset().mockResolvedValue([RUNNING]);
  vi.mocked(getJob).mockReset().mockImplementation(async (_token, id) => {
    const answer = answers[id];
    if (answer instanceof Error) throw answer;
    return answer;
  });
});

afterEach(() => vi.restoreAllMocks());

/** Asks the route about the jobs, as the browser does. */
const ask = (seen: string) =>
  GET(new Request(`http://client.test/live/night-signal?seen=${seen}`), {
    params: Promise.resolve({ project: "night-signal" }),
  } as Parameters<typeof GET>[1]);

it("says which jobs haven't finished, and how the others asked about ended", async () => {
  const response = await ask("4,5");
  expect(response.status).toBe(200);
  expect(await response.json()).toEqual({ active: [RUNNING], finished: [FAILED], unanswered: [] });
  expect(listJobs).toHaveBeenCalledWith("t1", "night-signal", ["queued", "running"], expect.any(AbortSignal));
  expect(vi.mocked(getJob).mock.calls).toEqual([["t1", 5, expect.any(AbortSignal)]]);
});

it("leaves out a job that's gone, and another project's", async () => {
  answers[6] = new ApiError(404, "No job 6");
  answers[7] = apiJob({ id: 7, project_id: "other", status: "failed" });
  const response = await ask("5,6,7");
  expect(response.status).toBe(200);
  expect(await response.json()).toEqual({ active: [RUNNING], finished: [FAILED], unanswered: [] });
});

it("takes a number no job can have for no job", async () => {
  answers[6] = new ApiError(422, "Unprocessable Entity");
  const response = await ask("5,6");
  expect(response.status).toBe(200);
  expect(await response.json()).toEqual({ active: [RUNNING], finished: [FAILED], unanswered: [] });
});

it.each([
  ["answers 500", new ApiError(500, "Internal Server Error")],
  ["answers 502", new ApiError(502, "Bad Gateway")],
  ["can't be reached", new TypeError("fetch failed")],
  ["doesn't answer in time", new DOMException("The operation was aborted due to timeout", "TimeoutError")],
])("answers with what it knows when the API %s about one job, and names that one", async (_how, error) => {
  const done = apiJob({ id: 5, status: "succeeded" });
  answers = { 5: done, 6: error };
  const response = await ask("4,5,6");
  expect(response.status).toBe(200);
  expect(await response.json()).toEqual({ active: [RUNNING], finished: [done], unanswered: [6] });
});

it("says how it ended once the API can", async () => {
  answers[6] = new ApiError(500, "Internal Server Error");
  expect(await (await ask("4,5,6")).json()).toEqual({ active: [RUNNING], finished: [FAILED], unanswered: [6] });

  // The browser asks about it again, and the route about it afresh: it keeps nothing between checks.
  const failed = apiJob({ id: 6, status: "failed", error: "The image model is down" });
  answers[6] = failed;
  expect(await (await ask("4,6")).json()).toEqual({ active: [RUNNING], finished: [failed], unanswered: [] });
  const limit = expect.any(AbortSignal);
  expect(vi.mocked(getJob).mock.calls).toEqual([["t1", 5, limit], ["t1", 6, limit], ["t1", 6, limit]]);
});

it("gives the API one time limit for the whole check, and names the jobs it hasn't told of by then", async () => {
  // The check's limit, which the test ends itself: AbortSignal.timeout runs on the real clock.
  const limit = new AbortController();
  vi.spyOn(AbortSignal, "timeout").mockReturnValue(limit.signal);
  const done = apiJob({ id: 5, status: "succeeded" });
  // The API never answers about jobs 6 and 7: those calls end as fetch ends one, with the signal's reason.
  let asked!: () => void;
  const allAsked = new Promise<void>((resolve) => (asked = resolve));
  vi.mocked(getJob).mockImplementation((_token, id, signal) => {
    if (id === 5) return Promise.resolve(done);
    if (id === 7) asked();
    return new Promise<Job>((_resolve, reject) => signal!.addEventListener("abort", () => reject(signal!.reason)));
  });
  const response = ask("4,5,6,7");
  await allAsked;
  limit.abort(new DOMException("The operation was aborted due to timeout", "TimeoutError"));
  expect(await (await response).json()).toEqual({ active: [RUNNING], finished: [done], unanswered: [6, 7] });
  // Five seconds, for all of them.
  expect(vi.mocked(AbortSignal.timeout).mock.calls).toEqual([[5000]]);
  expect(vi.mocked(listJobs).mock.calls[0][3]).toBe(limit.signal);
  const limits = vi.mocked(getJob).mock.calls.map(([, , signal]) => signal);
  expect(limits).toHaveLength(3);
  for (const signal of limits) expect(signal).toBe(limit.signal);
});

it.each([401, 403])("is no answer when the session has ended (%i)", async (status) => {
  answers[6] = new ApiError(status, "Not allowed");
  expect((await ask("5,6")).status).toBe(status);
});

it.each([401, 403])("passes on that the API refuses the session when it lists the jobs (%i)", async (status) => {
  vi.mocked(listJobs).mockRejectedValue(new ApiError(status, "Not allowed"));
  expect((await ask("5")).status).toBe(status);
  expect(getJob).not.toHaveBeenCalled();
});

it("is no answer when the unfinished jobs can't be listed", async () => {
  vi.mocked(listJobs).mockRejectedValue(new ApiError(500, "Internal Server Error"));
  expect((await ask("5")).status).toBe(500);
  expect(getJob).not.toHaveBeenCalled();
});

it("says so, without an answer, when the unfinished jobs aren't listed in time", async () => {
  const limit = new AbortController();
  vi.spyOn(AbortSignal, "timeout").mockReturnValue(limit.signal);
  const late = new DOMException("The operation was aborted due to timeout", "TimeoutError");
  // The API never answers with the list: the call ends as fetch ends one, with the limit's reason.
  vi.mocked(listJobs).mockImplementation((_token, _project, _statuses, signal) => {
    queueMicrotask(() => limit.abort(late));
    return new Promise<Job[]>((_resolve, reject) => signal!.addEventListener("abort", () => reject(signal!.reason)));
  });
  // Not an OK answer, so the browser asks again, and not thrown, which Next would log with every check.
  expect((await ask("5")).status).toBe(504);
  expect(getJob).not.toHaveBeenCalled();
});

it("fails as before when the unfinished jobs can't be asked for at all", async () => {
  const unreachable = new TypeError("fetch failed");
  vi.mocked(listJobs).mockRejectedValue(unreachable);
  await expect(ask("5")).rejects.toBe(unreachable);
});

it("needs a session", async () => {
  jar.clear();
  expect((await ask("5")).status).toBe(401);
  expect(listJobs).not.toHaveBeenCalled();
});
