import { expect, test, type APIRequestContext, type Page } from "@playwright/test";
import sharp from "sharp";

import {
  ALICE_PASSWORD,
  apiState,
  asAlice,
  asksBeforeLeaving,
  endSession,
  formError,
  jobsBar,
  logIn,
  moveJobs,
  resetApi,
} from "./helpers";
import { API_URL } from "./servers";

test.beforeEach(async ({ request }) => {
  await resetApi(request);
});

/** A small PNG, made fresh so the tests have no binary fixtures. */
const png = () =>
  sharp({ create: { width: 8, height: 8, channels: 3, background: "#3050c0" } })
    .png()
    .toBuffer();

/**
 * Night Signal as saved: Mara with an image, a side view and a voice; the lighthouse; a theme of Mara's; a brief and
 * old notes. Returns what calls the fake API, to change it further.
 */
async function savedProject(request: APIRequestContext) {
  const call = await asAlice(request);
  const premise = "A keeper hears from a sunken ship.";
  await call("POST", "/projects", { data: { title: "Night Signal", premise, style: "Muted", aspect_ratio: "16:9" } });
  await call("POST", "/projects/night-signal/characters", { data: { name: "Mara", description: "A keeper" } });
  const file = { name: "mara.png", mimeType: "image/png", buffer: await png() };
  await call("POST", "/projects/night-signal/assets/character/mara/takes", { multipart: { file } });
  await call("POST", "/projects/night-signal/assets/character/mara/images", { data: { label: "Side" } });
  await call("POST", "/projects/night-signal/assets/character/mara/takes?image=side", { multipart: { file } });
  await call("PUT", "/projects/night-signal/characters/mara/voices/fake", { data: { voice_id: "gravel" } });
  await call("POST", "/projects/night-signal/locations", { data: { name: "Lighthouse", description: "" } });
  const audio = { name: "theme.mp3", mimeType: "audio/mpeg", buffer: Buffer.from("ID3 theme") };
  const track = { name: "Theme", description: "Waltz", kind: "music", owner_kind: "character", owner_id: "mara" };
  await call("POST", "/projects/night-signal/tracks", { multipart: { ...track, file: audio } });
  await call("POST", "/projects/night-signal/documents", { data: { name: "Brief", text: "Keep it quiet." } });
  await call("POST", "/projects/night-signal/documents", { data: { name: "Old notes", text: "Gone." } });
  return call;
}

async function openEditor(page: Page) {
  await logIn(page, "alice", ALICE_PASSWORD);
  await expect(page).toHaveURL("/");
  await page.getByRole("link", { name: /Night Signal/ }).click();
  await expect(page).toHaveURL("/projects/night-signal");
  await page.getByRole("link", { name: "Edit film" }).click();
  await expect(page).toHaveURL("/projects/night-signal/edit");
}

test("an empty home page offers to start a project", async ({ page }) => {
  await logIn(page, "alice", ALICE_PASSWORD);
  await expect(page.getByRole("heading", { name: "No projects yet" })).toBeVisible();
  await page.getByRole("link", { name: "New project" }).click();
  await expect(page).toHaveURL("/new-project");
  await expect(page.getByRole("banner")).toContainText("New project");
});

test("lists the projects newest first, each leading to its page", async ({ page, request }) => {
  const call = await asAlice(request);
  await call("POST", "/projects", { data: { title: "Night Signal", premise: "A sunken ship.", aspect_ratio: "16:9" } });
  await call("POST", "/projects", { data: { title: "The Hollow", premise: "A crypt.", aspect_ratio: "9:16" } });
  await logIn(page, "alice", ALICE_PASSWORD);
  const posters = page.getByRole("list", { name: "Projects" }).getByRole("link");
  await expect(posters).toHaveCount(2);
  await expect(posters.first()).toContainText("The Hollow");
  await expect(posters.first()).toContainText("A crypt.");
  await expect(posters.first()).toContainText("9:16");
  await expect(posters.last()).toContainText("Night Signal");

  await posters.last().click();
  await expect(page).toHaveURL("/projects/night-signal");
  await expect(page.getByRole("heading", { name: "Night Signal", level: 1 })).toBeVisible();
});

test("opens a project titled New", async ({ page, request }) => {
  const call = await asAlice(request);
  await call("POST", "/projects", { data: { title: "New", premise: "A sunken ship.", aspect_ratio: "16:9" } });
  await logIn(page, "alice", ALICE_PASSWORD);
  await page.getByRole("list", { name: "Projects" }).getByRole("link").click();
  await expect(page).toHaveURL("/projects/new");
  await expect(page.getByRole("heading", { name: "New", level: 1, exact: true })).toBeVisible();
  await expect(page.getByRole("banner")).toContainText("Film");
});

test("shows the project as saved", async ({ page, request }) => {
  await savedProject(request);
  await openEditor(page);
  await expect(page.getByText("Edit production")).toBeVisible();
  await expect(page.getByLabel(/^Title/)).toHaveValue("Night Signal");
  await expect(page.getByLabel(/^Premise/)).toHaveValue("A keeper hears from a sunken ship.");
  await expect(page.getByRole("button", { name: "Save changes" })).toBeVisible();
  await expect(page.getByRole("button", { name: "Create project" })).toHaveCount(0);

  const mara = page.getByRole("group", { name: "Character 1" });
  await expect(mara.getByLabel(/^Name/)).toHaveValue("Mara");
  // The saved images load through the client, which has the session.
  const images = mara.getByRole("img", { name: "Saved image" });
  await expect(images).toHaveCount(2);
  for (const image of await images.all()) {
    await expect.poll(() => image.evaluate((img: HTMLImageElement) => img.naturalWidth)).toBe(8);
  }
  await expect(mara.getByLabel("Shows")).toHaveValue("Side");
  await mara.getByRole("button", { name: "Show voices" }).click();
  await expect(mara.getByRole("combobox", { name: /^Voice/ })).toHaveValue("gravel");

  const theme = page.getByRole("group", { name: "Track 1" });
  await expect(theme.getByLabel("Kind")).toHaveValue("music");
  await expect(theme.getByLabel("Belongs to")).toHaveValue(/^character\./);
  await expect(theme.getByRole("group", { name: "Saved audio" })).toBeVisible();
  await expect(theme.getByText("Replace audio file")).toBeVisible();
  await expect(page.getByRole("group", { name: "Document 2" }).getByLabel("Name")).toHaveValue("Old notes");
  // None of its jobs is unfinished.
  await expect(jobsBar(page)).toHaveCount(0);
});

/** Gives Night Signal a scene with a script, and a job for its voices, which leaves the project free to be edited. */
async function voicesQueued(call: Awaited<ReturnType<typeof asAlice>>, request: APIRequestContext) {
  await call("POST", "/projects/night-signal/scenes", { data: { direction: "Mara hears the signal" } });
  await call("POST", "/projects/night-signal/scenes/1/jobs", { data: { step: "script" } });
  await moveJobs(request, "finish");
  await call("POST", "/projects/night-signal/scenes/1/jobs", { data: { step: "voice" } });
}

test("the edit form shows the project's jobs over its buttons, and keeps what's filled in as they end", async ({
  page,
  request,
}) => {
  const call = await savedProject(request);
  await voicesQueued(call, request);
  await openEditor(page);
  await expect(jobsBar(page)).toContainText("Voice · Scene 1 · waiting for a worker to start it");
  await moveJobs(request, "start");
  await expect(jobsBar(page)).toContainText("Voice · Scene 1, Shot 1");

  await page.getByLabel(/^Title/).fill("Night Signal at Dawn");
  const mara = page.getByRole("group", { name: "Character 1" });
  await mara.getByLabel(/^Description/).fill("A weary keeper");
  const file = { name: "new.png", mimeType: "image/png", buffer: await png() };
  await mara.locator('input[type=file][accept*="image"]').first().setInputFiles(file);
  await expect(mara.getByRole("img", { name: "Preview of new.png" })).toBeVisible();

  // The page is loaded again as the job ends: its heading is the title saved meanwhile, from another tab.
  await call("PATCH", "/projects/night-signal", { data: { title: "Night Signals" } });
  await moveJobs(request, "finish");
  await expect(jobsBar(page)).toBeHidden();
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Night Signals");
  await expect(page.getByLabel(/^Title/)).toHaveValue("Night Signal at Dawn");
  await expect(mara.getByLabel(/^Description/)).toHaveValue("A weary keeper");
  await expect(mara.getByRole("img", { name: "Preview of new.png" })).toBeVisible();

  await page.getByRole("button", { name: "Save changes" }).click();
  await expect(page).toHaveURL("/projects/night-signal");
  const [project] = (await apiState(request)).projects;
  expect([project.title, project.characters[0].description]).toEqual(["Night Signal at Dawn", "A weary keeper"]);
});

test("the edit form shows a reference image made while it's open, and is still as it was saved", async ({
  page,
  request,
}) => {
  const call = await savedProject(request);
  await call("POST", "/projects/night-signal/assets/location/lighthouse/jobs");
  await moveJobs(request, "start");
  await openEditor(page);
  const lighthouse = page.getByRole("group", { name: "Location 1" });
  await expect(lighthouse.getByText("No image")).toBeVisible();

  await moveJobs(request, "finish");
  await expect(jobsBar(page)).toBeHidden();
  await expect(lighthouse.getByRole("img", { name: "Saved image" })).toBeVisible();
  await expect(lighthouse.getByText("Replace image")).toBeVisible();
  await expect(lighthouse.getByRole("button", { name: "Add image" })).toBeVisible();

  // So does an extra image: a second view of Mara, which has none yet.
  await call("POST", "/projects/night-signal/assets/character/mara/images", { data: { label: "Behind" } });
  await page.reload();
  const views = page.getByRole("group", { name: "Character 1" }).getByRole("img", { name: "Saved image" });
  await expect(views).toHaveCount(2);
  await call("POST", "/projects/night-signal/assets/character/mara/jobs?image=behind");
  await page.reload();
  await moveJobs(request, "finish");
  await expect(views).toHaveCount(3);
  // They're the project's, not changes of the form's.
  expect(await asksBeforeLeaving(page)).toBe(false);
});

test("a must-match prop's photo uploaded while the edit form is open counts, and what's typed stays", async ({
  page,
  request,
}) => {
  const call = await savedProject(request);
  await call("POST", "/projects/night-signal/props", { data: { name: "Fizz can", description: "", must_match: true } });
  await voicesQueued(call, request);
  await moveJobs(request, "start");
  await openEditor(page);
  const mara = page.getByRole("group", { name: "Character 1" });
  await mara.getByLabel(/^Description/).fill("A weary keeper");

  // From another tab; the page is loaded again as the voices' job ends.
  const file = { name: "can.png", mimeType: "image/png", buffer: await png() };
  await call("POST", "/projects/night-signal/assets/prop/fizz_can/takes", { multipart: { file } });
  await moveJobs(request, "finish");
  await expect(jobsBar(page)).toBeHidden();
  await expect(page.getByRole("group", { name: "Prop 1" }).getByRole("img", { name: "Saved image" })).toBeVisible();
  await expect(mara.getByLabel(/^Description/)).toHaveValue("A weary keeper");
  await page.getByRole("button", { name: "Save changes" }).click();
  await expect(page).toHaveURL("/projects/night-signal");
  const [project] = (await apiState(request)).projects;
  expect(project.characters[0].description).toBe("A weary keeper");
});

test("the edit form's jobs can be stopped, which sends nothing of the form", async ({ page, request }) => {
  const call = await savedProject(request);
  await voicesQueued(call, request);
  await openEditor(page);
  await page.getByLabel(/^Title/).fill("Night Signal at Dawn");
  await jobsBar(page).getByRole("button", { name: "Stop" }).click();
  await expect(jobsBar(page)).toBeHidden();
  const state = await apiState(request);
  expect([state.jobs.at(-1).status, state.projects[0].title]).toEqual(["cancelled", "Night Signal"]);
  await expect(page).toHaveURL("/projects/night-signal/edit");
  await expect(page.getByLabel(/^Title/)).toHaveValue("Night Signal at Dawn");
});

test("the edit form's jobs are stopped at once while a suggestion is being made", async ({ page, request }) => {
  const call = await savedProject(request);
  await voicesQueued(call, request);
  await moveJobs(request, "start");
  await openEditor(page);
  // The suggestion never gets an answer, so it's being made for the rest of the test. Anything else the page sends
  // goes through.
  let held = false;
  await page.route("**/projects/night-signal/edit", (route) => {
    if (held || route.request().method() !== "POST") return route.continue();
    held = true;
  });
  await page.getByRole("button", { name: "Suggest title" }).click();
  const suggesting = page.getByRole("button", { name: "Suggesting title" });
  await expect(suggesting).toBeVisible();

  // The API fails the first: that's told at once too, and "Stop" can be asked again.
  const voice = (await apiState(request)).jobs.at(-1);
  const failing = await request.post(`${API_URL}/__fail-cancel/${voice.id}`);
  expect(failing.ok()).toBe(true);
  const stop = jobsBar(page).getByRole("button", { name: "Stop" });
  await stop.click();
  await expect(jobsBar(page).getByRole("alert")).toHaveText("The job couldn't be asked to stop. Try again in a moment.");
  await stop.click();
  await expect(jobsBar(page).getByRole("button", { name: "Stopping once these finish…" })).toBeDisabled();
  expect((await apiState(request)).jobs.at(-1).cancel_requested).toBe(true);
  await expect(suggesting).toBeVisible();
});

test('a "Stop" after the session has ended says so, and keeps what\'s filled in', async ({ page, context, request }) => {
  const call = await savedProject(request);
  await voicesQueued(call, request);
  // No check gets through, so "Stop" is the first to find that the session has ended.
  await page.route(/\/live\/[^/]+\?seen=/, (route) => route.abort());
  await openEditor(page);
  await page.getByLabel(/^Title/).fill("Night Signal at Dawn");
  await endSession(context, request);
  await jobsBar(page).getByRole("button", { name: "Stop" }).click();
  await expect(jobsBar(page).getByRole("alert")).toContainText("Your session has ended");
  await expect(jobsBar(page).getByRole("link", { name: "Log in again" })).toBeVisible();
  await expect(page).toHaveURL("/projects/night-signal/edit");
  await expect(page.getByLabel(/^Title/)).toHaveValue("Night Signal at Dawn");
});

for (const [what, path, button, keep, unheard] of [
  ["the edit form", "/projects/night-signal/edit", "Save changes", "A keeper hears from a ship that sank",
   "Mythra didn't answer, so this may or may not be saved. Look at the project in another tab before you save again."],
  ["a new project's form", "/new-project", "Create project", "A keeper hears a ship",
   "Mythra didn't answer, so the project may have been created."],
] as const) {
  test(`${what} keeps what's filled in when a save gets no answer, or meets a session that has ended`, async ({
    page,
    context,
    request,
  }) => {
    await savedProject(request);
    await page.goto("/login");
    await logIn(page, "alice", ALICE_PASSWORD);
    await expect(page).toHaveURL("/");
    await page.goto(path);
    const [title, premise] = [page.getByLabel(/^Title/), page.getByLabel(/^Premise/)];
    await title.fill("Night Signal Again");
    await premise.fill(keep);
    const save = page.getByRole("button", { name: button });

    await context.setOffline(true);
    await save.click();
    await expect(formError(page)).toContainText(unheard);
    await context.setOffline(false);

    // With its cookie, and without: the cookie lasts no longer than the session.
    for (const end of [() => endSession(context, request), () => context.clearCookies()]) {
      await end();
      await save.click();
      const refused = page.getByTestId("session-refused");
      await expect(refused).toContainText("Your session has ended, so this can't be saved now.");
      await expect(page.getByText("Mythra didn't answer")).toHaveCount(0);
      await expect(premise).toHaveValue(keep);
      const again = page.getByRole("link", { name: "Log in again" });
      const [other] = await Promise.all([context.waitForEvent("page"), again.click()]);
      await logIn(other, "alice", ALICE_PASSWORD);
      await expect(other).toHaveURL("/");
      await other.close();
      // They come back to this tab; while nothing is heard of the session, nothing says it's taken.
      await page.context().setOffline(true);
      const unheard = page.waitForEvent("requestfailed", (sent) => sent.url().includes("/live/"));
      await page.evaluate(() => window.dispatchEvent(new Event("focus")));
      await unheard;
      await expect(refused).toBeVisible();
      await page.context().setOffline(false);
      await page.evaluate(() => window.dispatchEvent(new Event("focus")));
      await expect(refused).toHaveCount(0);
    }
    await save.click();
    await expect(page).toHaveURL(/\/projects\/night-signal[\w-]*$/);
    await expect(page.getByRole("heading", { level: 1, name: "Night Signal Again" })).toBeVisible();
  });
}

test("a save keeps what a script added since the edit form was opened, and the form says so", async ({
  page,
  request,
}) => {
  const call = await savedProject(request);
  await call("POST", "/projects/night-signal/scenes", { data: { direction: "Mara meets Jonah" } });
  await call("POST", "/projects/night-signal/scenes/1/jobs", { data: { step: "script" } });
  await moveJobs(request, "start");
  await openEditor(page);
  await expect(jobsBar(page)).toContainText("Script · Scene 1");
  const save = page.getByRole("button", { name: "Save changes" });
  await expect(save).toBeDisabled();
  await page.getByRole("group", { name: "Character 1" }).getByLabel(/^Description/).fill("A weary keeper");
  await page.getByRole("group", { name: "Document 2" }).getByRole("button", { name: "Remove document" }).click();

  // The script brings Jonah, with an image, and another view of Mara.
  const takes = { multipart: { file: { name: "new.png", mimeType: "image/png", buffer: await png() } } };
  await call("POST", "/projects/night-signal/characters", { data: { name: "Jonah", description: "Her brother" } });
  await call("POST", "/projects/night-signal/assets/character/jonah/takes", takes);
  await call("POST", "/projects/night-signal/assets/character/mara/images", { data: { label: "Behind" } });
  await call("POST", "/projects/night-signal/assets/character/mara/takes?image=behind", takes);
  await moveJobs(request, "finish");
  await expect(jobsBar(page)).toBeHidden();
  await expect(
    page.getByText('Added since this was opened, and kept when you save: Mara\'s image "Behind" and Jonah.'),
  ).toBeVisible();

  await save.click();
  await expect(page).toHaveURL("/projects/night-signal");
  const [project] = (await apiState(request)).projects;
  expect(project.characters.map(({ name, description }: Record<string, string>) => [name, description])).toEqual([
    ["Mara", "A weary keeper"],
    ["Jonah", "Her brother"],
  ]);
  expect(Object.keys(project.images)).toEqual([
    ...["character/mara", "character/mara/side", "character/jonah", "character/mara/behind"],
  ]);
  // What was removed from the form still goes.
  expect(project.documents.map(({ id }: { id: string }) => id)).toEqual(["brief"]);
});

test("a save sent again after it stopped halfway adds nothing twice, and keeps what a script added in between", async ({
  page,
  request,
}) => {
  const call = await savedProject(request);
  await openEditor(page);
  await page.getByRole("button", { name: "Add location" }).click();
  await page.getByRole("group", { name: "Location 2" }).getByLabel(/^Name/).fill("Harbour");
  await page.getByRole("button", { name: "Add rule" }).click();
  await page.getByRole("textbox", { name: "Rule 1" }).fill("Nobody smiles.");

  // A script asked for in another tab, which this page doesn't know of. Of the save, the fake API takes the harbour
  // and refuses the rules.
  await call("POST", "/projects/night-signal/scenes", { data: { direction: "Mara meets Jonah" } });
  await call("POST", "/projects/night-signal/scenes/1/jobs", { data: { step: "script" } });
  await moveJobs(request, "start");
  await page.getByRole("button", { name: "Save changes" }).click();
  await expect(formError(page)).toContainText("Changes before it were saved");
  // One that never reaches the server doesn't forget what the first added.
  await page.context().setOffline(true);
  await page.getByRole("button", { name: "Save changes" }).click();
  await expect(formError(page)).toContainText("Mythra didn't answer");
  await page.context().setOffline(false);
  await call("POST", "/projects/night-signal/characters", { data: { name: "Jonah", description: "Her brother" } });
  // The script shows the harbour at night too, and its picture is made.
  const file = { name: "night.png", mimeType: "image/png", buffer: await png() };
  await call("POST", "/projects/night-signal/assets/location/harbour/images", { data: { label: "Night" } });
  await call("POST", "/projects/night-signal/assets/location/harbour/takes?image=night", { multipart: { file } });
  await moveJobs(request, "finish");

  await page.getByRole("button", { name: "Save changes" }).click();
  await expect(page).toHaveURL("/projects/night-signal");
  const [project] = (await apiState(request)).projects;
  expect(project.locations.map(({ id }: { id: string }) => id)).toEqual(["lighthouse", "harbour"]);
  expect(Object.keys(project.images)).toContain("location/harbour/night");
  expect(project.characters.map(({ id }: { id: string }) => id)).toEqual(["mara", "jonah"]);
  expect(project.rules).toEqual(["Nobody smiles."]);
});

test("the edit form doesn't say that an image is kept of a character removed from it", async ({ page, request }) => {
  const call = await savedProject(request);
  await voicesQueued(call, request);
  await moveJobs(request, "start");
  await openEditor(page);
  await page.getByRole("group", { name: "Character 1" }).getByRole("button", { name: "Remove character" }).click();
  await call("POST", "/projects/night-signal/assets/character/mara/images", { data: { label: "Behind" } });
  await call("POST", "/projects/night-signal/characters", { data: { name: "Jonah", description: "Her brother" } });
  await moveJobs(request, "finish");
  await expect(page.getByText(/kept when you save/)).toHaveText("Added since this was opened, and kept when you save: Jonah.");
});

/**
 * Says the scripts of scenes 1 and 3 show Mara, scene 3's her side view, and scene 1's uses the theme as music. Scene 2
 * is deleted, so they're the project's first and second scenes.
 */
async function scriptsUseMara(request: APIRequestContext) {
  const call = await asAlice(request);
  for (let scene = 1; scene <= 3; scene++) await call("POST", "/projects/night-signal/scenes", { data: {} });
  await call("DELETE", "/projects/night-signal/scenes/2");
  const scriptUse = (kind: string, id: string, scenes: number[], fields = {}) => ({
    ...{ kind, id, image: null, as_kind: null, scenes, trashed: [] },
    ...fields,
  });
  await request.post(`${API_URL}/__script-uses/night-signal`, {
    data: [
      scriptUse("character", "mara", [1, 3]),
      scriptUse("character", "mara", [3], { image: "side" }),
      scriptUse("track", "theme", [1], { as_kind: "music" }),
    ],
  });
}

test("asks before removing what scripts use, since their scripts go out of date", async ({ page, request }) => {
  await savedProject(request);
  await scriptsUseMara(request);
  await openEditor(page);
  const mara = page.getByRole("group", { name: "Character 1" });
  await mara.getByRole("button", { name: "Remove character" }).click();
  const confirm = page.getByRole("dialog", { name: "Remove Mara?" });
  await expect(confirm).toContainText(
    "The scripts of scenes 1 and 2 use Mara. Once you save, those scripts will be out of date until they're " +
      "written again.",
  );
  await confirm.getByRole("button", { name: "Keep" }).click();
  await expect(confirm).toBeHidden();
  await expect(mara).toBeVisible();

  await mara.getByRole("button", { name: "Remove image 2" }).click();
  await expect(page.getByRole("dialog", { name: 'Remove the image "Side"?' })).toContainText("Scene 2's script uses");
  await page.keyboard.press("Escape");
  await expect(mara.getByLabel("Shows")).toHaveValue("Side");

  // What no script uses goes at once.
  await page.getByRole("group", { name: "Location 1" }).getByRole("button", { name: "Remove location" }).click();
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await expect(page.getByRole("group", { name: "Location 1" })).toHaveCount(0);

  await mara.getByRole("button", { name: "Remove character" }).click();
  await page.getByRole("dialog", { name: "Remove Mara?" }).getByRole("button", { name: "Remove" }).click();
  await expect(page.getByRole("group", { name: "Character 1" })).toHaveCount(0);
  await page.getByRole("button", { name: "Save changes" }).click();
  await expect(page).toHaveURL("/projects/night-signal");
  const [project] = (await apiState(request)).projects;
  expect(project.characters).toEqual([]);
  expect(project.locations).toEqual([]);
});

test("asks before removing what only deleted scenes in the trash use, since they can be restored", async ({ page, request }) => {
  await savedProject(request);
  const used = (kind: string, id: string, trashed: number[], fields = {}) => ({
    ...{ kind, id, image: null, as_kind: null, scenes: [], trashed },
    ...fields,
  });
  const says = (uses: object[]) => request.post(`${API_URL}/__script-uses/night-signal`, { data: uses });
  await says([
    used("character", "mara", [2, 4]),
    used("character", "mara", [2], { image: "side" }),
    used("location", "lighthouse", [4], { scenes: [1] }),
    used("track", "theme", [2], { as_kind: "music" }),
  ]);
  await openEditor(page);

  const mara = page.getByRole("group", { name: "Character 1" });
  await mara.getByRole("button", { name: "Remove character" }).click();
  await expect(page.getByRole("dialog", { name: "Remove Mara?" })).toContainText(
    "2 deleted scenes that are still in the trash use Mara. Once you save, their scripts will be out of date if you " +
      "restore them, until they're written again.",
  );
  await page.keyboard.press("Escape");
  await mara.getByRole("button", { name: "Remove image 2" }).click();
  await expect(page.getByRole("dialog", { name: 'Remove the image "Side"?' })).toContainText(
    'A deleted scene that\'s still in the trash uses the image "Side". Once you save, its script will be out of date if ' +
      "you restore it, until it's written again.",
  );
  await page.keyboard.press("Escape");

  // One that a scene of the project uses too.
  await page.getByRole("group", { name: "Location 1" }).getByRole("button", { name: "Remove location" }).click();
  const both = page.getByRole("dialog", { name: "Remove Lighthouse?" });
  await expect(both).toContainText("Scene 1's script uses Lighthouse. Once you save, that script will be out of date");
  await expect(both).toContainText("A deleted scene that's still in the trash uses Lighthouse.");
  // Two sentences' paragraphs, each on its lines, the name among its words.
  await expect(both.getByRole("paragraph")).toHaveCount(2);
  await page.keyboard.press("Escape");

  const theme = page.getByRole("group", { name: "Track 1" });
  await theme.getByLabel("Kind").selectOption("effect");
  await expect(theme).toContainText(
    "A deleted scene that's still in the trash uses it as music. Once you save, its script will be out of date if you " +
      "restore it.",
  );
  await theme.getByRole("button", { name: "Remove track" }).click();
  await expect(page.getByRole("dialog", { name: "Remove Theme?" })).toContainText("still in the trash uses Theme");
});

test("deletes what was removed, and gives a track another kind and new audio", async ({ page, request }) => {
  await savedProject(request);
  await scriptsUseMara(request);
  await openEditor(page);
  const theme = page.getByRole("group", { name: "Track 1" });
  await theme.getByLabel("Kind").selectOption("effect");
  await expect(theme).toContainText(
    "Scene 1's script uses it as music. Once you save, that script will be out of date.",
  );
  await theme.getByLabel("Replace audio file").setInputFiles({
    name: "whistle.mp3",
    mimeType: "audio/mpeg",
    buffer: Buffer.from("ID3 whistle"),
  });
  await expect(theme.getByRole("group", { name: "Saved audio" })).toHaveCount(0);
  await page.getByRole("group", { name: "Character 1" }).getByRole("button", { name: "Remove image 2" }).click();
  await page.getByRole("dialog", { name: 'Remove the image "Side"?' }).getByRole("button", { name: "Remove" }).click();
  await page.getByRole("group", { name: "Location 1" }).getByRole("button", { name: "Remove location" }).click();
  await page.getByRole("button", { name: "Save changes" }).click();
  await expect(page).toHaveURL("/projects/night-signal");

  const [project] = (await apiState(request)).projects;
  expect(project.locations).toEqual([]);
  expect(project.extraImages).toEqual({});
  expect(Object.keys(project.images)).toEqual(["character/mara"]);
  expect(project.tracks).toEqual([
    {
      ...{ id: "theme", name: "Theme", description: "Waltz", kind: "effect" },
      ...{ owner: { kind: "character", id: "mara" }, file: "whistle.mp3", bytes: 11 },
    },
  ]);

  // Removing Mara makes her theme the whole project's.
  await page.getByRole("link", { name: "Edit film" }).click();
  await page.getByRole("group", { name: "Character 1" }).getByRole("button", { name: "Remove character" }).click();
  await page.getByRole("dialog", { name: "Remove Mara?" }).getByRole("button", { name: "Remove" }).click();
  await expect(page.getByRole("group", { name: "Track 1" }).getByLabel("Belongs to")).toHaveValue("");
  await page.getByRole("button", { name: "Save changes" }).click();
  await expect(page).toHaveURL("/projects/night-signal");
  const [after] = (await apiState(request)).projects;
  expect(after.characters).toEqual([]);
  expect(after.images).toEqual({});
  expect(after.voices).toEqual({});
  expect(after.tracks[0].owner).toBeNull();
});

test("saves the changes and goes home", async ({ page, request }) => {
  await savedProject(request);
  await openEditor(page);
  await page.getByLabel(/^Title/).fill("Night Signals");
  await page.getByRole("group", { name: "Character 1" }).getByLabel(/^Description/).fill("A weary keeper");
  await page.getByRole("button", { name: "Add location" }).click();
  await page.getByRole("group", { name: "Location 2" }).getByLabel(/^Name/).fill("Harbour");
  await page.getByRole("group", { name: "Track 1" }).getByLabel("Belongs to").selectOption("");
  await page.getByRole("group", { name: "Document 2" }).getByRole("button", { name: "Remove document" }).click();
  await page.getByRole("button", { name: "Save changes" }).click();
  await expect(page).toHaveURL("/projects/night-signal");
  await expect(page.getByRole("heading", { name: "Night Signals", level: 1 })).toBeVisible();

  const [project] = (await apiState(request)).projects;
  expect(project.title).toBe("Night Signals");
  expect(project.characters).toEqual([{ id: "mara", name: "Mara", description: "A weary keeper", seed: null }]);
  expect(project.locations.map(({ id }: { id: string }) => id)).toEqual(["lighthouse", "harbour"]);
  expect(project.tracks[0].owner).toBeNull();
  expect(project.documents).toEqual([{ id: "brief", name: "Brief", text: "Keep it quiet." }]);
  // Nothing that didn't change was sent again.
  expect(project.voices).toEqual({ "character/mara": { fake: "gravel" } });
  expect(Object.keys(project.images)).toEqual(["character/mara", "character/mara/side"]);
});

test("says what was saved before a change failed", async ({ page, request }) => {
  await savedProject(request);
  await resetApiUploads(request);
  await openEditor(page);
  await page.getByLabel(/^Title/).fill("Night Signals");
  const mara = page.getByRole("group", { name: "Character 1" });
  const file = { name: "new.png", mimeType: "image/png", buffer: await png() };
  await mara.locator('input[type=file][accept*="image"]').first().setInputFiles(file);
  await page.getByRole("button", { name: "Save changes" }).click();
  await expect(formError(page)).toHaveText(
    "Can't upload reference_image for the asset yet. Changes before it were saved: reload the page to see the " +
      "project as it is now.",
  );
  await expect(page).toHaveURL("/projects/night-signal/edit");
  // The form keeps what was filled in.
  await expect(page.getByLabel(/^Title/)).toHaveValue("Night Signals");
});

const IMAGE_STEPS = ["reference_image", "keyframe", "end_frame", "plate"];

/** The model each image step of Night Signal has, by step. */
async function imageModels(call: Awaited<ReturnType<typeof savedProject>>) {
  const { model_choices } = await call("GET", "/projects/night-signal");
  return Object.fromEntries(IMAGE_STEPS.map((step) => [step, model_choices[step].model_id]));
}

const allImages = (model: string) => Object.fromEntries(IMAGE_STEPS.map((step) => [step, model]));

/** Gives the keyframe a model of its own, as its take panel does. */
const widenKeyframe = (call: Awaited<ReturnType<typeof savedProject>>) =>
  call("PUT", "/projects/night-signal/models/keyframe", { data: { platform: "fake", model_id: "fake-image-wide" } });

test("keeps a step's own model until one is chosen for all of its type's", async ({ page, request }) => {
  const call = await savedProject(request);
  await widenKeyframe(call);
  const kept = { ...allImages("fake-image"), keyframe: "fake-image-wide" };
  await openEditor(page);
  const models = page.getByRole("region", { name: "Models" });
  const image = models.getByLabel(/^Image/);
  await expect(image).toHaveValue("");
  await expect(image.locator("option:checked")).toHaveText("Each step keeps its own");
  const list = "Reference images, End frame: fake-image (fake); Keyframe: fake-image-wide (fake).";
  await expect(image).toHaveAccessibleDescription(
    `Its steps use different models. ${list} A model chosen here is set for all of them.`,
  );
  // Only what both can make: fake-image makes 1:1 too, which the keyframe's model can't.
  await expect(page.getByLabel("Aspect ratio").locator("option")).toHaveText(["16:9"]);
  await page.getByLabel(/^Title/).fill("Night Signals");
  await page.getByRole("button", { name: "Save changes" }).click();
  await expect(page).toHaveURL("/projects/night-signal");
  expect((await apiState(request)).projects[0].title).toBe("Night Signals");
  expect(await imageModels(call)).toEqual(kept);

  await page.getByRole("link", { name: "Edit film" }).click();
  await image.selectOption("fake/fake-image");
  await expect(image).toHaveAccessibleDescription(
    `Saving sets this model for all its steps, which use different ones now. ${list}`,
  );
  // It's the first step's own, but a change all the same.
  await page.getByRole("link", { name: "Cancel" }).click();
  const asked = page.getByRole("dialog", { name: "Leave without saving?" });
  await asked.getByRole("button", { name: "Keep editing" }).click();
  await page.getByRole("button", { name: "Save changes" }).click();
  await expect(page).toHaveURL("/projects/night-signal");
  expect(await imageModels(call)).toEqual(allImages("fake-image"));
});

test("a project on a default its client dropped keeps its voices and what the model can do", async ({ page, request }) => {
  const call = await savedProject(request);
  for (const [type, step, model_id] of [["speech", "voice", "old-voice"], ["video", "video", "old-video"]]) {
    await call("PUT", `/settings/default-models/${type}`, { data: { platform: "gone", model_id } });
    await call("PUT", `/projects/night-signal/models/${step}`, { data: { platform: "gone", model_id } });
  }
  for (const step of Object.keys(await imageModels(call))) {
    await call("PUT", `/projects/night-signal/models/${step}`, { data: { platform: "fake", model_id: "fake-image-wide" } });
  }
  await openEditor(page);
  const models = page.getByRole("region", { name: "Models" });
  await expect(models.getByLabel(/^Speech/).locator("option:checked")).toHaveText("old-voice (gone), not offered any more");

  // Its steps still run, so a voice can be chosen for whoever speaks.
  const mara = page.getByRole("group", { name: "Character 1" });
  await mara.getByRole("button", { name: "Show voices" }).click();
  await mara.getByRole("combobox", { name: /^Voice/ }).selectOption("gravel");
  await expect(page.getByRole("region", { name: "Narrator" })).toBeVisible();
  // The ratios are those the video model makes too, not all the image model does.
  await expect(page.getByLabel("Aspect ratio").locator("option")).toHaveText(["16:9"]);
  await page.getByRole("button", { name: "Save changes" }).click();
  await expect(page).toHaveURL("/projects/night-signal");
  expect((await apiState(request)).projects[0].voices["character/mara"]).toEqual({ fake: "gravel", gone: "gravel" });
});

test("keeps a model that isn't offered any more until another is chosen", async ({ page, request }) => {
  const call = await savedProject(request);
  await call("PUT", "/projects/night-signal/models/voice", { data: { platform: "fake", model_id: "old-speech" } });
  const voiceModel = async () => (await call("GET", "/projects/night-signal")).model_choices.voice;
  await openEditor(page);
  const speech = page.getByRole("region", { name: "Models" }).getByLabel(/^Speech/);
  await expect(speech.locator("option:checked")).toHaveText("old-speech (fake), not offered any more");
  await expect(speech).toHaveAccessibleDescription(
    "old-speech (fake) isn't offered any more. The project keeps it until you choose another.",
  );
  // Its voices aren't known, so none are asked for.
  const mara = page.getByRole("group", { name: "Character 1" });
  await expect(mara.getByRole("group", { name: "Voice" })).toHaveCount(0);
  await expect(page.getByRole("region", { name: "Narrator" })).toHaveCount(0);

  // Suggestions go by it too, rather than by a default nobody chose: the API says why it can't be used.
  await page.getByRole("button", { name: "Suggest title" }).click();
  await page.getByRole("group", { name: "Suggested title" }).getByRole("button", { name: "Use" }).click();
  const { suggestions } = await apiState(request);
  expect(suggestions[0].models.speech).toEqual({ platform: "fake", model_id: "old-speech" });
  await page.getByRole("button", { name: "Save changes" }).click();
  await expect(page).toHaveURL("/projects/night-signal");
  expect((await apiState(request)).projects[0].title).toBe("Suggested title");
  expect(await voiceModel()).toEqual({ platform: "fake", model_id: "old-speech" });
  expect((await apiState(request)).projects[0].voices).toEqual({ "character/mara": { fake: "gravel" } });

  await page.getByRole("link", { name: "Edit film" }).click();
  await speech.selectOption("fake/fake-speech");
  await expect(speech).toHaveAccessibleDescription(
    "Saving replaces old-speech (fake), which isn't offered any more, so it can't be chosen again.",
  );
  await mara.getByRole("button", { name: "Show voices" }).click();
  await expect(mara.getByRole("combobox", { name: /^Voice/ })).toHaveValue("gravel");
  await page.getByRole("button", { name: "Save changes" }).click();
  await expect(page).toHaveURL("/projects/night-signal");
  expect(await voiceModel()).toEqual({ platform: "fake", model_id: "fake-speech" });
});

const KEYLESS = "keyed-video (keyed), needs an API key";

/** Night Signal with a provider's video model, chosen while its key was set; the key was removed since. */
async function keylessVideo(request: APIRequestContext) {
  const call = await savedProject(request);
  await call("PUT", "/settings/keys/keyed", { data: { key: "good-key-1234" } });
  await call("PUT", "/projects/night-signal/models/video", { data: { platform: "keyed", model_id: "keyed-video" } });
  await call("DELETE", "/settings/keys/keyed");
  return call;
}

test("keeps a model that can't run here, which can be chosen back", async ({ page, request }) => {
  const call = await keylessVideo(request);
  const videoModel = async () => (await call("GET", "/projects/night-signal")).model_choices.video;
  await openEditor(page);
  const video = page.getByRole("region", { name: "Models" }).getByLabel(/^Video/);
  // Listed once, as the option that keeps it.
  const own = video.locator("option", { hasText: "keyed-video" });
  await expect(own).toHaveText(KEYLESS);
  // Playwright reads an option's state from its select, so the attribute is checked.
  await expect(own).not.toHaveAttribute("disabled");
  await expect(video).toHaveValue("");
  await expect(video.locator("option:checked")).toHaveText(KEYLESS);
  const kept =
    "keyed-video (keyed) can't run here. Keyed's API key isn't set. Add it in Settings to use its models. " +
    "The project keeps it until you choose another.";
  await expect(video).toHaveAccessibleDescription(kept);

  await video.selectOption("fake/fake-video");
  await expect(video).toHaveAccessibleDescription(
    "Saving replaces keyed-video (keyed), which can't run here, so it can't be chosen again until it can run.",
  );
  await video.selectOption({ label: KEYLESS });
  await expect(video).toHaveValue("");
  await expect(video).toHaveAccessibleDescription(kept);
  // The form's other changes are kept, and saved without the model.
  await page.getByLabel(/^Title/).fill("Night Signals");
  await page.getByRole("button", { name: "Save changes" }).click();
  await expect(page).toHaveURL("/projects/night-signal");
  expect((await apiState(request)).projects[0].title).toBe("Night Signals");
  expect(await videoModel()).toEqual({ platform: "keyed", model_id: "keyed-video" });
});

test("a model that can't run is no choice when chosen back, and no option once replaced", async ({ page, request }) => {
  const call = await keylessVideo(request);
  await openEditor(page);
  const video = page.getByRole("region", { name: "Models" }).getByLabel(/^Video/);
  await video.selectOption("fake/fake-video");
  await video.selectOption({ label: KEYLESS });
  await expect(video).toHaveValue("");
  // As the take panel does, in another tab, with a model this form never held: nothing is sent for the type, so it
  // stays.
  const other = { platform: "gone", model_id: "old-video" };
  await call("PUT", "/projects/night-signal/models/video", { data: other });
  await page.getByRole("button", { name: "Save changes" }).click();
  await expect(page).toHaveURL("/projects/night-signal");
  expect((await call("GET", "/projects/night-signal")).model_choices.video).toEqual(other);

  // Not the project's own any more: listed after the others, where it can't be chosen.
  await page.getByRole("link", { name: "Edit film" }).click();
  await expect(video.locator("option:checked")).toHaveText("old-video (gone), not offered any more");
  const keyless = video.locator("option", { hasText: "keyed-video" });
  await expect(keyless).toHaveText(KEYLESS);
  await expect(keyless).toHaveAttribute("disabled", "");
});

test("a model that can't run is no choice when chosen back after a save that failed", async ({ page, request }) => {
  const call = await keylessVideo(request);
  await openEditor(page);
  const video = page.getByRole("region", { name: "Models" }).getByLabel(/^Video/);
  await video.selectOption("fake/fake-video");
  await request.post(`${API_URL}/__fail-model/video`);
  await page.getByRole("button", { name: "Save changes" }).click();
  await expect(formError(page)).toHaveText("Project 'night-signal' was changed by someone else since it was loaded");
  // A save was sent for the type, and still the option that keeps its own is no model chosen.
  await video.selectOption({ label: KEYLESS });
  await expect(video).toHaveValue("");
  const other = { platform: "gone", model_id: "old-video" };
  await call("PUT", "/projects/night-signal/models/video", { data: other });
  await page.getByRole("button", { name: "Save changes" }).click();
  await expect(page).toHaveURL("/projects/night-signal");
  expect((await call("GET", "/projects/night-signal")).model_choices.video).toEqual(other);
});

test("puts a type's first model back after a save that stopped halfway", async ({ page, request }) => {
  const call = await savedProject(request);
  await openEditor(page);
  const image = page.getByRole("region", { name: "Models" }).getByLabel(/^Image/);
  await image.selectOption("fake/fake-image-wide");
  await request.post(`${API_URL}/__fail-model/keyframe`);
  await page.getByRole("button", { name: "Save changes" }).click();
  await expect(formError(page)).toHaveText(
    "Project 'night-signal' was changed by someone else since it was loaded. Changes before it were saved: reload the " +
      "page to see the project as it is now.",
  );
  expect(await imageModels(call)).toEqual({ ...allImages("fake-image"), reference_image: "fake-image-wide" });
  // The model the form started with, which the reference images no longer have.
  await image.selectOption("fake/fake-image");
  await page.getByRole("button", { name: "Save changes" }).click();
  await expect(page).toHaveURL("/projects/night-signal");
  expect(await imageModels(call)).toEqual(allImages("fake-image"));
});

test("puts a type's first model back when it's chosen during the save that changes it", async ({ page, request }) => {
  const call = await savedProject(request);
  await openEditor(page);
  const image = page.getByRole("region", { name: "Models" }).getByLabel(/^Image/);
  await image.selectOption("fake/fake-image-wide");
  await request.post(`${API_URL}/__fail-model/keyframe`);
  let release = () => {};
  const released = new Promise<void>((resolve) => (release = resolve));
  await page.route("**/projects/night-signal/edit", async (route) => {
    if (route.request().method() === "POST") await released;
    await route.continue();
  });
  const sent = page.waitForRequest((each) => each.method() === "POST" && each.url().endsWith("/edit"));
  await page.getByRole("button", { name: "Save changes" }).click();
  await sent;
  await image.selectOption("fake/fake-image");
  release();
  await expect(formError(page)).toContainText("Changes before it were saved");
  expect(await imageModels(call)).toEqual({ ...allImages("fake-image"), reference_image: "fake-image-wide" });
  await page.getByRole("button", { name: "Save changes" }).click();
  await expect(page).toHaveURL("/projects/night-signal");
  expect(await imageModels(call)).toEqual(allImages("fake-image"));
});

test("a model chosen back is no choice after a failed save that had none for its type", async ({ page, request }) => {
  const call = await savedProject(request);
  await call("PUT", "/projects/night-signal/models/voice", { data: { platform: "fake", model_id: "old-speech" } });
  await openEditor(page);
  const models = page.getByRole("region", { name: "Models" });
  await models.getByLabel(/^Speech/).selectOption("fake/fake-speech");
  await request.post(`${API_URL}/__fail-model/voice`);
  await page.getByRole("button", { name: "Save changes" }).click();
  await expect(formError(page)).toContainText("was changed by someone else");
  const image = models.getByLabel(/^Image/);
  await image.selectOption("fake/fake-image-wide");
  await image.selectOption("fake/fake-image");
  await widenKeyframe(call);
  await page.getByRole("button", { name: "Save changes" }).click();
  await expect(page).toHaveURL("/projects/night-signal");
  expect(await imageModels(call)).toEqual({ ...allImages("fake-image"), keyframe: "fake-image-wide" });
});

test("a model chosen back is no choice, so a step changed elsewhere keeps its model", async ({ page, request }) => {
  const call = await savedProject(request);
  await openEditor(page);
  const image = page.getByRole("region", { name: "Models" }).getByLabel(/^Image/);
  await image.selectOption("fake/fake-image-wide");
  await image.selectOption("fake/fake-image");
  // As the take panel does, in another tab.
  await widenKeyframe(call);
  await page.getByLabel(/^Title/).fill("Night Signals");
  await page.getByRole("button", { name: "Save changes" }).click();
  await expect(page).toHaveURL("/projects/night-signal");
  expect((await apiState(request)).projects[0].title).toBe("Night Signals");
  expect(await imageModels(call)).toEqual({ ...allImages("fake-image"), keyframe: "fake-image-wide" });
});

test("the aspect ratio that another model can't make is back with the model that can", async ({ page, request }) => {
  const call = await savedProject(request);
  await call("PATCH", "/projects/night-signal", { data: { aspect_ratio: "1:1" } });
  await openEditor(page);
  const image = page.getByRole("region", { name: "Models" }).getByLabel(/^Image/);
  const ratio = page.getByLabel("Aspect ratio");
  await image.selectOption("fake/fake-image-wide");
  await expect(ratio).toHaveValue("16:9");
  await image.selectOption("fake/fake-image");
  await expect(ratio).toHaveValue("1:1");
  expect(await asksBeforeLeaving(page)).toBe(false);
});

test("saves the aspect ratio shown, not one the model chosen can't make", async ({ page, request }) => {
  const call = await savedProject(request);
  await call("PATCH", "/projects/night-signal", { data: { aspect_ratio: "1:1" } });
  await openEditor(page);
  await page.getByRole("region", { name: "Models" }).getByLabel(/^Image/).selectOption("fake/fake-image-wide");
  await expect(page.getByLabel("Aspect ratio")).toHaveValue("16:9");
  await page.getByRole("button", { name: "Save changes" }).click();
  await expect(page).toHaveURL("/projects/night-signal");
  expect((await call("GET", "/projects/night-signal")).aspect_ratio).toBe("16:9");
});

test("an aspect ratio picked since the one saved stays when models are chosen back", async ({ page, request }) => {
  const call = await savedProject(request);
  await call("PATCH", "/projects/night-signal", { data: { aspect_ratio: "1:1" } });
  await openEditor(page);
  const models = page.getByRole("region", { name: "Models" });
  const ratio = page.getByLabel("Aspect ratio");
  await models.getByLabel(/^Image/).selectOption("fake/fake-image-wide");
  await expect(ratio).toHaveValue("16:9");
  await models.getByLabel(/^Image/).selectOption("fake/fake-image");
  await ratio.selectOption("16:9");
  await models.getByLabel(/^Image/).selectOption("fake/fake-image-wide");
  await models.getByLabel(/^Image/).selectOption("fake/fake-image");
  await expect(ratio).toHaveValue("16:9");
  await page.getByRole("button", { name: "Save changes" }).click();
  await expect(page).toHaveURL("/projects/night-signal");
  expect((await call("GET", "/projects/night-signal")).aspect_ratio).toBe("16:9");
});

test("the edit form is as it was saved once its models are chosen back", async ({ page, request }) => {
  const call = await savedProject(request);
  await widenKeyframe(call);
  // A ratio that the keyframe's model can't make.
  await call("PATCH", "/projects/night-signal", { data: { aspect_ratio: "1:1" } });
  await openEditor(page);
  const models = page.getByRole("region", { name: "Models" });
  const image = models.getByLabel(/^Image/);
  const ratio = page.getByLabel("Aspect ratio");
  await expect(ratio.locator("option")).toHaveText(["1:1", "16:9"]);
  await models.getByLabel(/^Speech/).selectOption("other/basic-speech");
  await expect(ratio).toHaveValue("1:1");
  await image.selectOption("fake/fake-image");
  await expect(ratio.locator("option")).toHaveText(["16:9", "1:1"]);
  await expect(ratio).toHaveValue("1:1");

  await image.selectOption({ label: "Each step keeps its own" });
  await models.getByLabel(/^Speech/).selectOption("fake/fake-speech");
  await expect(ratio).toHaveValue("1:1");
  await expect(image.locator("option:checked")).toHaveText("Each step keeps its own");
  expect(await asksBeforeLeaving(page)).toBe(false);
});

test("the edit form doesn't ask before leaving as it was saved", async ({ page, request }) => {
  await savedProject(request);
  await openEditor(page);
  await expect(page.getByLabel(/^Title/)).toHaveValue("Night Signal");
  expect(await asksBeforeLeaving(page)).toBe(false);
});

test("the edit form asks before leaving with a new image", async ({ page, request }) => {
  await savedProject(request);
  await openEditor(page);
  const mara = page.getByRole("group", { name: "Character 1" });
  const file = { name: "new.png", mimeType: "image/png", buffer: await png() };
  await mara.locator('input[type=file][accept*="image"]').first().setInputFiles(file);
  await expect(mara.getByRole("img", { name: "Preview of new.png" })).toBeVisible();
  expect(await asksBeforeLeaving(page)).toBe(true);
});

test("the edit form's cancel asks first, and leaving goes back to the project", async ({ page, request }) => {
  await savedProject(request);
  await openEditor(page);
  await page.getByLabel(/^Title/).fill("Night Signals");
  await page.getByRole("link", { name: "Cancel" }).click();
  const asked = page.getByRole("dialog", { name: "Leave without saving?" });
  await expect(asked).toContainText("Your changes aren't saved");
  await asked.getByRole("button", { name: "Leave" }).click();
  await expect(page).toHaveURL("/projects/night-signal");
  expect((await apiState(request)).projects[0].title).toBe("Night Signal");
});

test("the app bar's links and the Models hint's ask before leaving the edit form with a change", async ({
  page,
  request,
}) => {
  await savedProject(request);
  await openEditor(page);
  const bar = page.getByRole("banner");
  const asked = page.getByRole("dialog", { name: "Leave without saving?" });
  await page.getByLabel(/^Title/).fill("Night Signals");
  await page.getByRole("region", { name: "Models" }).getByRole("link", { name: "Settings" }).click();
  await expect(asked).toContainText("Your changes aren't saved: leaving loses what's filled in here.");
  await asked.getByRole("button", { name: "Keep editing" }).click();
  await expect(page.getByLabel(/^Title/)).toHaveValue("Night Signals");
  await bar.getByRole("link", { name: "Mythra" }).click();
  await asked.getByRole("button", { name: "Leave" }).click();
  await expect(page).toHaveURL("/");
  expect((await apiState(request)).projects[0].title).toBe("Night Signal");

  // As it was saved, it's left at once.
  await page.goto("/projects/night-signal/edit");
  await expect(page.getByLabel(/^Title/)).toHaveValue("Night Signal");
  await bar.getByRole("link", { name: "Settings" }).click();
  await expect(page).toHaveURL("/settings");
});

test("the edit form doesn't ask before leaving once the changes are saved", async ({ page, request }) => {
  await savedProject(request);
  await openEditor(page);
  await page.getByLabel(/^Title/).fill("Night Signals");
  await page.getByRole("button", { name: "Save changes" }).click();
  await expect(page).toHaveURL("/projects/night-signal");
  await expect(page.getByRole("heading", { name: "Night Signals", level: 1 })).toBeVisible();
  expect(await asksBeforeLeaving(page)).toBe(false);
});

test("a project that isn't there isn't found", async ({ page }) => {
  await logIn(page, "alice", ALICE_PASSWORD);
  await expect(page).toHaveURL("/");
  for (const path of ["/projects/nowhere/edit", "/projects/nowhere", "/projects/nowhere/scenes/1"]) {
    await page.goto(path);
    await expect(page.getByText("This page could not be found.")).toBeVisible();
  }
});

/** Makes the fake API refuse reference image uploads from now on, keeping its projects. */
async function resetApiUploads(request: APIRequestContext) {
  await request.post(`${API_URL}/__fail-uploads`);
}
