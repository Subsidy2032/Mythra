import { beforeEach, expect, it, vi } from "vitest";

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

/** Asks the route about the jobs, as the browser does. */
const ask = (seen: string) =>
  GET(new Request(`http://client.test/live/night-signal?seen=${seen}`), {
    params: Promise.resolve({ project: "night-signal" }),
  } as Parameters<typeof GET>[1]);

it("says which jobs haven't finished, and how the others asked about ended", async () => {
  const response = await ask("4,5");
  expect(response.status).toBe(200);
  expect(await response.json()).toEqual({ active: [RUNNING], finished: [FAILED], unanswered: [] });
  expect(listJobs).toHaveBeenCalledWith("t1", "night-signal", ["queued", "running"]);
  expect(vi.mocked(getJob).mock.calls).toEqual([["t1", 5]]);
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
  expect(vi.mocked(getJob).mock.calls).toEqual([["t1", 5], ["t1", 6], ["t1", 6]]);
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

it("needs a session", async () => {
  jar.clear();
  expect((await ask("5")).status).toBe(401);
  expect(listJobs).not.toHaveBeenCalled();
});
