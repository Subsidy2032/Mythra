import { expect, test, type Page } from "@playwright/test";

import { ALICE_PASSWORD, apiState, DEMO, logIn, moveJobs, openScene, project, resetApi } from "./helpers";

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
