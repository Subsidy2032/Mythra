import { expect, test, type Locator, type Page } from "@playwright/test";
import sharp from "sharp";

import { ALICE_PASSWORD, apiState, asAlice, asksBeforeLeaving, formError, GENERATED, leaveAndComeBack, logIn, resetApi } from "./helpers";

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

// The default model of each type the fake API offers, as the form sends them when none is changed.
const DEFAULT_MODELS = {
  image: { platform: "fake", model_id: "fake-image" },
  video: { platform: "fake", model_id: "fake-video" },
  speech: { platform: "fake", model_id: "fake-speech" },
  music: { platform: "fake", model_id: "fake-music" },
  sound: { platform: "fake", model_id: "fake-sound" },
};
// A new project's seeds: one for each model type, picked at random by the page.
const ANY_SEEDS = Object.fromEntries(
  ["text", "image", "video", "speech", "music", "lipsync", "sound"].map((type) => [type, expect.any(Number)]),
);

async function openForm(page: Page) {
  await logIn(page, "alice", ALICE_PASSWORD);
  await expect(page).toHaveURL("/");
  await page.goto("/new-project");
  await expect(page.getByRole("heading", { name: "New project" })).toBeVisible();
}

// Fields are found by the start of their label, since each one's "Suggest <field>" button has the name too.
async function fillProject(page: Page, title = "Night Signal") {
  await page.getByLabel(/^Title/).fill(title);
  await page.getByLabel(/^Premise/).fill("A lighthouse keeper hears from a ship that sank decades ago.");
}

// A character has two file inputs: its reference image and a recording to clone its voice from.
const imageInput = (entry: Locator) => entry.locator('input[type=file][accept*="image"]');
const recordingInput = (speaker: Locator) => speaker.getByLabel("Clone from a recording");

/** Adds a character or location and fills it in; returns its fieldset. */
async function addEntry(page: Page, kind: "Character" | "Location" | "Prop", name: string, description = "") {
  await page.getByRole("button", { name: `Add ${kind.toLowerCase()}` }).click();
  const entries = page.getByRole("group", { name: new RegExp(`^${kind} \\d+$`) });
  const entry = entries.last();
  await entry.getByLabel(/^Name/).fill(name);
  await entry.getByLabel(/^Description/).fill(description);
  return entry;
}

test("creates the project with its characters, locations and images, then goes home", async ({ page, request }) => {
  await openForm(page);
  await fillProject(page);
  await page.getByLabel(/^Style/).fill("Muted film look");
  // Only the ratios both default models can make.
  await expect(page.getByLabel("Aspect ratio").locator("option")).toHaveText(["16:9", "1:1"]);
  await page.getByLabel("Aspect ratio").selectOption("1:1");
  await expect(page.getByLabel(/^Where it will play/)).toHaveValue("web");
  await page.getByLabel(/^Where it will play/).selectOption({ label: "TV in Europe (EBU R128) (\u221223 LUFS)" });

  const mara = await addEntry(page, "Character", "Mara Voss", "A weary keeper");
  await imageInput(mara).setInputFiles(await image("mara.jpg", "jpeg"));
  await expect(mara.getByRole("img", { name: "Preview of mara.jpg" })).toBeVisible();
  await addEntry(page, "Character", "The Captain");
  const tower = await addEntry(page, "Location", "Lighthouse", "A white tower on a black rock");
  await imageInput(tower).setInputFiles(await image("tower.png", "png"));

  await page.getByRole("button", { name: "Create project" }).click();
  await expect(page).toHaveURL(/\/projects\/[\w-]+$/);

  const { projects } = await apiState(request);
  expect(projects).toEqual([
    {
      id: "night-signal",
      title: "Night Signal",
      premise: "A lighthouse keeper hears from a ship that sank decades ago.",
      style: "Muted film look",
      aspect_ratio: "1:1",
      loudness: "ebu_r128",
      models: DEFAULT_MODELS,
      seeds: ANY_SEEDS,
      // The default workflow, with its choices' defaults.
      workflow: "film",
      workflowChoices: { effects: "separate", staging: "script" },
      characters: [
        { id: "mara_voss", name: "Mara Voss", description: "A weary keeper", seed: null },
        { id: "the_captain", name: "The Captain", description: "", seed: null },
      ],
      locations: [{ id: "lighthouse", name: "Lighthouse", description: "A white tower on a black rock", seed: null }],
      props: [],
      tracks: [],
      graphics: [],
      documents: [],
      rules: [],
      // None chosen: the default voice speaks.
      voices: {},
      voiceSamples: {},
      extraImages: {},
      // The JPEG arrives as a PNG, like every reference image the API stores.
      images: {
        "character/mara_voss": { bytes: expect.any(Number), png: true },
        "location/lighthouse": { bytes: expect.any(Number), png: true },
      },
    },
  ]);
});

test("creates a project whose title and names are in another script", async ({ page, request }) => {
  await openForm(page);
  await fillProject(page, "לילה");
  const dana = await addEntry(page, "Character", "דנה", "A weary keeper");
  await imageInput(dana).setInputFiles(await image("dana.png", "png"));
  await addEntry(page, "Character", "יוסי");

  await page.getByRole("button", { name: "Create project" }).click();
  await expect(page).toHaveURL(/\/projects\/project-[0-9a-f]{6}$/);
  await expect(page.getByRole("heading", { name: "לילה", level: 1 })).toBeVisible();

  const [project] = (await apiState(request)).projects;
  expect(project.title).toBe("לילה");
  expect(project.characters.map(({ name }: { name: string }) => name)).toEqual(["דנה", "יוסי"]);
  const [first, second] = project.characters.map(({ id }: { id: string }) => id);
  expect(first).not.toBe(second);
  expect(project.images).toEqual({ [`character/${first}`]: { bytes: expect.any(Number), png: true } });
});

test("chooses the project's workflow and its options, which say what the options mean", async ({ page, request }) => {
  await openForm(page);
  await fillProject(page);
  const workflow = page.getByRole("region", { name: "Workflow" });
  await expect(workflow.getByLabel("Kind of project")).toHaveValue("film");
  await expect(workflow).toContainText("Each can be redone and edited on its own.");
  await workflow.getByLabel("Sound effects").selectOption({ label: "Made with the video" });
  await expect(workflow).toContainText("Part of the clip's sound.");

  await page.getByRole("button", { name: "Create project" }).click();
  await expect(page).toHaveURL(/\/projects\/[\w-]+$/);
  const [project] = (await apiState(request)).projects;
  expect([project.workflow, project.workflowChoices]).toEqual(["film", { effects: "video", staging: "script" }]);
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
  const input = imageInput(mara);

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
  await imageInput(captain).setInputFiles(await image("captain.png", "png"));

  await page.getByRole("group", { name: "Character 1" }).getByRole("button", { name: "Remove character" }).click();
  const only = page.getByRole("group", { name: /^Character \d+$/ });
  await expect(only).toHaveCount(1);
  await expect(only.getByLabel(/^Name/)).toHaveValue("The Captain");

  await only.getByRole("button", { name: "Remove image" }).click();
  await expect(only.getByText("No image")).toBeVisible();
});

test("when the API refuses part of the project, it's removed and the form keeps everything", async ({ page, request }) => {
  await resetApi(request, { failUploads: true });
  await openForm(page);
  await fillProject(page);
  const mara = await addEntry(page, "Character", "Mara Voss");
  await imageInput(mara).setInputFiles(await image("mara.png", "png"));

  await page.getByRole("button", { name: "Create project" }).click();
  await expect(formError(page)).toHaveText("Can't upload reference_image for the asset yet");
  await expect(page).toHaveURL("/new-project");
  await expect(page.getByLabel(/^Title/)).toHaveValue("Night Signal");
  await expect(mara.getByLabel(/^Name/)).toHaveValue("Mara Voss");
  await expect(mara.getByRole("img", { name: "Preview of mara.png" })).toBeVisible();

  expect(await apiState(request)).toMatchObject({ projects: [], trashedProjects: [], deletedProjects: ["night-signal"] });
});

test("shows the API's reason when the project already exists", async ({ page }) => {
  await openForm(page);
  await fillProject(page);
  await page.getByRole("button", { name: "Create project" }).click();
  await expect(page).toHaveURL(/\/projects\/[\w-]+$/);

  await page.goto("/new-project");
  await fillProject(page, "night signal!");
  await page.getByRole("button", { name: "Create project" }).click();
  await expect(formError(page)).toHaveText("Project 'Night Signal' already exists");
});

test("cancel asks first, then goes home without creating anything", async ({ page, request }) => {
  await openForm(page);
  await fillProject(page);
  const asked = page.getByRole("dialog", { name: "Leave without saving?" });
  await page.getByRole("link", { name: "Cancel" }).click();
  await expect(asked).toContainText("The project isn't created yet");
  await asked.getByRole("button", { name: "Keep editing" }).click();
  await expect(asked).toBeHidden();
  await expect(page).toHaveURL("/new-project");
  await expect(page.getByLabel(/^Title/)).toHaveValue("Night Signal");

  await page.getByRole("link", { name: "Cancel" }).click();
  await asked.getByRole("button", { name: "Leave" }).click();
  await expect(page).toHaveURL("/");
  expect((await apiState(request)).projects).toEqual([]);
});

test("cancel on an untouched form goes home at once", async ({ page }) => {
  await openForm(page);
  await page.getByRole("link", { name: "Cancel" }).click();
  await expect(page).toHaveURL("/");
});

/** The links out of the form's page besides Cancel: the app bar's, and the Settings link in the Models hint. */
const waysOut = (page: Page) => [
  { link: page.getByRole("banner").getByRole("link", { name: "Mythra" }), leadsTo: "/" },
  { link: page.getByRole("banner").getByRole("link", { name: "Settings" }), leadsTo: "/settings" },
  {
    link: page.getByRole("region", { name: "Models" }).getByRole("link", { name: "Settings" }),
    leadsTo: "/settings#api-keys",
  },
];

test("the app bar's links and the Models hint's ask first, as cancel does", async ({ page }) => {
  await openForm(page);
  await fillProject(page);
  const asked = page.getByRole("dialog", { name: "Leave without saving?" });
  for (const { link } of waysOut(page)) {
    await link.click();
    await expect(asked).toContainText("The project isn't created yet: leaving loses what's filled in here.");
    await asked.getByRole("button", { name: "Keep editing" }).click();
    await expect(asked).toBeHidden();
    await expect(page).toHaveURL("/new-project");
    await expect(page.getByLabel(/^Title/)).toHaveValue("Night Signal");
  }
});

test("leaving by them goes where each leads, and creates nothing", async ({ page, request }) => {
  await openForm(page);
  for (const { link, leadsTo } of waysOut(page)) {
    await page.goto("/new-project");
    await fillProject(page);
    await link.click();
    await page.getByRole("dialog", { name: "Leave without saving?" }).getByRole("button", { name: "Leave" }).click();
    await expect(page).toHaveURL(leadsTo);
  }
  expect((await apiState(request)).projects).toEqual([]);
});

test("they leave an untouched form at once", async ({ page }) => {
  await openForm(page);
  for (const { link, leadsTo } of waysOut(page)) {
    await page.goto("/new-project");
    await link.click();
    await expect(page).toHaveURL(leadsTo);
  }
});

test("the app bar says that a suggestion not used yet would cost again to make", async ({ page }) => {
  await openForm(page);
  await page.getByLabel(/^Premise/).fill("A keeper.");
  await page.getByRole("button", { name: "Suggest style" }).click();
  await expect(page.getByRole("group", { name: "Suggested style" })).toContainText("Suggested style");
  await page.getByRole("banner").getByRole("link", { name: "Mythra" }).click();
  await expect(page.getByRole("dialog", { name: "Leave without saving?" })).toContainText(
    "leaving loses what's filled in here, and suggestions not used yet would cost again to make.",
  );
});

test("a question asked while the project is being created goes with the form", async ({ page }) => {
  await openForm(page);
  await fillProject(page);
  // The save is held until the question has been asked.
  let release = () => {};
  const held = new Promise<void>((resolve) => (release = resolve));
  await page.route("**/new-project", async (route) => {
    if (route.request().method() === "POST") await held;
    await route.continue();
  });
  await page.getByRole("button", { name: "Create project" }).click();
  await page.getByRole("banner").getByRole("link", { name: "Mythra" }).click();
  const asked = page.getByRole("dialog", { name: "Leave without saving?" });
  await expect(asked).toContainText("still being created");
  release();
  await expect(page).toHaveURL("/projects/night-signal");
  await expect(asked).toHaveCount(0);
  // Nothing is unsaved any more, so the app bar just goes.
  await page.getByRole("banner").getByRole("link", { name: "Mythra" }).click();
  await expect(page).toHaveURL("/");
});

test("doesn't ask before leaving an untouched form", async ({ page }) => {
  await openForm(page);
  expect(await asksBeforeLeaving(page)).toBe(false);
});

test("asks before leaving once something is filled in", async ({ page }) => {
  await openForm(page);
  await fillProject(page);
  expect(await asksBeforeLeaving(page)).toBe(true);
});

test("asks before leaving a suggestion that isn't used yet, since it was paid for", async ({ page }) => {
  await openForm(page);
  await page.getByRole("button", { name: "Suggest style" }).click();
  await expect(page.getByRole("group", { name: "Suggested style" })).toContainText("Suggested style");
  expect(await asksBeforeLeaving(page)).toBe(true);
});

test("asks before leaving a suggestion still being made", async ({ page }) => {
  await openForm(page);
  // Its request never gets an answer, so it's being made until the page is left.
  await page.route("**/new-project", (route) => (route.request().method() === "POST" ? undefined : route.continue()));
  await page.getByRole("button", { name: "Suggest style" }).click();
  await expect(page.getByRole("button", { name: "Suggesting style" })).toBeVisible();
  expect(await asksBeforeLeaving(page)).toBe(true);
});

test("cancel says a project still being created is, rather than lost", async ({ page }) => {
  await openForm(page);
  await fillProject(page);
  await page.route("**/new-project", (route) => (route.request().method() === "POST" ? undefined : route.continue()));
  await page.getByRole("button", { name: "Create project" }).click();
  await expect(page.getByRole("button", { name: "Creating…" })).toBeVisible();
  await page.getByRole("link", { name: "Cancel" }).click();
  await expect(page.getByRole("dialog", { name: "Leave without saving?" })).toContainText("still being created");
});

test("doesn't ask before leaving once a suggestion is dismissed", async ({ page }) => {
  await openForm(page);
  await page.getByRole("button", { name: "Suggest style" }).click();
  const suggested = page.getByRole("group", { name: "Suggested style" });
  await suggested.getByRole("button", { name: "Dismiss" }).click();
  await expect(suggested).toHaveCount(0);
  expect(await asksBeforeLeaving(page)).toBe(false);
});

test("doesn't ask before leaving once the project is created", async ({ page }) => {
  await openForm(page);
  await fillProject(page);
  await page.getByRole("button", { name: "Create project" }).click();
  await expect(page).toHaveURL("/projects/night-signal");
  await expect(page.getByRole("heading", { name: "Night Signal", level: 1 })).toBeVisible();
  expect(await asksBeforeLeaving(page)).toBe(false);
});

test("the form starts afresh on Back, showing only what it uses", async ({ page }) => {
  await openForm(page);
  await fillProject(page);
  const image = page.getByRole("region", { name: "Models" }).getByLabel(/^Image/);
  await expect(image).toHaveValue("fake/fake-image");
  await image.selectOption("fake/fake-image-wide");
  const playing = page.getByLabel(/^Where it will play/);
  await playing.selectOption("ebu_r128");

  await leaveAndComeBack(page, image);
  await expect(page.getByLabel(/^Title/)).toHaveValue("");
  await expect(page.getByLabel(/^Premise/)).toHaveValue("");
  await expect(image).toHaveValue("fake/fake-image");
  await expect(playing).toHaveValue("web");
});

test("suggests a field from the form as it is, to use or dismiss", async ({ page, request }) => {
  await openForm(page);
  await fillProject(page);
  await addEntry(page, "Character", "Mara Voss", "A weary keeper");

  await page.getByRole("button", { name: "Suggest style" }).click();
  const suggested = page.getByRole("group", { name: "Suggested style" });
  await expect(suggested).toContainText("Suggested style");
  await suggested.getByRole("button", { name: "Use" }).click();
  await expect(page.getByLabel(/^Style/)).toHaveValue("Suggested style");
  await expect(suggested).toHaveCount(0);

  await page.getByRole("button", { name: "Suggest title" }).click();
  await page.getByRole("group", { name: "Suggested title" }).getByRole("button", { name: "Dismiss" }).click();
  await expect(page.getByLabel(/^Title/)).toHaveValue("Night Signal");

  const { suggestions } = await apiState(request);
  expect(suggestions[0]).toEqual({
    field: "style",
    draft: {
      title: "Night Signal",
      premise: "A lighthouse keeper hears from a ship that sank decades ago.",
      style: "",
      aspect_ratio: "16:9",
      characters: [{ name: "Mara Voss", description: "A weary keeper", voice: "" }],
      locations: [],
      props: [],
      tracks: [],
      documents: [],
      narrator_voice: "",
    },
    models: DEFAULT_MODELS,
    workflow: "film",
    workflow_choices: { effects: "separate", staging: "script" },
  });
  // The second request has the style that was used.
  expect(suggestions[1].draft.style).toBe("Suggested style");
});

test("suggests a character's fields and reference image", async ({ page, request }) => {
  await openForm(page);
  await fillProject(page);
  await addEntry(page, "Character", "Mara Voss");
  const captain = await addEntry(page, "Character", "The Captain");

  await captain.getByRole("button", { name: "Suggest description" }).click();
  await captain.getByRole("group", { name: "Suggested description" }).getByRole("button", { name: "Use" }).click();
  await expect(captain.getByLabel(/^Description/)).toHaveValue("Suggested description of character 2");

  await captain.getByRole("button", { name: "Suggest image" }).click();
  await expect(captain.getByRole("img", { name: "Suggested image" })).toBeVisible();
  await captain.getByRole("button", { name: "Use image" }).click();
  await expect(captain.getByRole("img", { name: "Preview of suggested.png" })).toBeVisible();

  await page.getByRole("button", { name: "Create project" }).click();
  await expect(page).toHaveURL(/\/projects\/[\w-]+$/);
  const { projects, suggestions } = await apiState(request);
  expect(projects[0].images).toEqual({ "character/the_captain": { bytes: expect.any(Number), png: true } });
  expect(suggestions.map(({ field, entry }: { field: string; entry: unknown }) => [field, entry])).toEqual([
    ["description", { kind: "character", index: 1 }],
    ["image", { kind: "character", index: 1 }],
  ]);
});

test("opens reference images whole", async ({ page }) => {
  await openForm(page);
  const mara = await addEntry(page, "Character", "Mara Voss", "A weary keeper");

  await mara.getByRole("button", { name: "Suggest image" }).click();
  await mara.getByRole("button", { name: "Enlarge Suggested image" }).click();
  const suggested = page.getByRole("dialog", { name: "Suggested image" });
  await expect(suggested.getByRole("img", { name: "Suggested image" })).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(suggested).toBeHidden();

  await mara.getByRole("button", { name: "Use image" }).click();
  await mara.getByRole("button", { name: "Enlarge Preview of suggested.png" }).click();
  const preview = page.getByRole("dialog", { name: "Preview of suggested.png" });
  await expect(preview).toBeVisible();
  await preview.getByRole("button", { name: "Close" }).click();
  await expect(preview).toBeHidden();

  // A click outside the image, on the backdrop, closes it too.
  await mara.getByRole("button", { name: "Enlarge Preview of suggested.png" }).click();
  await page.mouse.click(5, 5);
  await expect(preview).toBeHidden();
});

test("lists voices once a field asks, for every field, and suggests them from the chosen model", async ({
  page,
  request,
}) => {
  await openForm(page);
  await fillProject(page);
  await addEntry(page, "Character", "Mara Voss", "A weary keeper");
  await addEntry(page, "Character", "The Captain");
  // addEntry's locator is the last character, which is now the Captain.
  const mara = page.getByRole("group", { name: "Character 1" });
  const maraVoice = mara.getByRole("combobox", { name: /^Voice/ });
  await expect(mara.getByRole("group", { name: "Voice" })).toContainText("Default voice");
  expect((await apiState(request)).voiceLists).toEqual([]);

  await mara.getByRole("button", { name: "Show voices" }).click();
  // The speech model's voices, after the platform's default voice.
  await expect(maraVoice.locator("option")).toHaveText(["Default voice (Plain)", "Plain", "Gravel", "Warm"]);
  await expect(maraVoice).toHaveValue("");
  await expect(mara.getByText("A clear, neutral voice")).toBeVisible();

  await mara.getByRole("button", { name: "Suggest voice" }).click();
  const suggested = mara.getByRole("group", { name: "Suggested voice" });
  await expect(suggested).toHaveText(/Gravel: A low, rough older voice/);
  await suggested.getByRole("button", { name: "Use" }).click();
  await expect(maraVoice).toHaveValue("gravel");
  await expect(mara.getByText("A low, rough older voice")).toBeVisible();
  await expect(mara.getByLabel("A sample of Gravel")).toBeAttached();

  // The other fields show the list Mara's asked for, without asking again.
  const captain = page.getByRole("group", { name: "Character 2" });
  await expect(captain.getByRole("combobox", { name: /^Voice/ }).locator("option")).toHaveCount(4);
  const narrator = page.getByRole("region", { name: "Narrator" });
  await narrator.getByRole("button", { name: "Suggest voice" }).click();
  await narrator.getByRole("group", { name: "Suggested voice" }).getByRole("button", { name: "Use" }).click();
  await expect(narrator.getByRole("combobox", { name: /^Voice/ })).toHaveValue("warm");

  await page.getByRole("button", { name: "Create project" }).click();
  await expect(page).toHaveURL(/\/projects\/[\w-]+$/);
  const { projects, suggestions, voiceLists } = await apiState(request);
  // The Captain keeps the default voice.
  expect(projects[0].voices).toEqual({ "character/mara_voss": { fake: "gravel" }, narrator: { fake: "warm" } });
  expect(suggestions.map(({ field, entry }: { field: string; entry: unknown }) => [field, entry])).toEqual([
    ["voice", { kind: "character", index: 0 }],
    ["voice", undefined],
  ]);
  // The narrator's suggestion knew Mara's voice.
  expect(suggestions[1].draft.characters[0].voice).toBe("gravel");
  // Listed once, for every field.
  expect(voiceLists).toEqual(["fake/fake-speech"]);
});

test("plays a voice without a recording by having the model speak a line in it", async ({ page, request }) => {
  await openForm(page);
  const mara = await addEntry(page, "Character", "Mara Voss");

  // The default voice, before any voice is listed.
  await mara.getByRole("button", { name: "Play plain" }).click();
  const plain = mara.getByLabel("A sample of plain");
  await expect(plain).toBeAttached();
  // A real MP3 the browser can play.
  await expect.poll(() => plain.evaluate((audio: HTMLAudioElement) => audio.duration)).toBeGreaterThan(2);

  await mara.getByRole("button", { name: "Show voices" }).click();
  const voice = mara.getByRole("combobox", { name: /^Voice/ });
  await voice.selectOption("warm");
  await mara.getByRole("button", { name: "Play Warm" }).click();
  await expect(mara.getByLabel("A sample of Warm")).toBeAttached();
  // A voice with a recording from its provider plays that instead.
  await voice.selectOption("gravel");
  await expect(mara.getByLabel("A sample of Gravel")).toHaveAttribute("src", "http://127.0.0.1:9/gravel.mp3");
  await expect(mara.getByRole("button", { name: /^Play/ })).toHaveCount(0);

  // Going back to a voice already played doesn't speak it again.
  await voice.selectOption("warm");
  await expect(mara.getByLabel("A sample of Warm")).toBeAttached();
  expect((await apiState(request)).spokenSamples).toEqual(["fake/fake-speech/plain", "fake/fake-speech/warm"]);
});

test("chooses models, which change the aspect ratios and voices on offer", async ({ page, request }) => {
  await openForm(page);
  await fillProject(page);
  const models = page.getByRole("region", { name: "Models" });
  // Only types with a model that can run.
  await expect(models.getByRole("combobox")).toHaveCount(5);
  const image = models.getByLabel(/^Image/);
  await expect(image.locator("option")).toHaveText(["fake-image (fake), default", "fake-image-wide (fake)"]);

  await image.selectOption("fake/fake-image-wide");
  await expect(page.getByLabel("Aspect ratio").locator("option")).toHaveText(["16:9"]);

  await addEntry(page, "Character", "Mara Voss");
  const mara = page.getByRole("group", { name: "Character 1" });
  await mara.getByRole("button", { name: "Show voices" }).click();
  await mara.getByRole("combobox", { name: /^Voice/ }).selectOption("gravel");
  await models.getByLabel(/^Speech/).selectOption("other/basic-speech");
  // Gravel is fake-speech's: the other model's voices have to be listed again, and it can't clone voices.
  await expect(mara.getByRole("group", { name: "Voice" })).toContainText("None chosen yet");
  await expect(mara.getByLabel("Clone from a recording")).toHaveCount(0);

  await page.getByRole("button", { name: "Create project" }).click();
  await expect(formError(page)).toHaveText("Choose a voice for Mara Voss");
  // A suggestion doesn't list the voices; it's shown by name.
  const narrator = page.getByRole("region", { name: "Narrator" });
  await narrator.getByRole("button", { name: "Suggest voice" }).click();
  await narrator.getByRole("group", { name: "Suggested voice" }).getByRole("button", { name: "Use" }).click();
  await expect(narrator.getByRole("group", { name: "Voice" })).toContainText("Basic");
  await mara.getByRole("button", { name: "Show voices" }).click();
  const maraVoice = mara.getByRole("combobox", { name: /^Voice/ });
  await expect(maraVoice.locator("option")).toHaveText(["Choose a voice", "Basic"]);
  await maraVoice.selectOption("basic");
  await expect(narrator.getByRole("combobox", { name: /^Voice/ })).toHaveValue("basic");
  await page.getByRole("button", { name: "Create project" }).click();
  await expect(page).toHaveURL(/\/projects\/[\w-]+$/);

  const { projects, suggestions, voiceLists } = await apiState(request);
  expect(projects[0].aspect_ratio).toBe("16:9");
  expect(projects[0].models).toEqual({
    ...DEFAULT_MODELS,
    image: { platform: "fake", model_id: "fake-image-wide" },
    speech: { platform: "other", model_id: "basic-speech" },
  });
  expect(projects[0].voices).toEqual({ "character/mara_voss": { other: "basic" }, narrator: { other: "basic" } });
  expect(suggestions[0].models.speech).toEqual({ platform: "other", model_id: "basic-speech" });
  expect(voiceLists).toEqual(["fake/fake-speech", "other/basic-speech"]);
});

test("creates the project with models only for the types its workflow uses", async ({ page, request }) => {
  // The default speech model is one no client runs any more, and the default video model has no key: the form chooses
  // another for each, and says so by the selects it shows.
  const call = await asAlice(request);
  await call("PUT", "/settings/default-models/speech", { data: { platform: "gone", model_id: "old-voice" } });
  await call("PUT", "/settings/default-models/video", { data: { platform: "keyed", model_id: "keyed-video" } });
  await openForm(page);
  await fillProject(page);
  const models = page.getByRole("region", { name: "Models" });
  await expect(models).toContainText("The default, old-voice (gone), can't run here, so another is chosen.");

  // A clip whose video makes all its sound uses no speech, music or sound model, so the form shows none of them.
  const workflow = page.getByRole("region", { name: "Workflow" });
  await workflow.getByLabel("Kind of project").selectOption({ label: "Single clip" });
  // The form shows the film, with its "Sound effects", until the API has answered how a clip runs.
  await expect(workflow.getByLabel("Kind of project")).toHaveValue("clip");
  await workflow.getByRole("combobox", { name: "Sound", exact: true }).selectOption({ label: "Made with the video" });
  await expect(models.getByRole("combobox")).toHaveCount(2);
  await expect(models).not.toContainText("old-voice");
  // What it still shows, it still says.
  await expect(models.getByLabel(/^Video/)).toHaveValue("fake/fake-video");
  await expect(models).toContainText("The default, keyed-video (keyed), can't run here, so another is chosen.");

  await page.getByRole("button", { name: "Create project" }).click();
  await expect(page).toHaveURL(/\/projects\/[\w-]+$/);
  // Only what it showed was sent,
  const [project] = (await apiState(request)).projects;
  expect(project.models).toEqual({ image: DEFAULT_MODELS.image, video: DEFAULT_MODELS.video });
  // so the voice step has the default, as the API gives a type left out, not the model the form held for it.
  const saved = await call("GET", "/projects/night-signal");
  expect(saved.model_choices.voice).toEqual({ platform: "gone", model_id: "old-voice" });

  // Once the lines are voiced on their own, the edit form shows the speech model the project has, and says what's wrong.
  await page.goto("/projects/night-signal/edit");
  await workflow.getByRole("combobox", { name: "Sound", exact: true }).selectOption({ label: "Made on its own" });
  await expect(models.getByLabel(/^Speech/).locator("option:checked")).toHaveText("old-voice (gone), not offered any more");
});

test("clones voices from recordings, with the speaker's permission", async ({ page, request }) => {
  await openForm(page);
  await fillProject(page);
  const mara = await addEntry(page, "Character", "Mara Voss");
  const narrator = page.getByRole("region", { name: "Narrator" });

  await recordingInput(mara).setInputFiles({ name: "notes.txt", mimeType: "text/plain", buffer: Buffer.from("hi") });
  await expect(mara.getByRole("alert")).toHaveText("notes.txt isn't MP3, WAV, M4A, OGG, OPUS or FLAC audio");
  await recordingInput(mara).setInputFiles({ name: "mara.wav", mimeType: "audio/wav", buffer: Buffer.from("RIFF") });
  const recording = mara.getByRole("group", { name: "Voice recording" });
  await expect(recording).toContainText("Voice cloned from mara.wav");
  // The recording replaces choosing a voice.
  await expect(mara.getByRole("combobox", { name: /^Voice/ })).toHaveCount(0);

  await page.getByRole("button", { name: "Create project" }).click();
  await expect(formError(page)).toHaveText("Confirm that you have permission to clone the voice of Mara Voss");
  await recording.getByLabel("I have the speaker's permission to clone their voice").check();

  // Removing a recording brings back the voice to choose.
  await recordingInput(narrator).setInputFiles({ name: "n.mp3", mimeType: "audio/mpeg", buffer: Buffer.from("ID3") });
  await narrator.getByRole("button", { name: "Remove recording" }).click();
  await expect(narrator.getByRole("group", { name: "Voice" })).toContainText("Default voice");

  await page.getByRole("button", { name: "Create project" }).click();
  await expect(page).toHaveURL(/\/projects\/[\w-]+$/);
  const [project] = (await apiState(request)).projects;
  expect(project.voices).toEqual({ "character/mara_voss": { fake: "clone-of-mara.wav" } });
  expect(project.voiceSamples).toEqual({ "character/mara_voss": { file: "mara.wav", bytes: 4, consent: true } });
});

test("gives a suggestion a seed when its model takes one, and keeps the seed it was made with", async ({
  page,
  request,
}) => {
  await openForm(page);
  const mara = await addEntry(page, "Character", "Mara Voss", "A weary keeper");
  // The fake API has no text model that takes a seed, so text fields have no seed.
  await expect(page.getByRole("button", { name: "Seed for title" })).toHaveCount(0);

  await mara.getByRole("button", { name: "Seed for image", exact: true }).click();
  const seed = mara.locator("input[type=number]");
  await seed.fill("77");
  await mara.getByRole("button", { name: "Suggest image" }).click();
  const suggested = mara.getByRole("group", { name: "Suggested image" });
  await expect(suggested).toContainText("Seed 77");
  await expect(suggested.getByRole("button", { name: "Keep this seed" })).toHaveCount(0);

  // Without a seed the model gets a new one, which can be kept for the next suggestions.
  await seed.fill("");
  await mara.getByRole("button", { name: "Suggest another" }).click();
  await expect(suggested).toContainText("Seed 4242");
  await suggested.getByRole("button", { name: "Keep this seed" }).click();
  await expect(mara.getByRole("button", { name: "Seed for image", exact: true })).toHaveText("Seed 4242");
  await expect(seed).toHaveValue("4242");

  // A random seed is drawn here, to see and keep before suggesting.
  await page.evaluate(() => (Math.random = () => 0.5));
  await mara.getByRole("button", { name: "Random seed for image" }).click();
  await expect(seed).toHaveValue(String(2 ** 30));

  await mara.getByRole("button", { name: "Suggest another" }).click();
  await expect(suggested).toContainText(`Seed ${2 ** 30}`);

  const { suggestions } = await apiState(request);
  expect(suggestions.map((suggestion: { seed?: number }) => suggestion.seed)).toEqual([77, undefined, 2 ** 30]);
});

test("adds more than one image to an entry, each labelled with what it shows", async ({ page, request }) => {
  await openForm(page);
  await fillProject(page);
  const mara = await addEntry(page, "Character", "Mara Voss", "A weary keeper");
  const addImage = mara.getByRole("button", { name: "Add image" });
  // Another image comes once the one above has a file.
  await expect(addImage).toHaveCount(0);
  await imageInput(mara).first().setInputFiles(await image("mara.png", "png"));
  // The main image's seed is the character's: the images added after it have none of their own, so they get it.
  await mara.getByRole("button", { name: "Seed for image", exact: true }).click();
  await mara.locator("input[type=number]").fill("77");

  await addImage.click();
  await expect(addImage).toHaveCount(0);
  const side = mara.getByRole("group", { name: "Image 2" });
  await expect(side.getByRole("button", { name: "Seed for image", exact: true })).toHaveText("Seed");
  await side.getByLabel("Shows").fill("Side view");
  await imageInput(side).setInputFiles(await image("side.jpg", "jpeg"));
  await expect(side.getByRole("img", { name: "Preview of side.jpg" })).toBeVisible();
  // An image without a file is still added, to be generated later.
  await addImage.click();
  const back = mara.getByRole("group", { name: "Image 3" });
  await expect(back.getByRole("button", { name: "Seed for image", exact: true })).toHaveText("Seed");

  await page.getByRole("button", { name: "Create project" }).click();
  await expect(formError(page)).toHaveText('Image 3 of "Mara Voss" needs a label saying what it shows');
  await back.getByLabel("Shows").fill("side view!");
  await page.getByRole("button", { name: "Create project" }).click();
  await expect(formError(page)).toHaveText(
    '"Mara Voss" has more than one image called "side view!": give them different labels',
  );
  await back.getByLabel("Shows").fill("Back");
  await back.getByLabel("Described as").fill("Mara Voss seen from behind, her coat torn");

  // Suggesting an extra image draws what it shows, from its own description.
  await back.getByRole("button", { name: "Suggest image" }).click();
  await expect(back.getByRole("img", { name: "Suggested image" })).toBeVisible();

  await page.getByRole("button", { name: "Create project" }).click();
  await expect(page).toHaveURL(/\/projects\/[\w-]+$/);
  const { projects, suggestions } = await apiState(request);
  expect(projects[0].extraImages).toEqual({
    "character/mara_voss": [
      { id: "side_view", label: "Side view", description: "" },
      { id: "back", label: "Back", description: "Mara Voss seen from behind, her coat torn" },
    ],
  });
  expect(projects[0].images).toEqual({
    "character/mara_voss": { bytes: expect.any(Number), png: true },
    "character/mara_voss/side_view": { bytes: expect.any(Number), png: true },
  });
  expect(suggestions[0]).toMatchObject({
    ...{ field: "image", image_label: "Back", image_description: "Mara Voss seen from behind, her coat torn" },
    seed: 77,
  });
  expect(projects[0].characters[0].seed).toBe(77);
});

test("saves the models' seeds and an entry's, which suggestions start from", async ({ page, request }) => {
  await openForm(page);
  await fillProject(page);
  const models = page.getByRole("region", { name: "Models" });
  const imageSeed = models.getByLabel("Seed for the image model", { exact: true });
  // A new project starts with a seed for each type, picked at random.
  await expect(imageSeed).not.toHaveValue("");
  await imageSeed.fill("5");
  // fake-video takes no seed, but its type's can be set, for when a model that does is chosen.
  await expect(models.getByText("This model doesn't take a seed.")).toHaveCount(4);
  await models.getByLabel("Seed for the video model", { exact: true }).fill("");
  // fake-image-wide takes none either; the type's seed is kept.
  await models.getByLabel(/^Image/).selectOption("fake/fake-image-wide");
  await expect(models.getByText("This model doesn't take a seed.")).toHaveCount(5);
  await models.getByLabel(/^Image/).selectOption("fake/fake-image");
  await expect(imageSeed).toHaveValue("5");

  // Without a seed of its own, an image's first suggestion gets the image model's seed, and another a new one.
  const mara = await addEntry(page, "Character", "Mara Voss", "A weary keeper");
  await mara.getByRole("button", { name: "Suggest image" }).click();
  const suggested = mara.getByRole("group", { name: "Suggested image" });
  await expect(suggested).toContainText("Seed 5");
  await expect(suggested.getByRole("button", { name: "Keep this seed" })).toHaveCount(0);
  await mara.getByRole("button", { name: "Suggest another" }).click();
  await expect(suggested).toContainText("Seed 4242");
  // The main image's seed is saved as the character's.
  await mara.getByRole("button", { name: "Seed for image", exact: true }).click();
  await mara.locator("input[type=number]").fill("8");
  await page.getByRole("button", { name: "Create project" }).click();
  await expect(page).toHaveURL(/\/projects\/[\w-]+$/);

  const { projects, suggestions } = await apiState(request);
  expect(suggestions.map((suggestion: { seed?: number }) => suggestion.seed)).toEqual([5, undefined]);
  expect(projects[0].seeds).toMatchObject({ image: 5 });
  expect(projects[0].seeds).not.toHaveProperty("video");
  expect(projects[0].characters).toEqual([{ id: "mara_voss", name: "Mara Voss", description: "A weary keeper", seed: 8 }]);
});

test("says why an image can't be suggested", async ({ page }) => {
  await openForm(page);
  await page.getByRole("button", { name: "Add location" }).click();
  const location = page.getByRole("group", { name: "Location 1" });

  await location.getByRole("button", { name: "Suggest image" }).click();
  await expect(location.getByRole("alert")).toHaveText(
    "Give the location a name or description before suggesting an image",
  );
  await expect(location.getByText("No image")).toBeVisible();
});

test("creates a commercial with its product, a jingle and a brief", async ({ page, request }) => {
  await openForm(page);
  await fillProject(page, "Fizz Summer");

  const can = await addEntry(page, "Prop", "Fizz can", "A red soda can with a white wave logo");
  await can.getByLabel("Must match exactly").check();
  // Its image has to be a photo of the real can.
  await expect(can.getByRole("button", { name: "Suggest image" })).toHaveCount(0);
  await page.getByRole("button", { name: "Create project" }).click();
  await expect(formError(page)).toHaveText('"Fizz can" must match exactly, so it needs an image of the real thing');
  await imageInput(can).setInputFiles(await image("can.jpg", "jpeg"));

  await page.getByRole("button", { name: "Add track" }).click();
  const jingle = page.getByRole("group", { name: "Track 1" });
  await jingle.getByLabel(/^Name/).fill("Jingle");
  await jingle.getByLabel(/^Description/).fill("Upbeat whistling");
  await jingle.locator("input[type=file]").setInputFiles({
    name: "jingle.mp3",
    mimeType: "audio/mpeg",
    buffer: Buffer.from("ID3 not really audio"),
  });
  await expect(jingle.getByLabel("Preview of jingle.mp3")).toBeVisible();

  await page.getByRole("button", { name: "Add document" }).click();
  const brief = page.getByRole("group", { name: "Document 1" });
  await brief.locator("input[type=file]").setInputFiles({
    name: "brand-brief.md",
    mimeType: "text/markdown",
    buffer: Buffer.from("# Tone\nFriendly, never sarcastic.\n"),
  });
  await expect(brief.getByLabel(/^Name/)).toHaveValue("brand-brief");
  await expect(brief.getByLabel(/^Text/)).toHaveValue("# Tone\nFriendly, never sarcastic.\n");

  await page.getByRole("button", { name: "Create project" }).click();
  await expect(page).toHaveURL(/\/projects\/[\w-]+$/);
  const [project] = (await apiState(request)).projects;
  expect(project.props).toEqual([
    { id: "fizz_can", name: "Fizz can", description: "A red soda can with a white wave logo", must_match: true, seed: null },
  ]);
  expect(project.images).toEqual({ "prop/fizz_can": { bytes: expect.any(Number), png: true } });
  expect(project.tracks).toEqual([
    {
      ...{ id: "jingle", name: "Jingle", description: "Upbeat whistling", kind: "music", owner: null },
      ...{ file: "jingle.mp3", bytes: 20 },
    },
  ]);
  expect(project.documents).toEqual([
    { id: "brand_brief", name: "brand-brief", text: "# Tone\nFriendly, never sarcastic.\n" },
  ]);
});

test("generates sound effects and ambience that belong to the bible's entries", async ({ page, request }) => {
  await openForm(page);
  await fillProject(page, "The Hollow");
  await addEntry(page, "Character", "Hollow Man", "A gaunt figure in the dark");
  await addEntry(page, "Location", "Crypt", "A damp stone crypt");

  await page.getByRole("button", { name: "Add track" }).click();
  const whisper = page.getByRole("group", { name: "Track 1" });
  await whisper.getByLabel("Kind").selectOption("effect");
  // The length follows the kind until it's changed.
  await expect(whisper.getByLabel("Length (seconds)")).toHaveValue("3");
  await whisper.getByLabel("Belongs to").selectOption({ label: "Hollow Man" });
  // Generating needs something to make it from.
  await whisper.getByRole("button", { name: "Generate audio" }).click();
  await expect(whisper.getByRole("alert")).toHaveText(
    "Give the track a name or description before generating its audio",
  );
  await whisper.getByRole("button", { name: "Suggest name" }).click();
  await whisper.getByRole("group", { name: "Suggested name" }).getByRole("button", { name: "Use" }).click();
  await expect(whisper.getByLabel(/^Name/)).toHaveValue("Suggested name of track 1");
  await whisper.getByLabel(/^Description/).fill("A dry, rasping whisper");
  await whisper.getByRole("button", { name: "Generate audio" }).click();
  const generated = whisper.getByLabel("Preview of the generated audio");
  // A real MP3 the browser can play, heard before it's used.
  await expect.poll(() => generated.evaluate((audio: HTMLAudioElement) => audio.duration)).toBeGreaterThan(2);
  await whisper.getByRole("button", { name: "Use audio" }).click();
  await expect(whisper.getByLabel("Preview of generated.mp3")).toBeVisible();

  await page.getByRole("button", { name: "Add track" }).click();
  const drip = page.getByRole("group", { name: "Track 2" });
  await drip.getByLabel("Kind").selectOption("ambience");
  await drip.getByLabel("Length (seconds)").fill("12");
  await drip.getByLabel("Belongs to").selectOption({ label: "Crypt" });
  await drip.getByLabel(/^Name/).fill("Dripping crypt");
  await drip.getByRole("button", { name: "Generate audio" }).click();
  await drip.getByRole("button", { name: "Use audio" }).click();

  await page.getByRole("button", { name: "Create project" }).click();
  await expect(page).toHaveURL(/\/projects\/[\w-]+$/);
  const { projects, suggestions } = await apiState(request);
  expect(projects[0].tracks).toEqual([
    {
      ...{ id: "suggested_name_of_track_1", name: "Suggested name of track 1", description: "A dry, rasping whisper" },
      ...{ kind: "effect", owner: { kind: "character", id: "hollow_man" } },
      ...{ file: "generated.mp3", bytes: expect.any(Number) },
    },
    {
      ...{ id: "dripping_crypt", name: "Dripping crypt", description: "", kind: "ambience" },
      ...{ owner: { kind: "location", id: "crypt" }, file: "generated.mp3", bytes: expect.any(Number) },
    },
  ]);
  const audio = suggestions.filter((suggestion: { field: string }) => suggestion.field === "audio");
  expect(audio.at(-1)).toMatchObject({ track: 1, models: { sound: { platform: "fake", model_id: "fake-sound" } } });
  expect(audio.at(-1).draft.tracks[1]).toEqual({
    ...{ name: "Dripping crypt", description: "", kind: "ambience", seconds: 12 },
    owner: { kind: "location", index: 0 },
  });
});

test("a track's owner goes back to the whole project when its entry is removed", async ({ page }) => {
  await openForm(page);
  const crypt = await addEntry(page, "Location", "Crypt");
  await page.getByRole("button", { name: "Add track" }).click();
  const track = page.getByRole("group", { name: "Track 1" });
  await track.getByLabel("Belongs to").selectOption({ label: "Crypt" });

  await crypt.getByRole("button", { name: "Remove location" }).click();

  await expect(track.getByLabel("Belongs to")).toHaveValue("");
  await expect(track.getByLabel("Belongs to").locator("option")).toHaveText(["The whole project"]);
});

test("refuses tracks that aren't audio as soon as they're chosen", async ({ page }) => {
  await openForm(page);
  await page.getByRole("button", { name: "Add track" }).click();
  const track = page.getByRole("group", { name: "Track 1" });
  const notes = { name: "notes.txt", mimeType: "text/plain", buffer: Buffer.from("x") };
  await track.locator("input[type=file]").setInputFiles(notes);
  await expect(track.getByRole("alert")).toHaveText("notes.txt isn't MP3, WAV, M4A, OGG, OPUS or FLAC audio");
});

test("needs a user who chose their own password", async ({ page }) => {
  await page.goto("/new-project");
  await expect(page).toHaveURL("/login");
  await logIn(page, "mythra", GENERATED);
  // Logged in once it's sent there; going on before then would race the login.
  await expect(page).toHaveURL("/change-password");
  await page.goto("/new-project");
  await expect(page).toHaveURL("/change-password");
});
