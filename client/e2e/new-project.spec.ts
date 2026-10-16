import { expect, test, type Page } from "@playwright/test";
import sharp from "sharp";

import { ALICE_PASSWORD, apiState, formError, GENERATED, logIn, resetApi } from "./helpers";

test.beforeEach(async ({ request }) => {
  await resetApi(request);
});

/** A tiny image to choose in a file input, made fresh so the tests have no binary fixtures. */
async function image(name: string, format: "png" | "jpeg") {
  const buffer = await sharp({ create: { width: 8, height: 8, channels: 3, background: "#3050c0" } })
    .toFormat(format)
    .toBuffer();
  return { name, mimeType: `image/${format}`, buffer };
}

async function openForm(page: Page) {
  await logIn(page, "alice", ALICE_PASSWORD);
  await expect(page).toHaveURL("/");
  await page.goto("/projects/new");
  await expect(page.getByRole("heading", { name: "New project" })).toBeVisible();
}

async function fillProject(page: Page, title = "Night Signal") {
  await page.getByLabel("Title").fill(title);
  await page.getByLabel("Premise").fill("A lighthouse keeper hears from a ship that sank decades ago.");
}

/** Adds a character or location and fills it in; returns its fieldset. */
async function addEntry(page: Page, kind: "Character" | "Location", name: string, description = "") {
  await page.getByRole("button", { name: `Add ${kind.toLowerCase()}` }).click();
  const entries = page.getByRole("group", { name: new RegExp(`^${kind} \\d+$`) });
  const entry = entries.last();
  await entry.getByLabel("Name").fill(name);
  await entry.getByLabel("Description").fill(description);
  return entry;
}

test("creates the project with its characters, locations and images, then goes home", async ({ page, request }) => {
  await openForm(page);
  await fillProject(page);
  await page.getByLabel("Style").fill("Muted film look");
  // Only the ratios both default models can make.
  await expect(page.getByLabel("Aspect ratio").locator("option")).toHaveText(["16:9", "1:1"]);
  await page.getByLabel("Aspect ratio").selectOption("1:1");

  const mara = await addEntry(page, "Character", "Mara Voss", "A weary keeper");
  await mara.locator("input[type=file]").setInputFiles(await image("mara.jpg", "jpeg"));
  await expect(mara.getByRole("img", { name: "Preview of mara.jpg" })).toBeVisible();
  await addEntry(page, "Character", "The Captain");
  const tower = await addEntry(page, "Location", "Lighthouse", "A white tower on a black rock");
  await tower.locator("input[type=file]").setInputFiles(await image("tower.png", "png"));

  await page.getByRole("button", { name: "Create project" }).click();
  await expect(page).toHaveURL("/");

  const { projects } = await apiState(request);
  expect(projects).toEqual([
    {
      id: "night-signal",
      title: "Night Signal",
      premise: "A lighthouse keeper hears from a ship that sank decades ago.",
      style: "Muted film look",
      aspect_ratio: "1:1",
      characters: [
        { id: "mara_voss", name: "Mara Voss", description: "A weary keeper" },
        { id: "the_captain", name: "The Captain", description: "" },
      ],
      locations: [{ id: "lighthouse", name: "Lighthouse", description: "A white tower on a black rock" }],
      // The JPEG arrives as a PNG, like every reference image the API stores.
      images: {
        "character/mara_voss": { bytes: expect.any(Number), png: true },
        "location/lighthouse": { bytes: expect.any(Number), png: true },
      },
    },
  ]);
});

test("says what's missing before sending anything", async ({ page, request }) => {
  await openForm(page);
  await page.getByRole("button", { name: "Create project" }).click();
  await expect(formError(page)).toHaveText("Give the project a title");

  await fillProject(page);
  await addEntry(page, "Character", "Anna Lee");
  await addEntry(page, "Character", "anna-lee");
  await page.getByRole("button", { name: "Create project" }).click();
  await expect(formError(page)).toHaveText('Characters "Anna Lee" and "anna-lee" are too alike: give them different names');
  expect((await apiState(request)).projects).toEqual([]);
});

test("refuses images that are too large or of another kind as soon as they're chosen", async ({ page }) => {
  await openForm(page);
  const mara = await addEntry(page, "Character", "Mara");
  const input = mara.locator("input[type=file]");

  await input.setInputFiles({ name: "huge.png", mimeType: "image/png", buffer: Buffer.alloc(10 * 1024 * 1024 + 1) });
  await expect(mara.getByRole("alert")).toHaveText("huge.png is larger than 10 MB");
  await input.setInputFiles({ name: "anim.gif", mimeType: "image/gif", buffer: Buffer.from("GIF89a") });
  await expect(mara.getByRole("alert")).toHaveText("anim.gif isn't a PNG, JPEG or WebP image");
  await expect(mara.getByText("No image")).toBeVisible();

  await input.setInputFiles(await image("mara.png", "png"));
  await expect(mara.getByRole("alert")).toHaveCount(0);
  await expect(mara.getByRole("img", { name: "Preview of mara.png" })).toBeVisible();
});

test("removes characters and images", async ({ page }) => {
  await openForm(page);
  await addEntry(page, "Character", "Mara");
  const captain = await addEntry(page, "Character", "The Captain");
  await captain.locator("input[type=file]").setInputFiles(await image("captain.png", "png"));

  await page.getByRole("group", { name: "Character 1" }).getByRole("button", { name: "Remove character" }).click();
  const only = page.getByRole("group", { name: /^Character \d+$/ });
  await expect(only).toHaveCount(1);
  await expect(only.getByLabel("Name")).toHaveValue("The Captain");

  await only.getByRole("button", { name: "Remove image" }).click();
  await expect(only.getByText("No image")).toBeVisible();
});

test("when the API refuses part of the project, it's removed and the form keeps everything", async ({ page, request }) => {
  await resetApi(request, { failUploads: true });
  await openForm(page);
  await fillProject(page);
  const mara = await addEntry(page, "Character", "Mara Voss");
  await mara.locator("input[type=file]").setInputFiles(await image("mara.png", "png"));

  await page.getByRole("button", { name: "Create project" }).click();
  await expect(formError(page)).toHaveText("Can't upload reference_image for the asset yet");
  await expect(page).toHaveURL("/projects/new");
  await expect(page.getByLabel("Title")).toHaveValue("Night Signal");
  await expect(mara.getByLabel("Name")).toHaveValue("Mara Voss");
  await expect(mara.getByRole("img", { name: "Preview of mara.png" })).toBeVisible();

  expect(await apiState(request)).toEqual({ projects: [], deletedProjects: ["night-signal"] });
});

test("shows the API's reason when the project already exists", async ({ page }) => {
  await openForm(page);
  await fillProject(page);
  await page.getByRole("button", { name: "Create project" }).click();
  await expect(page).toHaveURL("/");

  await page.goto("/projects/new");
  await fillProject(page, "night signal!");
  await page.getByRole("button", { name: "Create project" }).click();
  await expect(formError(page)).toHaveText("Project 'night-signal' already exists");
});

test("cancel goes home without creating anything", async ({ page, request }) => {
  await openForm(page);
  await fillProject(page);
  await page.getByRole("link", { name: "Cancel" }).click();
  await expect(page).toHaveURL("/");
  expect((await apiState(request)).projects).toEqual([]);
});

test("needs a user who chose their own password", async ({ page }) => {
  await page.goto("/projects/new");
  await expect(page).toHaveURL("/login");
  await logIn(page, "mythra", GENERATED);
  await page.goto("/projects/new");
  await expect(page).toHaveURL("/change-password");
});
