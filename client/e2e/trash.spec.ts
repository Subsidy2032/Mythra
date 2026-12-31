import { expect, test, type APIRequestContext, type Page } from "@playwright/test";

import { ALICE_PASSWORD, apiState, asAlice, DEMO, logIn, moveJobs, openScene, project, resetApi } from "./helpers";
import { API_URL } from "./servers";

test.beforeEach(async ({ request }) => {
  await resetApi(request);
});

const card = (page: Page, name: RegExp) => page.getByRole("link", { name });
const trash = (page: Page) => page.getByRole("group").filter({ hasText: /^Trash/ });

async function openProject(page: Page) {
  await logIn(page, "alice", ALICE_PASSWORD);
  await expect(page).toHaveURL("/");
  await page.goto("/projects/night-signal");
}

test("a deleted scene goes to its project's trash, and is restored to its place with its script", async ({ page, request }) => {
  const call = await project(request, { scripted: true });
  await call("POST", "/projects/night-signal/scenes", { data: { direction: "The ship answers" } });
  await call("POST", "/projects/night-signal/scenes/1/jobs", { data: { step: "voice" } });
  await openScene(page);

  await page.getByRole("button", { name: "Delete" }).click();
  const asks = page.getByRole("dialog", { name: "Delete scene 1?" });
  await expect(asks).toContainText("It goes to the film's trash with its script, shots and every take made for it.");
  await expect(asks).toContainText("You can restore it from the film's page for 30 days; after that it's deleted for good.");
  await expect(asks).toContainText("What's queued in it is cancelled. The scenes after it move up one.");
  await asks.getByRole("button", { name: "Delete" }).click();

  await expect(page).toHaveURL("/projects/night-signal");
  await expect(card(page, /Scene 01/)).toContainText("The ship answers");
  await expect(card(page, /Scene 02/)).toHaveCount(0);
  await expect(page.getByRole("complementary", { name: "Jobs" })).toHaveCount(0);

  await page.getByText("Trash · 1 deleted scene").click();
  const deleted = trash(page).getByRole("listitem");
  await expect(deleted).toContainText("Mara hears the signal.");
  await expect(deleted).toContainText("2 shots");
  await expect(deleted).toContainText("Kept for 29 more days");
  await deleted.getByRole("button", { name: "Restore" }).click();

  await expect(card(page, /Scene 01/)).toContainText("Mara hears the signal.");
  await expect(card(page, /Scene 02/)).toContainText("The ship answers");
  await expect(trash(page)).toHaveCount(0);
  // Its button is gone with it, so the keyboard goes on from the scenes it's back among.
  await expect(page.getByRole("heading", { name: "Scenes", exact: true })).toBeFocused();
  await card(page, /Scene 01/).click();
  await expect(page.getByRole("heading", { name: "Mara hears the signal", level: 1 })).toBeVisible();
  // Nothing is made in it until someone asks again.
  expect((await apiState(request)).jobs.map((job: { status: string }) => job.status)).toEqual(["succeeded", "cancelled"]);
});

test("a scene in the trash is deleted for good once that's confirmed", async ({ page, request }) => {
  const call = await project(request, { scripted: true });
  await call("POST", "/projects/night-signal/scenes", { data: {} });
  await call("DELETE", "/projects/night-signal/scenes/1");
  await call("DELETE", "/projects/night-signal/scenes/2");
  await openProject(page);

  await page.getByText("Trash · 2 deleted scenes").click();
  // The last deleted first.
  const deleted = trash(page).getByRole("listitem");
  await expect(deleted.first()).toContainText("No script yet");
  await deleted.last().getByRole("button", { name: "Delete now…" }).click();
  const asks = page.getByRole("dialog", { name: "Delete this scene for good?" });
  await expect(asks).toContainText("including paid ones");
  await asks.getByRole("button", { name: "Keep" }).click();
  await expect(deleted).toHaveCount(2);

  await deleted.last().getByRole("button", { name: "Delete now…" }).click();
  await asks.getByRole("button", { name: "Delete for good" }).click();
  await expect(page.getByText("Trash · 1 deleted scene")).toBeVisible();
  await expect(deleted).toHaveCount(1);
  await expect(deleted).toContainText("No script yet");
  await expect(page.getByText("Trash · 1 deleted scene")).toBeFocused();
});

test("a page left open says how long a scene is still kept as its trash is opened", async ({ page, request }) => {
  const call = await project(request, { scripted: true });
  await call("DELETE", "/projects/night-signal/scenes/1");
  await openProject(page);
  await expect(page.getByText("Trash · 1 deleted scene")).toBeVisible();

  await page.clock.setFixedTime(Date.now() + 21 * 24 * 60 * 60 * 1000);
  await page.getByText("Trash · 1 deleted scene").click();
  await expect(trash(page).getByRole("listitem")).toContainText("Kept for 8 more days");
});

test("why a scene can't be restored stays on the page, once the trash has nothing left in it too", async ({ page, request }) => {
  const call = await project(request, { scripted: true });
  await call("DELETE", "/projects/night-signal/scenes/1");
  await openProject(page);
  await page.getByText("Trash · 1 deleted scene").click();
  await call("POST", "/projects/night-signal/trash/scenes/1/restore");

  await trash(page).getByRole("button", { name: "Restore" }).click();

  await expect(card(page, /Scene 01/)).toContainText("Mara hears the signal.");
  await expect(trash(page)).toHaveCount(0);
  await expect(page.getByText("That scene isn't in the trash")).toBeVisible();
});

test("a scene restored elsewhere says so, and the trash shows what's in it", async ({ page, request }) => {
  const call = await project(request, { scripted: true });
  await call("POST", "/projects/night-signal/scenes", { data: { direction: "The ship answers" } });
  for (const scene of [1, 2]) await call("DELETE", `/projects/night-signal/scenes/${scene}`);
  await openProject(page);
  await page.getByText("Trash · 2 deleted scenes").click();
  await call("POST", "/projects/night-signal/trash/scenes/1/restore");

  await trash(page).getByRole("listitem").last().getByRole("button", { name: "Restore" }).click();

  await expect(page.getByRole("alert").filter({ hasText: "isn't in the trash" })).toBeVisible();
  await expect(trash(page).getByRole("listitem")).toHaveText([/The ship answers/]);
  await expect(card(page, /Scene 01/)).toContainText("Mara hears the signal.");
});

test("the trash waits while a script is written", async ({ page, request }) => {
  const call = await project(request, { scripted: true });
  await call("POST", "/projects/night-signal/scenes", { data: { direction: "The ship answers" } });
  await call("DELETE", "/projects/night-signal/scenes/1");
  await call("POST", "/projects/night-signal/scenes/2/jobs", { data: { step: "script" } });
  await moveJobs(request, "start");
  await openProject(page);

  await page.getByText("Trash · 1 deleted scene").click();
  const restore = trash(page).getByRole("button", { name: "Restore" });
  await expect(restore).toBeDisabled();
  await expect(restore).toHaveAttribute("title", "Wait until the script being written is done");
  await expect(trash(page).getByRole("button", { name: "Delete now…" })).toBeDisabled();

  await moveJobs(request, "finish");
  await expect(restore).toBeEnabled();
});

test("a guest, whose projects go before the trash is emptied, is told no days", async ({ page, request }) => {
  await resetApi(request, { demo: DEMO });
  await project(request, { scripted: true });
  await page.goto("/login");
  await page.getByRole("button", { name: "Try the demo" }).click();
  await expect(page).toHaveURL("/");
  await page.goto("/projects/night-signal/scenes/1");

  await page.getByRole("button", { name: "Delete" }).click();
  const asks = page.getByRole("dialog", { name: "Delete scene 1?" });
  await expect(asks).toContainText("You can restore it from the film's page.");
  await expect(asks).not.toContainText("days");
  // The only scene, with nothing queued in it.
  await expect(asks).not.toContainText("queued");
  await expect(asks).not.toContainText("move up");
  await asks.getByRole("button", { name: "Delete" }).click();

  await page.getByText("Trash · 1 deleted scene").click();
  await expect(trash(page).getByRole("listitem")).toContainText("2 shots");
  await expect(trash(page)).not.toContainText("Kept");
});

test("someone with an account in a demo, whose projects stay, is told the days", async ({ page, request }) => {
  await resetApi(request, { demo: DEMO });
  await project(request, { scripted: true });
  await page.goto("/login");
  await page.getByText("Log in with an account").click();
  await page.getByLabel("Username").fill("alice");
  await page.getByLabel("Password").fill(ALICE_PASSWORD);
  await page.getByRole("button", { name: "Log in" }).click();
  await expect(page).toHaveURL("/");
  await page.goto("/projects/night-signal/scenes/1");

  await page.getByRole("button", { name: "Delete" }).click();
  const asks = page.getByRole("dialog", { name: "Delete scene 1?" });
  await expect(asks).toContainText("for 30 days; after that it's deleted for good.");
  await asks.getByRole("button", { name: "Delete" }).click();
  await page.getByText("Trash · 1 deleted scene").click();
  await expect(trash(page).getByRole("listitem")).toContainText("Kept for 29 more days");
});

// Projects

const NIGHT_SIGNAL = "/projects/night-signal";
const posters = (page: Page) => page.getByRole("list", { name: "Projects" }).getByRole("listitem");
const deleteFilm = (page: Page) => page.getByRole("button", { name: "Delete film" });

/** Logs in as alice, who sees the home page. */
async function openHome(page: Page) {
  await logIn(page, "alice", ALICE_PASSWORD);
  await expect(page).toHaveURL("/");
}

/** Another project of alice's, made earlier, with nothing in it. */
async function another(request: APIRequestContext, title: string) {
  const call = await asAlice(request);
  await call("POST", "/projects", { data: { title, premise: "A tide clock runs backwards.", aspect_ratio: "16:9" } });
}

test("a project deleted from its page goes to the home page's trash, and is restored to its place", async ({ page, request }) => {
  const call = await project(request, { scripted: true });
  await another(request, "Low Tide");
  await call("POST", `${NIGHT_SIGNAL}/scenes/1/jobs`, { data: { step: "voice" } });
  await openProject(page);

  await deleteFilm(page).click();
  const asks = page.getByRole("dialog", { name: "Delete this film?" });
  await expect(asks).toContainText(
    "Night Signal goes to the trash with everything made for it ($0.05 spent). You can restore it from the home page " +
      "for 30 days; after that it's deleted for good.",
  );
  await expect(asks).toContainText("What's queued in it is cancelled.");
  await expect(asks).not.toContainText("guest");
  await asks.getByRole("button", { name: "Keep" }).click();
  await expect(asks).toBeHidden();
  await deleteFilm(page).click();
  await asks.getByRole("button", { name: "Delete" }).click();

  await expect(page).toHaveURL("/");
  await expect(posters(page)).toHaveText([/Low Tide/]);
  await page.getByText("Trash · 1 deleted project").click();
  const deleted = trash(page).getByRole("listitem");
  await expect(deleted).toContainText("Night Signal");
  await expect(deleted).toContainText("1 scene");
  await expect(deleted).toContainText("$0.05 spent");
  await expect(deleted).toContainText("Kept for 29 more days");
  expect((await page.request.get(NIGHT_SIGNAL)).status()).toBe(404);
  // Back doesn't show it as if it were still there.
  await page.goBack();
  await expect(page).not.toHaveURL(NIGHT_SIGNAL);
  await page.goto("/");
  await page.getByText("Trash · 1 deleted project").click();

  await deleted.getByRole("button", { name: "Restore" }).click();
  await expect(posters(page)).toHaveText([/Low Tide/, /Night Signal/]);
  await expect(trash(page)).toHaveCount(0);
  // Its button is gone with it, so the keyboard goes on from the projects it's back among.
  await expect(page.getByRole("heading", { name: "Projects", level: 1 })).toBeFocused();
  await posters(page).last().click();
  await expect(card(page, /Scene 01/)).toContainText("Mara hears the signal.");
  // Nothing is made in it until someone asks again.
  expect((await apiState(request)).jobs.map((job: { status: string }) => job.status)).toEqual(["succeeded", "cancelled"]);
});

test("the last project deleted leaves the trash under the empty page, and goes for good once that's confirmed", async ({ page, request }) => {
  const call = await project(request, { scripted: true });
  await call("DELETE", NIGHT_SIGNAL);
  await openHome(page);

  await expect(page.getByRole("heading", { name: "No projects yet" })).toBeVisible();
  await page.getByText("Trash · 1 deleted project").click();
  const deleted = trash(page).getByRole("listitem");
  await deleted.getByRole("button", { name: "Delete now…" }).click();
  const asks = page.getByRole("dialog", { name: "Delete this film for good?" });
  await expect(asks).toContainText(
    "Night Signal is deleted with everything made for it: 1 scene, $0.05 spent. This can't be taken back.",
  );
  await asks.getByRole("button", { name: "Keep" }).click();
  await expect(deleted).toHaveCount(1);
  expect((await apiState(request)).trashedProjects).toEqual(["night-signal"]);

  await deleted.getByRole("button", { name: "Delete now…" }).click();
  await asks.getByRole("button", { name: "Delete for good" }).click();
  await expect(trash(page)).toHaveCount(0);
  await expect(page.getByRole("heading", { name: "Projects", level: 1 })).toBeFocused();
  expect(await apiState(request)).toMatchObject({ projects: [], trashedProjects: [], deletedProjects: ["night-signal"] });
});

test("a project restored elsewhere is said to be, on the page it's back on", async ({ page, request }) => {
  const call = await project(request);
  await call("DELETE", NIGHT_SIGNAL);
  await openHome(page);
  await page.getByText("Trash · 1 deleted project").click();
  await call("POST", "/trash/projects/night-signal/restore");

  await trash(page).getByRole("button", { name: "Restore" }).click();

  // The empty page has become the list of projects, and the trash is gone.
  await expect(posters(page)).toHaveText([/Night Signal/]);
  await expect(trash(page)).toHaveCount(0);
  await expect(page.getByRole("main").getByRole("alert")).toHaveText("Night Signal: That project isn't in the trash");
});

test("why a project can't be restored is brought in sight, whichever of a long list it was", async ({ page, request }) => {
  const call = await asAlice(request);
  for (let each = 1; each <= 8; each += 1) {
    await another(request, `Reel ${each}`);
    await call("DELETE", `/projects/reel-${each}`);
  }
  await page.setViewportSize({ width: 390, height: 500 });
  await openHome(page);
  await page.getByText("Trash · 8 deleted projects").click();
  await call("DELETE", "/trash/projects/reel-1");

  // The first deleted comes last.
  await trash(page).getByRole("listitem").last().getByRole("button", { name: "Restore" }).click();

  const says = page.getByRole("main").getByRole("alert");
  await expect(says).toHaveText("Reel 1: That project isn't in the trash");
  await expect(says).toBeInViewport();
  // Under the app's bar, not behind it.
  const [bar, message] = [await page.getByRole("banner").first().boundingBox(), await says.boundingBox()];
  expect(message!.y).toBeGreaterThan(bar!.y + bar!.height);
  await expect(trash(page).getByRole("listitem")).toHaveCount(7);
  // It's no longer said once something else is done.
  await trash(page).getByRole("listitem").first().getByRole("button", { name: "Restore" }).click();
  await expect(posters(page)).toHaveText([/Reel 8/]);
  await expect(says).toHaveCount(0);
});

test("restoring a project leaves the keyboard where the person has gone on to", async ({ page, request }) => {
  const call = await project(request);
  await another(request, "Low Tide");
  await call("DELETE", NIGHT_SIGNAL);
  await openHome(page);
  let answer = () => {};
  const held = new Promise<void>((resolve) => (answer = resolve));
  await page.route("/", async (route) => {
    if (route.request().method() === "POST") await held;
    await route.continue();
  });
  await page.getByText("Trash · 1 deleted project").click();
  await trash(page).getByRole("button", { name: "Restore" }).click();

  const newProject = page.getByRole("link", { name: "New project" });
  await newProject.focus();
  answer();
  await expect(posters(page)).toHaveCount(2);
  await expect(trash(page)).toHaveCount(0);
  await expect(newProject).toBeFocused();
});

test("a film can't be deleted while anything in it is being made", async ({ page, request }) => {
  const call = await project(request, { scripted: true });
  await openProject(page);
  await deleteFilm(page).click();
  // Started elsewhere while the page asks, which it doesn't follow.
  await call("POST", `${NIGHT_SIGNAL}/scenes/1/jobs`, { data: { step: "voice" } });
  await moveJobs(request, "start");
  await page.getByRole("dialog", { name: "Delete this film?" }).getByRole("button", { name: "Delete" }).click();

  const says = page.getByRole("alert").filter({ hasText: "is making the voice" });
  await expect(says).toBeVisible();
  await expect(says).toBeInViewport();
  await expect(page).toHaveURL(NIGHT_SIGNAL);
  await expect(deleteFilm(page)).toBeDisabled();
  await expect(deleteFilm(page)).toHaveAttribute("title", "Wait until what's being made in it is done");

  await moveJobs(request, "finish");
  await expect(deleteFilm(page)).toBeEnabled();
  await expect(says).toHaveCount(0);

  await call("POST", `${NIGHT_SIGNAL}/scenes/1/jobs`, { data: { action: "redo", step: "script" } });
  await moveJobs(request, "start");
  await page.reload();
  await expect(deleteFilm(page)).toHaveAttribute("title", "Wait until the script being written is done");
});

test("a page open on a film deleted elsewhere says it isn't there, and stops asking about its jobs", async ({ page, request }) => {
  const call = await project(request, { scripted: true });
  await call("POST", `${NIGHT_SIGNAL}/scenes/1/jobs`, { data: { step: "voice" } });
  await openProject(page);
  await expect(page.getByRole("complementary", { name: "Jobs" })).toBeVisible();
  await call("DELETE", NIGHT_SIGNAL);

  await expect(deleteFilm(page)).toHaveCount(0);
  await expect(page.getByRole("complementary", { name: "Jobs" })).toHaveCount(0);
  await expect(page.getByRole("heading", { name: "This page could not be found." })).toBeVisible();
});

test("a long title stays in the question on a phone, and the keyboard's place comes back when it's refused", async ({ page, request }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await another(request, `Night${"signal".repeat(14)}`);
  await openHome(page);
  await posters(page).getByRole("link").click();
  await expect(deleteFilm(page)).toBeVisible();
  const id = page.url().split("/").at(-1);
  await deleteFilm(page).click();
  const asks = page.getByRole("dialog", { name: "Delete this film?" });
  expect(await asks.evaluate((dialog) => dialog.scrollWidth - dialog.clientWidth)).toBe(0);

  const call = await asAlice(request);
  await call("POST", `/projects/${id}/characters`, { data: { name: "Mara", description: "A keeper" } });
  await call("POST", `/projects/${id}/assets/character/mara/jobs`);
  await moveJobs(request, "start");
  await asks.getByRole("button", { name: "Delete" }).click();
  await expect(page.getByRole("alert").filter({ hasText: "is making" })).toBeVisible();
  await moveJobs(request, "finish");
  await expect(deleteFilm(page)).toBeEnabled();
  await expect(deleteFilm(page)).toBeFocused();
});

test("a guest's film is deleted for good at once, and they're told so", async ({ page, request }) => {
  await resetApi(request, { demo: DEMO });
  const guest = (await (await request.post(`${API_URL}/auth/guest`, { data: { address: null } })).json()).token;
  const data = { title: "Night Signal", premise: "A keeper hears from a sunken ship.", aspect_ratio: "16:9" };
  await request.post(`${API_URL}/projects`, { headers: { Authorization: `Bearer ${guest}` }, data });
  await page.goto("/login");
  await page.getByRole("button", { name: "Try the demo" }).click();
  await expect(page).toHaveURL("/");
  await page.goto(NIGHT_SIGNAL);

  await deleteFilm(page).click();
  const asks = page.getByRole("dialog", { name: "Delete this film for good?" });
  await expect(asks).toContainText("Night Signal is deleted at once, with everything made for it. This can't be taken back.");
  await expect(asks).not.toContainText("restore");
  await asks.getByRole("button", { name: "Delete for good" }).click();

  await expect(page).toHaveURL("/");
  await expect(page.getByRole("heading", { name: "No projects yet" })).toBeVisible();
  await expect(trash(page)).toHaveCount(0);
  expect(await apiState(request)).toMatchObject({ trashedProjects: [], deletedProjects: ["night-signal"] });
});

test("someone with an account in a demo is told that a guest's film isn't kept", async ({ page, request }) => {
  await resetApi(request, { demo: DEMO });
  await project(request);
  await page.goto("/login");
  await page.getByText("Log in with an account").click();
  await page.getByLabel("Username").fill("alice");
  await page.getByLabel("Password").fill(ALICE_PASSWORD);
  await page.getByRole("button", { name: "Log in" }).click();
  await expect(page).toHaveURL("/");
  await page.goto(NIGHT_SIGNAL);

  await deleteFilm(page).click();
  const asks = page.getByRole("dialog", { name: "Delete this film?" });
  await expect(asks).toContainText("You can restore it from the home page for 30 days");
  await expect(asks).toContainText("But if a guest made it, it's deleted for good at once, and can't be restored.");
  await asks.getByRole("button", { name: "Delete" }).click();
  await page.getByText("Trash · 1 deleted project").click();
  await expect(trash(page).getByRole("listitem")).toContainText("Kept for 29 more days");
});
