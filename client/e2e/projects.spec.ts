import { expect, test, type APIRequestContext, type Page } from "@playwright/test";
import sharp from "sharp";

import { ALICE_PASSWORD, apiState, asAlice, asksBeforeLeaving, formError, logIn, resetApi } from "./helpers";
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
 * old notes.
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
    ...{ kind, id, image: null, as_kind: null, scenes },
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
