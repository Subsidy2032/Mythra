import { expect, type APIRequestContext, type BrowserContext, type Locator, type Page } from "@playwright/test";

import { API_URL } from "./servers";

export const GENERATED = "generated-password";
export const ALICE_PASSWORD = "alice's own password";

// What a guest may use in a public demo, as GET /deployment gives it.
export const DEMO = { source_url: "https://example.com/mythra", guest_hours: 24, max_projects: 3, max_scenes: 5, max_project_mb: 200 };

/**
 * A fresh fake API: "mythra" still has a generated password, "alice" chose her own; with demo, a public demo's; with
 * rules, GET /project-rules answers with these values in place of its own; with free, takes of these models cost nothing;
 * with gaps, by step, the price of a take leaves this out.
 */
export async function resetApi(
  request: APIRequestContext,
  options: {
    failUploads?: boolean; demo?: typeof DEMO; rules?: Record<string, unknown>; free?: string[]; gaps?: Record<string, string>;
  } = {},
) {
  await request.post(`${API_URL}/__reset`, {
    data: {
      users: [
        { username: "mythra", password: GENERATED, must_change_password: true },
        { username: "alice", password: ALICE_PASSWORD, must_change_password: false },
      ],
      ...options,
    },
  });
}

/** What the client created in the fake API. */
export async function apiState(request: APIRequestContext) {
  return (await request.get(`${API_URL}/__state`)).json();
}

// Within the form: Next.js also has an (empty) alert, its route announcer.
export const formError = (page: Page) => page.locator("form").getByRole("alert").last();

export async function logIn(page: Page, username: string, password: string) {
  await page.goto("/login");
  await page.getByLabel("Username").fill(username);
  await page.getByLabel("Password").fill(password);
  await page.getByRole("button", { name: "Log in" }).click();
}

/** Ends the browser's session at the API, as when it expires or the password is changed elsewhere: its cookie stays. */
export async function endSession(context: BrowserContext, request: APIRequestContext) {
  const token = (await context.cookies()).find((cookie) => cookie.name === "mythra_session")!.value;
  const response = await request.post(`${API_URL}/auth/logout`, { headers: { Authorization: `Bearer ${token}` } });
  expect(response.ok(), "end the session").toBe(true);
}

type Body = Pick<NonNullable<Parameters<APIRequestContext["fetch"]>[1]>, "data" | "multipart">;

/** Calls the fake API as alice, to set up a project as if it had been made earlier. */
export async function asAlice(request: APIRequestContext) {
  const login = await request.post(`${API_URL}/auth/login`, { data: { username: "alice", password: ALICE_PASSWORD } });
  const headers = { Authorization: `Bearer ${(await login.json()).token}` };
  return async (method: "GET" | "POST" | "PUT" | "PATCH" | "DELETE", path: string, body: Body = {}) => {
    const response = await request.fetch(`${API_URL}${path}`, { method, headers, ...body });
    expect(response.ok(), `${method} ${path}`).toBe(true);
    return response.status() === 204 ? null : response.json();
  };
}

/**
 * Moves the fake API's jobs on: starts the first queued one, finishes the running one, or fails it at the output it's
 * making, for a reason (what that output then says; the job's error names the output before it).
 */
export async function moveJobs(request: APIRequestContext, how: "start" | "finish" | "fail", reason?: string) {
  const response = await request.post(`${API_URL}/__jobs/${how}`, reason ? { data: { reason } } : {});
  expect(response.ok(), `${how} a job`).toBe(true);
}

/** Night Signal, with Mara and the lighthouse; with scripted, a scene whose script is written. */
export async function project(request: APIRequestContext, { scripted = false } = {}) {
  const call = await asAlice(request);
  await call("POST", "/projects", { data: { title: "Night Signal", premise: "A keeper hears from a sunken ship.", aspect_ratio: "16:9" } });
  await call("POST", "/projects/night-signal/characters", { data: { name: "Mara", description: "A keeper" } });
  await call("POST", "/projects/night-signal/locations", { data: { name: "Lighthouse", description: "A white tower" } });
  if (scripted) {
    await call("POST", "/projects/night-signal/scenes", { data: { direction: "Mara hears the signal" } });
    await call("POST", "/projects/night-signal/scenes/1/jobs", { data: { step: "script" } });
    await moveJobs(request, "finish");
  }
  return call;
}

type Call = Awaited<ReturnType<typeof asAlice>>;

/** Makes Mara's and the lighthouse's reference images, a job each, as "Make the reference images" does. */
export async function makeReferences(call: Call, request: APIRequestContext) {
  for (const path of ["character/mara", "location/lighthouse"]) {
    await call("POST", `/projects/night-signal/assets/${path}/jobs`);
    await moveJobs(request, "finish");
  }
}

/**
 * Produces a scene (scene 1 unless said) whole, as a user does: a run makes what doesn't wait for reference images,
 * the images are made, and a second run makes the rest. Mara's lip sync finds her by her reference image.
 */
export async function produceScene(call: Call, request: APIRequestContext, scene = 1) {
  await call("POST", `/projects/night-signal/scenes/${scene}/jobs`, { data: { action: "run_all" } });
  await moveJobs(request, "finish");
  await makeReferences(call, request);
  await call("POST", `/projects/night-signal/scenes/${scene}/jobs`, { data: { action: "run_all" } });
  await moveJobs(request, "finish");
}

/** Night Signal staged in 3D, its scene produced whole: the lighthouse's set, the staging, and all that's made from it. */
export async function stagedScene(request: APIRequestContext) {
  const call = await project(request);
  await call("PUT", "/projects/night-signal/workflow", { data: { workflow: "film", choices: { staging: "three_d" } } });
  await call("POST", "/projects/night-signal/scenes", { data: { direction: "Mara hears the signal" } });
  await makeReferences(call, request);
  await call("POST", "/projects/night-signal/assets/location/lighthouse/jobs?step=set");
  await moveJobs(request, "finish");
  await call("POST", "/projects/night-signal/scenes/1/jobs", { data: { action: "run_all" } });
  await moveJobs(request, "finish");
  return call;
}

export async function openScene(page: Page) {
  await logIn(page, "alice", ALICE_PASSWORD);
  await expect(page).toHaveURL("/");
  await page.goto("/projects/night-signal/scenes/1");
}

/**
 * The question asked before outputs that cost something are made, by a step's ▶ (what: "voice") or by the header's
 * buttons ("the reference images").
 */
export const makeQuestion = (page: Page, what: string) =>
  page.getByRole("dialog", { name: `Make ${what}?`, exact: true });

/** Answers yes to it, once what asks it is pressed. */
export const agreeToMake = (page: Page, what: string) =>
  makeQuestion(page, what).getByRole("button", { name: /^Make/ }).click();

/**
 * Waits until it's put away, so that it can be asked again: the browser tells the page that it closed a frame later,
 * and what's pressed in between would go with it.
 */
export const questionGone = (page: Page, what: string) =>
  expect(page.locator("dialog", { hasText: `Make ${what}?` })).toHaveCount(0);

export const jobsBar = (page: Page) => page.getByRole("complementary", { name: "Jobs" });

/**
 * Whether leaving the page asks first (its beforeunload prompt), found by closing the page as closing its tab would;
 * a prompt is accepted. The page's heading is clicked first: a browser only asks on a page the user has used. Closing
 * the page, it's the last thing a test does.
 */
export async function asksBeforeLeaving(page: Page): Promise<boolean> {
  await page.getByRole("heading", { level: 1 }).first().click();
  let asked = false;
  page.on("dialog", (dialog) => {
    if (dialog.type() !== "beforeunload") return;
    asked = true;
    void dialog.accept();
  });
  const closed = page.waitForEvent("close");
  await page.close({ runBeforeUnload: true });
  await closed;
  return asked;
}

/**
 * Opens another page and comes Back, for what the browser puts back in a page's controls. Chromium does that on Back,
 * not on a reload, and before the page's load event, which goBack waits for. control: one of the page's; it's waited
 * for until React has taken it over (its props are on the element), so what it shows then is what it goes on showing.
 */
export async function leaveAndComeBack(page: Page, control: Locator, meanwhile?: () => Promise<unknown>) {
  const left = page.url();
  await page.goto("/");
  await meanwhile?.();
  await page.goBack();
  await expect(page).toHaveURL(left);
  await expect
    .poll(() => control.evaluate((element) => Object.keys(element).some((key) => key.startsWith("__reactProps$"))))
    .toBe(true);
}
