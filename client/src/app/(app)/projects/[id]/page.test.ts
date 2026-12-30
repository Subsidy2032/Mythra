import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { SESSION_COOKIE } from "@/lib/session-cookie";
import { jar } from "@/test/next";

import ProjectPage from "./page";
import ScenePage from "./scenes/[n]/page";
import ScriptPage from "./scenes/[n]/script/page";

vi.mock("next/headers", async () => (await import("@/test/next")).headersMock);
vi.mock("next/navigation", async () => (await import("@/test/next")).navigationMock);

const USER = { id: 1, username: "alice", must_change_password: false, expires_at: null };
const PROJECT = "/projects/night-signal";
const JOBS = `${PROJECT}/jobs?status=queued&status=running`;
const ANSWERED = "the jobs are answered";
const NOT_HERE = "Not in this test";

/** What the page asked the API for, in order, and when the API answered which jobs there are. */
const asked: string[] = [];

const answer = (status: number, body: unknown) => new Response(JSON.stringify(body), { status });

/** The API: no job is left, and what the page shows beside the jobs fails, since only when it's asked for matters. */
async function api(url: string): Promise<Response> {
  const path = url.replace("http://api.test", "");
  asked.push(path);
  if (path === "/auth/me") return answer(200, USER);
  if (path !== JOBS) return answer(500, { detail: NOT_HERE });
  // Whatever the page asks for beside the jobs, without waiting for them, is asked for by then.
  await new Promise((resolve) => setImmediate(resolve));
  asked.push(ANSWERED);
  return answer(200, []);
}

beforeEach(() => {
  asked.length = 0;
  jar.clear();
  jar.set(SESSION_COOKIE, "t1");
  vi.stubGlobal("fetch", vi.fn(api));
});

afterEach(() => {
  vi.unstubAllGlobals();
});

const searchParams = Promise.resolve({});
const project = { params: Promise.resolve({ id: "night-signal" }), searchParams };
const scene = { params: Promise.resolve({ id: "night-signal", n: "1" }), searchParams };

// Read beside the jobs, the outputs could be older than the end of the last job, with none left to refresh the page.
describe("a page that follows the project's jobs", () => {
  it.each([
    { page: "the project's", load: () => ProjectPage(project), output: `${PROJECT}/scenes` },
    { page: "the scene's", load: () => ScenePage(scene), output: `${PROJECT}/scenes/1/status` },
    { page: "the script editor's", load: () => ScriptPage(scene), output: `${PROJECT}/scenes/1/script` },
    {
      page: "the script editor's, for why its script failed",
      load: () => ScriptPage(scene),
      output: `${PROJECT}/scenes/1/slots/script`,
    },
  ])("reads the jobs before what it shows beside them: $page", async ({ load, output }) => {
    await expect(load()).rejects.toThrow(NOT_HERE);
    expect(asked.slice(0, 3)).toEqual(["/auth/me", JOBS, ANSWERED]);
    expect(asked).toContain(output);
  });
});
