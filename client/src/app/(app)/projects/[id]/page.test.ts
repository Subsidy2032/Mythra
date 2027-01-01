import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { SESSION_COOKIE } from "@/lib/session-cookie";
import { jar, NotFound } from "@/test/next";

import EditProjectPage from "./edit/page";
import SetPage from "./locations/[location]/set/page";
import ProjectPage from "./page";
import ScenePage from "./scenes/[n]/page";
import ScriptPage from "./scenes/[n]/script/page";
import StagingPage from "./scenes/[n]/staging/page";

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
const lighthouse = { params: Promise.resolve({ id: "night-signal", location: "lighthouse" }), searchParams };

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
    { page: "the cameras'", load: () => StagingPage(scene), output: `${PROJECT}/scenes/1/staging/parts` },
    { page: "a set's", load: () => SetPage(lighthouse), output: `${PROJECT}/locations/lighthouse/set/parts` },
    { page: "the edit form's", load: () => EditProjectPage(project), output: PROJECT },
  ])("reads the jobs before what it shows beside them: $page", async ({ load, output }) => {
    await expect(load()).rejects.toThrow(NOT_HERE);
    expect(asked.slice(0, 3)).toEqual(["/auth/me", JOBS, ANSWERED]);
    expect(asked).toContain(output);
  });
});

// The scene's costs say which model makes each output, so finding out whether every step's can run here, which can wait
// for a server of one's own, holds the page up no more.
it("doesn't read the project's models for a scene's page", async () => {
  await expect(ScenePage(scene)).rejects.toThrow(NOT_HERE);
  expect(asked).not.toContain(`${PROJECT}/models`);
});

// What there is to draw says which take it's of, and the staging, or the set, doesn't: one saved between the two reads has
// to come under the number of the take before, which the API refuses to save over.
it.each([
  { of: "a staging", load: () => StagingPage(scene), record: `${PROJECT}/scenes/1/staging`, beside: `${PROJECT}/scenes/1/costs` },
  { of: "a set", load: () => SetPage(lighthouse), record: `${PROJECT}/locations/lighthouse/set`, beside: `${PROJECT}/workflow` },
])("reads $of after what there is to draw of it", async ({ load, record, beside }) => {
  const paths: string[] = [];
  let draw = () => {};
  vi.stubGlobal("fetch", vi.fn((url: string) => {
    const path = url.replace("http://api.test", "");
    paths.push(path);
    if (path === "/auth/me") return Promise.resolve(answer(200, USER));
    if (path === JOBS) return Promise.resolve(answer(200, []));
    if (path !== `${record}/parts`) return new Promise(() => {});
    return new Promise((resolve) => (draw = () => resolve(answer(200, { take: 1 }))));
  }));
  void load();
  await vi.waitFor(() => expect(paths).toContain(beside));
  expect(paths).toContain(`${record}/parts`);
  expect(paths).not.toContain(record);
  draw();
  await vi.waitFor(() => expect(paths).toContain(record));
});

// A shot's place is the script's to say, so the script comes first; a shot where the scene isn't staged opens the staging
// there is.
it.each([
  { at: "the place the scene is staged at", shot: "shot_02", reads: ["?location=inn"] },
  { at: "a place it isn't staged at", shot: "shot_03", reads: ["?location=pier", ""] },
  { at: "no place", shot: "shot_01", reads: [""] },
])("reads the staging of a shot's place: $at", async ({ shot, reads }) => {
  const paths: string[] = [];
  let say = () => {};
  const shots = [{ id: "shot_01", location: null }, { id: "shot_02", location: "inn" }, { id: "shot_03", location: "pier" }];
  vi.stubGlobal("fetch", vi.fn((url: string) => {
    const path = url.replace("http://api.test", "");
    paths.push(path);
    if (path === "/auth/me") return Promise.resolve(answer(200, USER));
    if (path === JOBS) return Promise.resolve(answer(200, []));
    if (path.endsWith("/script")) return new Promise((resolve) => (say = () => resolve(answer(200, { shots }))));
    if (path.includes("/staging/parts")) return Promise.resolve(answer(path.endsWith("pier") ? 400 : 200, { take: 1 }));
    return path.endsWith("?location=pier") ? Promise.resolve(answer(400, {})) : new Promise(() => {});
  }));
  void StagingPage({ ...scene, searchParams: Promise.resolve({ shot }) });
  await vi.waitFor(() => expect(paths).toContain(`${PROJECT}/scenes/1/costs`));
  expect(paths.filter((path) => path.includes("/staging"))).toEqual([]);
  say();
  await vi.waitFor(() => expect(paths).toContain(`${PROJECT}/scenes/1/staging${reads.at(-1)}`));
  expect(paths.filter((path) => path.includes("/staging/parts"))).toEqual(reads.map((each) => `${PROJECT}/scenes/1/staging/parts${each}`));
});

// Of several stagings the API says to choose one, which the page does by the script's order.
it("reads the first place's staging when the scene has several and no shot is asked for", async () => {
  const paths: string[] = [];
  const shots = [{ id: "shot_01", location: "pier" }, { id: "shot_02", location: "inn" }, { id: "shot_03", location: "bar" }];
  vi.stubGlobal("fetch", vi.fn((url: string) => {
    const path = url.replace("http://api.test", "");
    paths.push(path);
    if (path === "/auth/me") return Promise.resolve(answer(200, USER));
    if (path === JOBS) return Promise.resolve(answer(200, []));
    if (path.endsWith("/script")) return Promise.resolve(answer(200, { shots }));
    // The scene isn't staged at the pier.
    const staged = path.endsWith("?location=inn") || path.endsWith("?location=bar");
    if (path.includes("/staging")) return Promise.resolve(answer(staged ? 200 : 400, { take: 1 }));
    return new Promise(() => {});
  }));
  void StagingPage(scene);
  await vi.waitFor(() => expect(paths).toContain(`${PROJECT}/scenes/1/staging?location=inn`));
  expect(paths.filter((path) => path.includes("/staging/parts")).map((path) => path.split("/parts")[1])).toEqual([
    "", "?location=pier", "?location=inn",
  ]);
});

/** What the API answers a request it refuses with, here of a scene's number no scene can have. */
const REFUSED = {
  detail: [{ loc: ["path", "scene"], msg: "Input should be less than or equal to 2147483647" }],
  ref: "r1",
  outdated: false,
};

/**
 * An API that answers the reads a test names with the status it gives them (status), and nothing else beside the jobs:
 * the user is alice and no job is left, unless the test says otherwise, and every other read is never answered, so only
 * the reads it names decide what the page does.
 */
const apiThat =
  (status: (path: string) => number | undefined) =>
  (url: string): Promise<Response> => {
    const path = url.replace("http://api.test", "");
    const named = status(path);
    if (named !== undefined) return Promise.resolve(answer(named, named === 422 ? REFUSED : { detail: NOT_HERE }));
    if (path === "/auth/me") return Promise.resolve(answer(200, USER));
    if (path === JOBS) return Promise.resolve(answer(200, []));
    return new Promise(() => {});
  };

// A staging is read only once what there is to draw of it is, which is told here that there's none (409).
const answering = (status: (path: string) => number | undefined) =>
  vi.stubGlobal("fetch", vi.fn(apiThat((path) => status(path) ?? (path.endsWith("/staging/parts") ? 409 : undefined))));

// One past the largest number a scene can have, which only the API knows: it refuses the number (422) rather than
// looks for the scene, in every read that names it.
const PAST = `${PROJECT}/scenes/2147483648`;
const past = { params: Promise.resolve({ id: "night-signal", n: "2147483648" }), searchParams };

describe("a scene's address with a number no scene can have", () => {
  it.each([
    { page: "the scene's", load: () => ScenePage(past), read: PAST },
    { page: "the scene's", load: () => ScenePage(past), read: `${PAST}/status` },
    { page: "the scene's", load: () => ScenePage(past), read: `${PAST}/script` },
    { page: "the scene's", load: () => ScenePage(past), read: `${PAST}/length` },
    { page: "the scene's", load: () => ScenePage(past), read: `${PAST}/costs` },
    { page: "the script editor's", load: () => ScriptPage(past), read: `${PAST}/script` },
    { page: "the script editor's", load: () => ScriptPage(past), read: `${PAST}/slots/script` },
    { page: "the cameras'", load: () => StagingPage(past), read: `${PAST}/script` },
    { page: "the cameras'", load: () => StagingPage(past), read: `${PAST}/costs` },
    { page: "the cameras'", load: () => StagingPage(past), read: `${PAST}/staging` },
    { page: "the cameras'", load: () => StagingPage(past), read: `${PAST}/staging/parts` },
  ])("isn't found, whichever read of the scene is refused: $page, $read", async ({ load, read }) => {
    answering((path) => (path === read ? 422 : undefined));
    await expect(load()).rejects.toBeInstanceOf(NotFound);
  });

  // As the API does it. A read of the scene that didn't end with the others would be thrown on as it is.
  it.each([
    { page: "the scene's", load: () => ScenePage(past) },
    { page: "the script editor's", load: () => ScriptPage(past) },
    { page: "the cameras'", load: () => StagingPage(past) },
  ])("isn't found when every read of the scene is refused at once: $page", async ({ load }) => {
    answering((path) => (path.startsWith(PAST) ? 422 : undefined));
    await expect(load()).rejects.toBeInstanceOf(NotFound);
  });
});

// Those reads send something of the page's own (the jobs' statuses, the models' type), so a refusal is about that.
describe("a read the API refuses for anything but the scene's number", () => {
  it.each([
    { page: "the project's", load: () => ProjectPage(project), read: JOBS },
    { page: "the scene's", load: () => ScenePage(scene), read: JOBS },
    { page: "the script editor's", load: () => ScriptPage(scene), read: JOBS },
    { page: "the script editor's", load: () => ScriptPage(scene), read: "/models?type=video" },
    { page: "the cameras'", load: () => StagingPage(scene), read: JOBS },
  ])("stays an error: $page, $read", async ({ load, read }) => {
    answering((path) => (path === read ? 422 : undefined));
    await expect(load()).rejects.toMatchObject({ status: 422 });
  });
});

describe("a project or a scene the API doesn't have", () => {
  it.each([
    { page: "the project's", load: () => ProjectPage(project), read: JOBS },
    { page: "the project's", load: () => ProjectPage(project), read: PROJECT },
    { page: "the scene's", load: () => ScenePage(scene), read: `${PROJECT}/scenes/1/status` },
    { page: "the script editor's", load: () => ScriptPage(scene), read: `${PROJECT}/scenes/1/script` },
    { page: "the cameras'", load: () => StagingPage(scene), read: `${PROJECT}/scenes/1/script` },
    { page: "the cameras'", load: () => StagingPage(scene), read: `${PROJECT}/scenes/1/costs` },
    { page: "the cameras'", load: () => StagingPage(scene), read: `${PROJECT}/scenes/1/staging` },
    { page: "the cameras'", load: () => StagingPage(scene), read: `${PROJECT}/scenes/1/staging/parts` },
  ])("isn't found: $page, $read", async ({ load, read }) => {
    answering((path) => (path === read ? 404 : undefined));
    await expect(load()).rejects.toBeInstanceOf(NotFound);
  });
});
