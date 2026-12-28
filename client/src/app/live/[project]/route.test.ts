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

/** What the API says of each job asked about by its ID: the job, or the error it answers with. */
let answers: Record<number, Job | ApiError>;

beforeEach(() => {
  jar.clear();
  jar.set(SESSION_COOKIE, "t1");
  answers = { 5: FAILED };
  vi.mocked(listJobs).mockReset().mockResolvedValue([RUNNING]);
  vi.mocked(getJob).mockReset().mockImplementation(async (_token, id) => {
    const answer = answers[id];
    if (answer instanceof ApiError) throw answer;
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
  expect(await response.json()).toEqual({ active: [RUNNING], finished: [FAILED] });
  expect(listJobs).toHaveBeenCalledWith("t1", "night-signal", ["queued", "running"]);
  expect(vi.mocked(getJob).mock.calls).toEqual([["t1", 5]]);
});

it("leaves out a job that's gone, and another project's", async () => {
  answers[6] = new ApiError(404, "No job 6");
  answers[7] = apiJob({ id: 7, project_id: "other", status: "failed" });
  const response = await ask("5,6,7");
  expect(response.status).toBe(200);
  expect(await response.json()).toEqual({ active: [RUNNING], finished: [FAILED] });
});

it("isn't OK when the API can't say how one ended, so the browser asks again", async () => {
  answers[6] = new ApiError(500, "Internal Server Error");
  expect((await ask("5,6")).status).toBe(500);
});

it("needs a session", async () => {
  jar.clear();
  expect((await ask("5")).status).toBe(401);
  expect(listJobs).not.toHaveBeenCalled();
});
