import { expect, test, type APIRequestContext, type Page } from "@playwright/test";
import sharp from "sharp";

import { ALICE_PASSWORD, apiState, formError, logIn, resetApi } from "./helpers";
import { API_URL } from "./servers";

test.beforeEach(async ({ request }) => {
  await resetApi(request);
});

/** A small PNG, made fresh so the tests have no binary fixtures. */
const png = () =>
  sharp({ create: { width: 8, height: 8, channels: 3, background: "#3050c0" } })
    .png()
    .toBuffer();

type Body = Pick<NonNullable<Parameters<APIRequestContext["fetch"]>[1]>, "data" | "multipart">;

/** Calls the fake API as alice, to set up a project as if it had been made earlier. */
async function asAlice(request: APIRequestContext) {
  const login = await request.post(`${API_URL}/auth/login`, { data: { username: "alice", password: ALICE_PASSWORD } });
  const headers = { Authorization: `Bearer ${(await login.json()).token}` };
  return async (method: "POST" | "PUT", path: string, body: Body) => {
    const response = await request.fetch(`${API_URL}${path}`, { method, headers, ...body });
    expect(response.ok(), `${method} ${path}`).toBe(true);
    return response.status() === 204 ? null : response.json();
  };
}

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
  await expect(page).toHaveURL("/projects/night-signal/edit");
}

test("an empty home page offers to start a project", async ({ page }) => {
  await logIn(page, "alice", ALICE_PASSWORD);
  await expect(page.getByRole("heading", { name: "No projects yet" })).toBeVisible();
  await page.getByRole("link", { name: "New project" }).click();
  await expect(page).toHaveURL("/projects/new");
});

test("lists the projects newest first, each leading to its edit page", async ({ page, request }) => {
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
  await expect(page).toHaveURL("/projects/night-signal/edit");
  await expect(page.getByRole("heading", { name: "Night Signal", level: 1 })).toBeVisible();
});

test("shows the project as saved, with what can't change left out", async ({ page, request }) => {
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
  // Saved entries and their images can't be deleted.
  await expect(mara.getByRole("button", { name: "Remove character" })).toHaveCount(0);
  await expect(mara.getByRole("button", { name: "Remove image 2" })).toHaveCount(0);
  await mara.getByRole("button", { name: "Show voices" }).click();
  await expect(mara.getByRole("combobox", { name: /^Voice/ })).toHaveValue("gravel");

  const theme = page.getByRole("group", { name: "Track 1" });
  await expect(theme.getByLabel("Kind")).toBeDisabled();
  await expect(theme.getByLabel("Belongs to")).toHaveValue(/^character\./);
  await expect(theme.getByRole("group", { name: "Saved audio" })).toBeVisible();
  await expect(theme.getByRole("button", { name: "Generate audio" })).toHaveCount(0);
  await expect(page.getByRole("group", { name: "Document 2" }).getByLabel("Name")).toHaveValue("Old notes");

  // A new entry can be removed again.
  await page.getByRole("button", { name: "Add character" }).click();
  await expect(page.getByRole("group", { name: "Character 2" }).getByRole("button", { name: "Remove character" })).toBeVisible();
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
  await expect(page).toHaveURL("/");
  await expect(page.getByRole("link", { name: /Night Signals/ })).toBeVisible();

  const [project] = (await apiState(request)).projects;
  expect(project.title).toBe("Night Signals");
  expect(project.characters).toEqual([{ id: "mara", name: "Mara", description: "A weary keeper" }]);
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

test("a project that isn't there isn't found", async ({ page }) => {
  await logIn(page, "alice", ALICE_PASSWORD);
  await expect(page).toHaveURL("/");
  await page.goto("/projects/nowhere/edit");
  await expect(page.getByText("This page could not be found.")).toBeVisible();
});

/** Makes the fake API refuse reference image uploads from now on, keeping its projects. */
async function resetApiUploads(request: APIRequestContext) {
  await request.post(`${API_URL}/__fail-uploads`);
}
