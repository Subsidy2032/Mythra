import { beforeEach, expect, it, vi } from "vitest";

import { ApiError, cancelJob } from "@/lib/api";
import { SESSION_COOKIE } from "@/lib/session-cookie";
import { apiJob } from "@/test/models";
import { jar } from "@/test/next";

import { POST } from "./route";

vi.mock("next/headers", async () => (await import("@/test/next")).headersMock);
vi.mock("@/lib/api", async (importOriginal) => {
  const { ApiError } = await importOriginal<typeof import("@/lib/api")>();
  return { ApiError, cancelJob: vi.fn() };
});

beforeEach(() => {
  jar.clear();
  jar.set(SESSION_COOKIE, "t1");
  vi.mocked(cancelJob).mockReset().mockImplementation(async (_token, id) => apiJob({ id }));
});

/** Asks the route to stop the jobs, as one of Mythra's pages does. from: where the browser says it's asked. */
const stop = (jobs: number[] | string, from: string | null = "same-origin") =>
  POST(
    new Request(`http://client.test/live/night-signal/stop?jobs=${jobs}`, {
      method: "POST",
      headers: from === null ? {} : { "Sec-Fetch-Site": from },
    }),
  );

/** What the page is told once every job was asked. */
async function answerTo(jobs: number[]) {
  const response = await stop(jobs);
  expect(response.status).toBe(200);
  return response.json();
}

it.each(["cross-site", "same-site", "none", null])("asks nothing for what isn't one of Mythra's own pages: %s", async (from) => {
  // Not a 403, which the page takes for a password that has to be changed.
  expect((await stop([5], from)).status).toBe(400);
  expect(cancelJob).not.toHaveBeenCalled();
});

it("needs a session", async () => {
  jar.clear();
  expect((await stop([5])).status).toBe(401);
  expect(cancelJob).not.toHaveBeenCalled();
});

it("leaves out what isn't a job's number", async () => {
  expect((await stop("5,x,0,-1,1.5,../7")).status).toBe(200);
  expect(vi.mocked(cancelJob).mock.calls).toEqual([["t1", 5]]);
});

it("stops jobs, passing over those that finished meanwhile or are gone", async () => {
  vi.mocked(cancelJob).mockImplementation(async (_token, id) => {
    if (id === 1) throw new ApiError(409, "Job 1 already finished (succeeded)");
    if (id === 2) throw new ApiError(404, "No job 2");
    return apiJob({ id });
  });
  expect(await answerTo([1, 2, 3])).toEqual({ error: null });
  expect(vi.mocked(cancelJob).mock.calls).toEqual([
    ["t1", 1],
    ["t1", 2],
    ["t1", 3],
  ]);
});

it("asks every job to stop whatever the others answer, then says how many the API failed to answer for", async () => {
  const down = new ApiError(500, "Internal Server Error");
  vi.mocked(cancelJob).mockImplementation(async (_token, id) => {
    if (id === 2) throw down;
    return apiJob({ id });
  });
  expect(await answerTo([1, 2, 3])).toEqual({ error: "1 of 3 jobs couldn't be asked to stop. Try again in a moment." });
  expect(vi.mocked(cancelJob).mock.calls).toEqual([
    ["t1", 1],
    ["t1", 2],
    ["t1", 3],
  ]);
  vi.mocked(cancelJob).mockClear();
  vi.mocked(cancelJob).mockRejectedValue(new ApiError(401, "Not logged in"));
  expect((await stop([1, 2, 3])).status).toBe(401);
  expect(cancelJob).toHaveBeenCalledTimes(3);
});

const MANY_JOBS = Array.from({ length: 45 }, (_, at) => at + 1);

it("asks at most twenty jobs at a time", async () => {
  let beingAsked = 0;
  let mostAtOnce = 0;
  vi.mocked(cancelJob).mockImplementation(async (_token, id) => {
    mostAtOnce = Math.max(mostAtOnce, ++beingAsked);
    // It answers a few turns later, by when every job asked along with it has been asked.
    for (let turn = 0; turn < 3; turn++) await Promise.resolve();
    beingAsked--;
    return apiJob({ id });
  });
  expect(await answerTo(MANY_JOBS)).toEqual({ error: null });
  expect(vi.mocked(cancelJob).mock.calls).toEqual(MANY_JOBS.map((id) => ["t1", id]));
  expect(mostAtOnce).toBe(20);
});

it("goes on asking the jobs after twenty when one of the first failed otherwise, and tells it at the end", async () => {
  const down = new ApiError(500, "Internal Server Error");
  vi.mocked(cancelJob).mockImplementation(async (_token, id) => {
    if (id === 3) throw down;
    return apiJob({ id });
  });
  expect(await answerTo(MANY_JOBS)).toEqual({
    error: "1 of 45 jobs couldn't be asked to stop. Try again in a moment.",
  });
  expect(cancelJob).toHaveBeenCalledTimes(45);

  // A session that ends further on ends the asking after its own twenty, and is what's acted on.
  vi.mocked(cancelJob).mockReset();
  vi.mocked(cancelJob).mockImplementation(async (_token, id) => {
    if (id === 3) throw down;
    if (id === 25) throw new ApiError(401, "Not logged in");
    return apiJob({ id });
  });
  expect((await stop(MANY_JOBS)).status).toBe(401);
  expect(cancelJob).toHaveBeenCalledTimes(40);
});

it("stops asking when the session has ended", async () => {
  vi.mocked(cancelJob).mockRejectedValue(new ApiError(401, "Not logged in"));
  expect((await stop(MANY_JOBS)).status).toBe(401);
  expect(cancelJob).toHaveBeenCalledTimes(20);

  // The session's end is acted on though another job, earlier in the list, failed otherwise.
  vi.mocked(cancelJob).mockReset();
  vi.mocked(cancelJob).mockImplementation(async (_token, id) => {
    if (id === 3) throw new ApiError(500, "Internal Server Error");
    if (id === 5) throw new ApiError(401, "Not logged in");
    return apiJob({ id });
  });
  expect((await stop(MANY_JOBS)).status).toBe(401);
  expect(cancelJob).toHaveBeenCalledTimes(20);

  // A password that has to be changed first is refused for every job as well.
  vi.mocked(cancelJob).mockReset();
  vi.mocked(cancelJob).mockRejectedValue(new ApiError(403, "alice has to change their password first"));
  expect((await stop(MANY_JOBS)).status).toBe(403);
  expect(cancelJob).toHaveBeenCalledTimes(20);
});

it("tells the first thing that went wrong, in the jobs' order, once all were asked", async () => {
  const everyJobAsked = [
    ["t1", 1],
    ["t1", 2],
    ["t1", 3],
  ];
  const stale = new ApiError(422, "Unprocessable Content", { ref: "ab12cd" });
  // The later a job is in the list, the sooner it answers.
  const answerAfter = async (id: number) => {
    for (let turn = id; turn < 3; turn++) await Promise.resolve();
  };
  vi.mocked(cancelJob).mockImplementation(async (_token, id) => {
    await answerAfter(id);
    if (id === 2) throw stale;
    if (id === 3) throw new ApiError(400, "Job 3 can't be stopped");
    return apiJob({ id });
  });
  expect(await answerTo([1, 2, 3])).toEqual({
    error: "Mythra couldn't take what this page sent (ref ab12cd). This is a problem in Mythra, not in what you entered.",
  });
  expect(vi.mocked(cancelJob).mock.calls).toEqual(everyJobAsked);

  // A failure that isn't the API's answer is counted, not thrown.
  vi.mocked(cancelJob).mockClear();
  vi.mocked(cancelJob).mockImplementation(async (_token, id) => {
    await answerAfter(id);
    if (id === 2) throw new TypeError("fetch failed");
    return apiJob({ id });
  });
  expect(await answerTo([1, 2, 3])).toEqual({ error: "1 of 3 jobs couldn't be asked to stop. Try again in a moment." });
  expect(vi.mocked(cancelJob).mock.calls).toEqual(everyJobAsked);
});

it.each([
  ["some of them", [1, 2, 3, 4, 5], [2, 4], "2 of 5 jobs couldn't be asked to stop. Try again in a moment."],
  ["all of them", [1, 2, 3], [1, 2, 3], "The jobs couldn't be asked to stop. Try again in a moment."],
  ["the only one", [7], [7], "The job couldn't be asked to stop. Try again in a moment."],
  // A gateway's 502, which names no kind of failure, and an answer no action expects are counted as well.
  ["all, however it failed", [1, 2, 3, 4], [1, 2, 3, 4], "The jobs couldn't be asked to stop. Try again in a moment."],
])("says how many jobs the API failed to answer for, in the client's words: %s", async (_of, jobs, failing, told) => {
  // What each failing job is answered with, in turn: none of it is for the person.
  const failures = [
    new ApiError(500, "Internal Server Error"),
    new TypeError("fetch failed"),
    new ApiError(502, "Bad Gateway"),
    new ApiError(405, "Method Not Allowed"),
  ];
  vi.mocked(cancelJob).mockImplementation(async (_token, id) => {
    if (failing.includes(id)) throw failures[failing.indexOf(id)];
    return apiJob({ id });
  });
  expect(await answerTo(jobs)).toEqual({ error: told });
  expect(vi.mocked(cancelJob).mock.calls).toEqual(jobs.map((id) => ["t1", id]));
});

it("tries every job though the API can't be reached", async () => {
  // Only a session the API refuses ends the asking.
  vi.mocked(cancelJob).mockRejectedValue(new TypeError("fetch failed"));
  expect(await answerTo(MANY_JOBS)).toEqual({ error: "The jobs couldn't be asked to stop. Try again in a moment." });
  expect(cancelJob).toHaveBeenCalledTimes(45);
});

it("tells what the API refused in words before how many it failed to answer for", async () => {
  vi.mocked(cancelJob).mockImplementation(async (_token, id) => {
    if (id === 1) throw new ApiError(500, "Internal Server Error");
    if (id === 2) throw new ApiError(400, "Job 2 can't be stopped");
    return apiJob({ id });
  });
  expect(await answerTo([1, 2, 3])).toEqual({ error: "Job 2 can't be stopped" });

  // Those with nothing to stop count among the jobs asked, not among those it failed to answer for.
  vi.mocked(cancelJob).mockImplementation(async (_token, id) => {
    if (id === 1) throw new ApiError(409, "Job 1 already finished (succeeded)");
    if (id === 2) throw new ApiError(404, "No job 2");
    throw new ApiError(500, "Internal Server Error");
  });
  expect(await answerTo([1, 2, 3])).toEqual({ error: "1 of 3 jobs couldn't be asked to stop. Try again in a moment." });
});
