import { expect, test, type APIRequestContext, type Locator, type Page } from "@playwright/test";

import { ALICE_PASSWORD, asAlice, logIn, moveJobs, project, resetApi } from "./helpers";

test.beforeEach(async ({ request }) => {
  await resetApi(request);
});

// What a person typed takes its direction from its own first letter (Text in any script in docs/client.md): the tests
// type and show Hebrew, which reads right to left, beside the same thing in Latin letters.

/** The field or text says it takes its own direction, and the browser gives it this one. */
async function expectDirection(shown: Locator, direction: "rtl" | "ltr") {
  await expect(shown).toHaveAttribute("dir", "auto");
  await expect(shown).toHaveCSS("direction", direction);
}

const TITLE = "לילה 2";
const PREMISE = "שומרת מגדלור שומעת אות מספינה שטבעה לפני שנים.";
const DANA = "דנה";

async function logInAsAlice(page: Page) {
  await logIn(page, "alice", ALICE_PASSWORD);
  await expect(page).toHaveURL("/");
}

/**
 * A project titled and told in Hebrew, with Dana and, in Latin letters, Mara. Returns what calls the fake API and the
 * project's ID, which the API makes of the title.
 */
async function hebrewProject(request: APIRequestContext) {
  const call = await asAlice(request);
  const { id } = await call("POST", "/projects", { data: { title: TITLE, premise: PREMISE, aspect_ratio: "16:9" } });
  await call("POST", `/projects/${id}/characters`, { data: { name: DANA, description: "A keeper" } });
  await call("POST", `/projects/${id}/characters`, { data: { name: "Mara", description: "Her sister" } });
  return { call, id: id as string };
}

test("a field of the project's form takes the direction of what's typed in it, and of what it's loaded with", async ({ page }) => {
  await logInAsAlice(page);
  await page.goto("/new-project");
  // Fields are found by the start of their label, since each one's "Suggest <field>" button has the name too.
  const title = page.getByLabel(/^Title/);
  await expectDirection(title, "ltr");
  await title.fill(TITLE);
  await expectDirection(title, "rtl");
  // The direction follows the text as it changes.
  await title.fill("Night 2");
  await expectDirection(title, "ltr");
  await title.fill(TITLE);
  await page.getByLabel(/^Premise/).fill(PREMISE);
  await expectDirection(page.getByLabel(/^Premise/), "rtl");

  await page.getByRole("button", { name: "Add character" }).click();
  const character = page.getByRole("group", { name: "Character 1" });
  await character.getByLabel(/^Name/).fill(DANA);
  await character.getByLabel(/^Description/).fill("A weary keeper");
  await expectDirection(character.getByLabel(/^Name/), "rtl");
  await expectDirection(character.getByLabel(/^Description/), "ltr");
  // A choice among the app's own words has no direction of its own.
  await expect(page.getByLabel("Aspect ratio")).not.toHaveAttribute("dir");

  await page.getByRole("button", { name: "Create project" }).click();
  await expect(page).toHaveURL(/\/projects\/[\w-]+$/);
  await page.goto(`${page.url()}/edit`);
  await expectDirection(page.getByRole("heading", { name: TITLE, level: 1 }), "rtl");
  await expect(title).toHaveValue(TITLE);
  await expectDirection(title, "rtl");
  await expectDirection(character.getByLabel(/^Description/), "ltr");
});

test("the home page and a project's page show a title, premise and name in their own direction", async ({ page, request }) => {
  await project(request);
  const { id } = await hebrewProject(request);
  await logInAsAlice(page);
  await expectDirection(page.getByRole("heading", { name: TITLE }), "rtl");
  await expectDirection(page.getByRole("heading", { name: "Night Signal" }), "ltr");
  await expectDirection(page.getByText(PREMISE), "rtl");
  await expectDirection(page.getByText("A keeper hears from a sunken ship."), "ltr");

  await page.goto(`/projects/${id}`);
  await expectDirection(page.getByRole("heading", { name: TITLE, level: 1 }), "rtl");
  await expectDirection(page.getByText(PREMISE), "rtl");
  // The premise is narrower than the title over it, and the room left is at its end: on the left, for Hebrew.
  await expect(page.getByText(PREMISE)).toHaveCSS("padding-right", "0px");
  await expect(page.getByText(PREMISE)).not.toHaveCSS("padding-left", "0px");
  // A name beside the app's own marks is set apart, in its own direction, where the page's layout puts it.
  const names = page.getByRole("region", { name: "References" }).locator("bdi");
  await expect(names.filter({ hasText: DANA })).toHaveCSS("direction", "rtl");
  await expect(names.filter({ hasText: "Mara" })).toHaveCSS("direction", "ltr");
});

test("a scene's page and its script editor show the script in its own direction", async ({ page, request }) => {
  const { call, id } = await hebrewProject(request);
  await call("POST", `/projects/${id}/scenes`, { data: { direction: "דנה שומעת את האות" } });
  await call("POST", `/projects/${id}/scenes/1/jobs`, { data: { step: "script" } });
  await moveJobs(request, "finish");
  await logInAsAlice(page);

  await page.goto(`/projects/${id}/scenes/1`);
  await expectDirection(page.getByRole("heading", { name: "דנה שומעת את האות", level: 1 }), "rtl");
  // The arrow stays before the title, which reads in its own direction after it.
  const back = page.getByRole("link", { name: `← ${TITLE}` }).locator("bdi");
  await expect(back).toHaveText(TITLE);
  await expect(back).toHaveCSS("direction", "rtl");
  const script = page.getByRole("region", { name: "Script" });
  const summary = script.getByText("דנה שומעת את האות.");
  await expectDirection(summary, "rtl");
  // Narrower than its card, with the room left at its end: on the left, for Hebrew, so it starts at the card's right.
  await expect(summary).toHaveCSS("padding-right", "0px");
  await expect(summary).not.toHaveCSS("padding-left", "0px");
  // A cue is mostly the app's own words, so only what was typed in it is set apart, and it stays under its label.
  const music = script.locator("dd").first();
  await expect(music).not.toHaveAttribute("dir");
  await expect(music.locator("bdi")).toHaveText(await music.innerText());
  // The fake API's script: the lighthouse at dusk, then Dana, who looks up and speaks.
  const shots = page.getByRole("table").getByRole("rowheader");
  await expectDirection(shots.getByText("The lighthouse at dusk"), "ltr");
  const looksUp = shots.getByText(`${DANA} looks up`);
  await expectDirection(looksUp, "rtl");
  // So it starts at the right of its column.
  await expect(looksUp).toHaveCSS("text-align", "start");
  const line = shots.locator("p").filter({ hasText: "Who's there?" });
  await expect(line).toHaveText(`${DANA} “Who's there?”`);
  await expectDirection(line.getByText(DANA), "rtl");
  await expect(line.locator("bdi")).toHaveText("Who's there?");

  await page.goto(`/projects/${id}/scenes/1/script`);
  await expect(page.getByRole("textbox", { name: "Summary" })).toHaveValue("דנה שומעת את האות.");
  await expectDirection(page.getByRole("textbox", { name: "Summary" }), "rtl");
  const first = page.getByRole("group", { name: "Shot 1", exact: true });
  await expectDirection(first.getByLabel("What happens"), "ltr");
  await first.getByLabel("What happens").fill("המגדלור בשעת בין ערביים");
  await expectDirection(first.getByLabel("What happens"), "rtl");
  // A number of seconds has no direction of its own.
  await expect(first.getByLabel(/^Length in seconds/)).not.toHaveAttribute("dir");
  const cast = page.getByRole("group", { name: "Shot 2", exact: true }).getByRole("group", { name: "Characters in it" });
  await expect(cast.getByLabel(DANA)).toBeChecked();
  await expect(cast.locator("bdi").filter({ hasText: DANA })).toHaveCSS("direction", "rtl");
});
