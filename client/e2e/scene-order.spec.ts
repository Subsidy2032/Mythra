import { expect, test, type APIRequestContext, type Page } from "@playwright/test";

import { ALICE_PASSWORD, apiState, leaveAndComeBack, logIn, moveJobs, produceScene, project, resetApi } from "./helpers";

test.beforeEach(async ({ request }) => {
  await resetApi(request);
});

const cards = (page: Page) => page.getByRole("link", { name: /Scene \d\d/ });
const film = (page: Page) => page.getByRole("region", { name: "The whole film" });
const newScene = (page: Page) => page.locator("form").filter({ has: page.getByRole("button", { name: "New scene" }) });
const move = (page: Page, place: number) => page.getByRole("button", { name: `Move scene ${place}…` });

async function openProject(page: Page) {
  await logIn(page, "alice", ALICE_PASSWORD);
  await expect(page).toHaveURL("/");
  await page.goto("/projects/night-signal");
}

/** Night Signal with a written scene and two planned ones. */
async function threeScenes(request: APIRequestContext) {
  const call = await project(request, { scripted: true });
  for (const direction of ["The ship answers", "The lamp goes out"]) {
    await call("POST", "/projects/night-signal/scenes", { data: { direction } });
  }
  return call;
}

test("a scene is moved to the start with the keyboard alone, and only the film goes out of date", async ({ page, request }) => {
  const call = await project(request, { scripted: true });
  await produceScene(call, request);
  for (const scene of [2, 3]) {
    await call("POST", "/projects/night-signal/scenes", { data: {} });
    await produceScene(call, request, scene);
  }
  await call("POST", "/projects/night-signal/film/jobs");
  await moveJobs(request, "finish");
  const before = await apiState(request);
  await openProject(page);
  await expect(film(page)).not.toContainText("Out of date");
  const costs = await cards(page).nth(2).textContent();

  await move(page, 3).focus();
  await page.keyboard.press("Enter");
  const asks = page.getByRole("dialog", { name: "Move scene 3" });
  await expect(asks).toContainText("Everything made for them stays as it is");
  await expect(asks).toContainText("The whole film goes out of date.");
  await expect(asks.getByRole("button", { name: "Keep it here" })).toBeFocused();
  const place = asks.getByLabel("Where it goes");
  await page.keyboard.press("Shift+Tab");
  await expect(place).toBeFocused();
  await page.keyboard.press("ArrowDown");
  await expect(place).toHaveValue("2");
  await page.keyboard.press("ArrowUp");
  await expect(place).toHaveValue("1");
  await page.keyboard.press("Tab");
  await page.keyboard.press("Tab");
  await page.keyboard.press("Enter");

  await expect(cards(page).first()).toHaveAttribute("href", "/projects/night-signal/scenes/3");
  await expect(cards(page).nth(1)).toHaveAttribute("href", "/projects/night-signal/scenes/1");
  // It costs what it did, under its new number.
  await expect(cards(page).first()).toHaveText(costs!.replace("Scene 03", "Scene 01"));
  await expect(film(page)).toContainText("Out of date: a scene has been put together again, moved, added or deleted");
  // The keyboard goes with the scene.
  await expect(move(page, 1)).toBeFocused();
  const { jobs, scenes } = await apiState(request);
  expect(jobs).toEqual(before.jobs);
  expect(scenes["night-signal"][3].slots).toEqual(before.scenes["night-signal"][3].slots);

  // Its own page, and what waits for it, go by its new place.
  await call("PUT", "/projects/night-signal/scenes/1/edges", { data: { opening: { fade_seconds: 0, black_seconds: 0 }, ending: { fade_seconds: 0, black_seconds: 0 } } });
  await page.reload();
  await expect(film(page)).toContainText("Scene 2 needs putting together first");
  await cards(page).first().click();
  await expect(page.getByText("Scene 01").first()).toBeVisible();
});

test("a scene goes where it's told, or stays", async ({ page, request }) => {
  await threeScenes(request);
  await openProject(page);
  await move(page, 1).click();
  const asks = page.getByRole("dialog", { name: "Move scene 1" });
  const place = asks.getByLabel("Where it goes");
  await expect(place.getByRole("option")).toHaveText(["After scene 2: The ship answers", "After scene 3: The lamp goes out"]);
  // No film was made, so there's none to go out of date.
  await expect(asks).not.toContainText("The whole film");
  await place.selectOption({ label: "After scene 3: The lamp goes out" });
  await asks.getByRole("button", { name: "Keep it here" }).click();
  await expect(cards(page).first()).toContainText("Mara hears the signal.");

  // Asked again, it starts from the first place again.
  await move(page, 1).click();
  await expect(place).toHaveValue("3");
  await place.selectOption({ label: "After scene 3: The lamp goes out" });
  await asks.getByRole("button", { name: "Move", exact: true }).click();
  await expect(cards(page)).toHaveText([/Scene 01The ship answers/, /Scene 02The lamp goes out/, /Scene 03Mara hears the signal/]);

  await move(page, 2).click();
  await expect(page.getByRole("dialog", { name: "Move scene 2" }).getByRole("option")).toHaveText(
    ["First", "After scene 3: Mara hears the signal."],
  );
});

test("a scene can't go before one that's gone, and the page then shows those there are", async ({ page, request }) => {
  const call = await threeScenes(request);
  await openProject(page);
  await move(page, 3).click();
  const asks = page.getByRole("dialog", { name: "Move scene 3" });
  await asks.getByLabel("Where it goes").selectOption({ label: "After scene 1: Mara hears the signal." });
  await call("DELETE", "/projects/night-signal/scenes/2");
  await asks.getByRole("button", { name: "Move", exact: true }).click();

  await expect(page.getByRole("alert").filter({ hasText: "The scene it was to go before isn't there any more" })).toBeVisible();
  await expect(cards(page)).toHaveText([/Scene 01Mara hears the signal/, /Scene 02The lamp goes out/]);
});

test("moving waits while a script is written, and there's nowhere to move the only scene", async ({ page, request }) => {
  const call = await project(request, { scripted: true });
  await openProject(page);
  await expect(cards(page)).toHaveCount(1);
  await expect(page.getByRole("button", { name: /^Move scene/ })).toHaveCount(0);

  await call("POST", "/projects/night-signal/scenes", { data: {} });
  await call("POST", "/projects/night-signal/scenes/2/jobs", { data: { step: "script" } });
  await moveJobs(request, "start");
  await page.reload();
  await expect(move(page, 1)).toBeDisabled();
  await expect(move(page, 1)).toHaveAttribute("title", "Wait until the script being written is done");
  await moveJobs(request, "finish");
  await expect(move(page, 1)).toBeEnabled();
});

test("a deleted scene is restored where it was among the scenes moved meanwhile", async ({ page, request }) => {
  const call = await threeScenes(request);
  await call("DELETE", "/projects/night-signal/scenes/2");
  await openProject(page);
  await move(page, 2).click();
  await page.getByRole("dialog", { name: "Move scene 2" }).getByRole("button", { name: "Move", exact: true }).click();
  await expect(cards(page).first()).toContainText("The lamp goes out");

  await page.getByText("Trash · 1 deleted scene").click();
  await page.getByRole("button", { name: "Restore" }).click();
  await expect(cards(page)).toHaveText([/The lamp goes out/, /Mara hears the signal/, /The ship answers/]);
});

test("a phone shows the places without a page wider than it", async ({ page, request }) => {
  const call = await threeScenes(request);
  await call("PUT", "/projects/night-signal/scenes/2/direction", { data: { direction: "The ship answers and answers ".repeat(12) } });
  await page.setViewportSize({ width: 390, height: 844 });
  await openProject(page);
  expect(await newScene(page).evaluate((form) => form.scrollWidth <= form.clientWidth)).toBe(true);
  // Of the first scene's places, one is after the scene with the long direction.
  await move(page, 1).click();
  const asks = page.getByRole("dialog", { name: "Move scene 1" });
  await expect(asks).toBeInViewport({ ratio: 1 });
  expect(await asks.evaluate((dialog) => dialog.scrollWidth <= dialog.clientWidth)).toBe(true);
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
});

test("a new scene goes between two others, numbered by where it will be", async ({ page, request }) => {
  await threeScenes(request);
  await openProject(page);
  const form = newScene(page);
  const place = form.getByLabel("Where it goes");
  await expect(place.getByRole("option")).toHaveText([
    "At the end",
    "First",
    "After scene 1: Mara hears the signal.",
    "After scene 2: The ship answers",
  ]);
  await expect(form).toContainText("Scene 04");
  await expect(form).not.toContainText("move down");
  await place.selectOption({ label: "First" });
  await expect(form).toContainText("Scene 01");
  await place.selectOption({ label: "After scene 1: Mara hears the signal." });
  await expect(form).toContainText("Scene 02");
  await expect(form).toContainText("The scenes after it move down one. What's made for them stays as it is.");
  await form.getByLabel(/What happens in this scene/).fill("Fog rolls in");
  await form.getByRole("button", { name: "New scene" }).click();

  await expect(page).toHaveURL("/projects/night-signal/scenes/4");
  await expect(page.getByText("Scene 02").first()).toBeVisible();
  await page.goto("/projects/night-signal");
  await expect(cards(page)).toHaveText([/Scene 01Mara/, /Scene 02Fog rolls in/, /Scene 03The ship/, /Scene 04The lamp/]);
});

test("a new scene isn't added before one that's gone, and keeps what was typed", async ({ page, request }) => {
  const call = await threeScenes(request);
  await openProject(page);
  const form = newScene(page);
  await form.getByLabel("Where it goes").selectOption({ label: "After scene 1: Mara hears the signal." });
  await form.getByLabel(/What happens in this scene/).fill("Fog rolls in");
  await call("DELETE", "/projects/night-signal/scenes/2");
  await form.getByRole("button", { name: "New scene" }).click();

  await expect(form.getByRole("alert")).toHaveText("The scene it was to go before isn't there any more");
  await expect(form.getByLabel(/What happens in this scene/)).toHaveValue("Fog rolls in");
  // The page shows the places there are now, and which one it stands at.
  await expect(form.getByLabel("Where it goes").getByRole("option")).toHaveText([
    "At the end",
    "First",
    "After scene 1: Mara hears the signal.",
  ]);
  await expect(form.getByLabel("Where it goes")).toHaveValue("");
  await expect(form).toContainText("Scene 03");
  expect(Object.keys((await apiState(request)).scenes["night-signal"])).toEqual(["1", "3"]);
});

test("a new scene's place starts at the end again on Back", async ({ page, request }) => {
  await threeScenes(request);
  await openProject(page);
  const place = newScene(page).getByLabel("Where it goes");
  await place.selectOption({ label: "First" });
  await leaveAndComeBack(page, place);
  await expect(place).toHaveValue("");
  await expect(newScene(page)).toContainText("Scene 04");
});

test("a project's first scene has no place to choose", async ({ page, request }) => {
  await project(request);
  await openProject(page);
  await expect(newScene(page)).toContainText("Scene 01");
  await expect(newScene(page).getByLabel("Where it goes")).toHaveCount(0);
});
