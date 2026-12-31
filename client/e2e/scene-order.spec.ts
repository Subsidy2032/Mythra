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
  const place = asks.getByLabel("Where it goes");
  await expect(place).toBeFocused();
  await page.keyboard.press("ArrowDown");
  await expect(place).toHaveValue("1");
  await page.keyboard.press("ArrowUp");
  await expect(place).toHaveValue("");
  await page.keyboard.press("Tab");
  await expect(asks.getByRole("button", { name: "Keep it here" })).toBeFocused();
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
  // Which is said once.
  await expect(film(page)).not.toContainText("up to date");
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
  await expect(place).toHaveValue("2");
  await place.selectOption({ label: "After scene 3: The lamp goes out" });
  await asks.getByRole("button", { name: "Move", exact: true }).click();
  await expect(cards(page)).toHaveText([/Scene 01The ship answers/, /Scene 02The lamp goes out/, /Scene 03Mara hears the signal/]);

  await move(page, 2).click();
  await expect(page.getByRole("dialog", { name: "Move scene 2" }).getByRole("option")).toHaveText(
    ["First", "After scene 3: Mara hears the signal."],
  );
});

test("a scene can't go after one that's gone, and the page then shows those there are", async ({ page, request }) => {
  const call = await threeScenes(request);
  await openProject(page);
  await move(page, 3).click();
  const asks = page.getByRole("dialog", { name: "Move scene 3" });
  await asks.getByLabel("Where it goes").selectOption({ label: "After scene 1: Mara hears the signal." });
  await call("DELETE", "/projects/night-signal/scenes/1");
  await asks.getByRole("button", { name: "Move", exact: true }).click();

  await expect(page.getByRole("alert").filter({ hasText: "The scene it was to go after isn't there any more" })).toBeVisible();
  await expect(cards(page)).toHaveText([/Scene 01The ship answers/, /Scene 02The lamp goes out/]);
  // The keyboard is where the move was asked for, to try again.
  await expect(move(page, 2)).toBeFocused();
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
  // Of the new scene's places and the first scene's, one is after the scene with the long direction.
  expect(await newScene(page).evaluate((form) => form.scrollWidth <= form.clientWidth)).toBe(true);
  await move(page, 1).click();
  const asks = page.getByRole("dialog", { name: "Move scene 1" });
  await expect(asks).toBeInViewport({ ratio: 1 });
  expect(await asks.evaluate((dialog) => dialog.scrollWidth <= dialog.clientWidth)).toBe(true);
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
});

/** Keeps the page as it is, whatever changed, until the function it gives is called: then it loads what it asked for. */
async function holdThePage(page: Page): Promise<() => void> {
  let release = () => {};
  const released = new Promise<void>((resolve) => (release = resolve));
  await page.route(/_rsc=/, async (route) => {
    await released;
    await route.continue();
  });
  return release;
}

/** Moves a scene as the page shows it, by its place, and waits until the API has it moved. */
async function moveTo(page: Page, place: number, where: string) {
  await move(page, place).click();
  const asks = page.getByRole("dialog", { name: `Move scene ${place}` });
  await asks.getByLabel("Where it goes").selectOption({ label: where });
  const moved = page.waitForResponse((response) => response.request().method() === "POST");
  await asks.getByRole("button", { name: "Move", exact: true }).click();
  await moved;
}

/** Expects the cards to be of these scenes, by number, in this order. */
async function expectOrder(page: Page, scenes: number[]) {
  const shown = () => cards(page).evaluateAll((all) => all.map((each) => Number(each.getAttribute("href")!.split("/").pop())));
  await expect.poll(shown).toEqual(scenes);
}

test("two scenes moved to the start one after the other are both there, before the page has loaded again", async ({ page, request }) => {
  const call = await threeScenes(request);
  await call("POST", "/projects/night-signal/scenes", { data: { direction: "Dawn" } });
  await openProject(page);
  const release = await holdThePage(page);
  await moveTo(page, 4, "First");
  await moveTo(page, 3, "First");
  release();
  await expectOrder(page, [3, 4, 1, 2]);
});

test("the scene chosen stays chosen as the page loads again under the question", async ({ page, request }) => {
  const call = await threeScenes(request);
  await call("POST", "/projects/night-signal/scenes", { data: { direction: "Dawn" } });
  await openProject(page);
  const release = await holdThePage(page);
  await moveTo(page, 4, "First");
  await move(page, 1).click();
  const asks = page.getByRole("dialog", { name: /^Move scene/ });
  const place = asks.getByLabel("Where it goes");
  await place.selectOption({ label: "After scene 3: The lamp goes out" });
  release();

  // The scenes have other numbers now, and it's still the same one, in a question that's still over the page.
  await expect(asks).toHaveAccessibleName("Move scene 2");
  await expect(place.getByRole("option", { selected: true })).toHaveText("After scene 4: The lamp goes out");
  expect(await asks.evaluate((dialog) => dialog.matches(":modal"))).toBe(true);
  await asks.getByRole("button", { name: "Move", exact: true }).click();
  await expectOrder(page, [4, 2, 3, 1]);
});

test("the question says when the scene chosen isn't there any more", async ({ page, request }) => {
  const call = await threeScenes(request);
  await call("POST", "/projects/night-signal/scenes", { data: { direction: "Dawn" } });
  await openProject(page);
  const release = await holdThePage(page);
  await moveTo(page, 4, "First");
  await call("DELETE", "/projects/night-signal/scenes/3");
  await move(page, 1).click();
  const asks = page.getByRole("dialog", { name: /^Move scene/ });
  const place = asks.getByLabel("Where it goes");
  await place.selectOption({ label: "After scene 3: The lamp goes out" });
  release();

  await expect(place.getByRole("option", { selected: true })).toHaveText("After a scene that isn't there any more");
  await expect(asks.getByRole("alert")).toHaveText("The scene it was to go after isn't there any more. Choose another place.");
  await place.selectOption({ label: "After scene 3: The ship answers" });
  await expect(asks.getByRole("alert")).toHaveCount(0);
  await asks.getByRole("button", { name: "Move", exact: true }).click();
  await expectOrder(page, [4, 2, 1]);
});

test("a moved scene doesn't take the keyboard from what's being typed", async ({ page, request }) => {
  await threeScenes(request);
  await openProject(page);
  const release = await holdThePage(page);
  await moveTo(page, 3, "First");
  const direction = page.getByLabel(/What happens in this scene/);
  await direction.click();
  await page.keyboard.type("Rain falls ");
  release();
  await expectOrder(page, [3, 1, 2]);
  await page.keyboard.type("on the sea");
  await expect(direction).toHaveValue("Rain falls on the sea");
  await expect(page.getByRole("dialog")).toHaveCount(0);
});

test("the question closes when its own scene is deleted elsewhere, saying so, and doesn't come back with the scene", async ({ page, request }) => {
  const call = await threeScenes(request);
  await call("POST", "/projects/night-signal/assets/character/mara/jobs");
  await openProject(page);
  await move(page, 3).click();
  await expect(page.getByRole("dialog", { name: "Move scene 3" })).toBeVisible();

  await call("DELETE", "/projects/night-signal/scenes/3");
  await moveJobs(request, "finish");

  await expect(page.getByRole("dialog")).toHaveCount(0);
  const told = page.getByRole("alert").filter({ hasText: "The scene you were moving isn't there any more." });
  await expect(told).toBeInViewport();
  await page.getByText("Trash · 1 deleted scene").click();
  await page.getByRole("button", { name: "Restore" }).click();
  await expect(cards(page)).toHaveCount(3);
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await expect(told).toHaveCount(0);
});

test("why a scene deleted elsewhere wasn't moved stays on the page without its card, in sight", async ({ page, request }) => {
  const call = await threeScenes(request);
  for (const direction of ["Dawn", "Noon", "Dusk", "Night"]) {
    await call("POST", "/projects/night-signal/scenes", { data: { direction } });
  }
  await openProject(page);
  await call("DELETE", "/projects/night-signal/scenes/7");
  await moveTo(page, 7, "First");
  await expect(cards(page)).toHaveCount(6);
  await expect(page.getByRole("alert").filter({ hasText: "The scene you were moving isn't there any more." })).toBeInViewport();
});

test("someone who scrolls on after moving a scene isn't taken back to it", async ({ page, request }) => {
  await page.setViewportSize({ width: 390, height: 600 });
  await threeScenes(request);
  await openProject(page);
  const show = await holdThePage(page);
  await moveTo(page, 3, "First");
  await page.getByRole("heading", { name: "References" }).scrollIntoViewIfNeeded();
  const stood = await page.evaluate(() => scrollY);
  show();
  await expectOrder(page, [3, 1, 2]);
  await expect(move(page, 1)).toBeFocused();
  expect(Math.abs((await page.evaluate(() => scrollY)) - stood)).toBeLessThan(50);
});

test("the keyboard goes to a scene moved back to where it was as its question was opened", async ({ page, request }) => {
  await threeScenes(request);
  await openProject(page);
  const show = await holdThePage(page);
  await moveTo(page, 3, "First");
  await move(page, 1).click();
  show();
  const asks = page.getByRole("dialog", { name: "Move scene 2" });
  await asks.getByLabel("Where it goes").selectOption("First");
  await asks.getByRole("button", { name: "Move" }).click();
  await expectOrder(page, [1, 3, 2]);
  await expect(move(page, 1)).toBeFocused();
});

test("the question says that a film being made for the first time goes out of date", async ({ page, request }) => {
  const call = await project(request, { scripted: true });
  await produceScene(call, request);
  await call("POST", "/projects/night-signal/scenes", { data: {} });
  await produceScene(call, request, 2);
  await call("POST", "/projects/night-signal/film/jobs");
  await moveJobs(request, "start");
  await openProject(page);
  await move(page, 2).click();
  await expect(page.getByRole("dialog", { name: "Move scene 2" })).toContainText("The whole film goes out of date.");
});

test("the page isn't sent the scenes' words again for each scene", async ({ page, request }) => {
  const call = await threeScenes(request);
  for (let scene = 4; scene <= 12; scene++) await call("POST", "/projects/night-signal/scenes", { data: {} });
  await call("PUT", "/projects/night-signal/scenes/2/direction", { data: { direction: "The ship answers ".repeat(12) } });
  await openProject(page);
  const sent = await (await page.request.get("/projects/night-signal")).text();
  // As a place it's cut short; the card has it whole. It's in the list the cards share, and in the new scene's field.
  expect(sent.split("The ship answers The ship answers The ship answers The ship…").length - 1).toBe(2);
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
  await expectOrder(page, [1, 4, 2, 3]);
});

test("a new scene goes where it's told, whatever was added or moved since the page was loaded", async ({ page, request }) => {
  const call = await threeScenes(request);
  await openProject(page);
  await call("POST", "/projects/night-signal/scenes", { data: { direction: "Dawn" } });
  await newScene(page).getByRole("button", { name: "New scene" }).click();
  await expect(page).toHaveURL("/projects/night-signal/scenes/5");
  await page.goto("/projects/night-signal");
  await expectOrder(page, [1, 2, 3, 4, 5]);

  await newScene(page).getByLabel("Where it goes").selectOption({ label: "After scene 3: The lamp goes out" });
  await call("PUT", "/projects/night-signal/scenes/4/place", { data: { after: null } });
  await newScene(page).getByRole("button", { name: "New scene" }).click();
  await expect(page).toHaveURL("/projects/night-signal/scenes/6");
  await page.goto("/projects/night-signal");
  await expectOrder(page, [4, 1, 2, 3, 6, 5]);
});

test("a new scene isn't added after one that's gone, and keeps what was typed", async ({ page, request }) => {
  const call = await threeScenes(request);
  await openProject(page);
  const form = newScene(page);
  const place = form.getByLabel("Where it goes");
  await place.selectOption({ label: "After scene 2: The ship answers" });
  await form.getByLabel(/What happens in this scene/).fill("Fog rolls in");
  await call("DELETE", "/projects/night-signal/scenes/2");
  await form.getByRole("button", { name: "New scene" }).click();

  // Once the page has loaded again too, which shows the places there are now, with none of them chosen for the person.
  await expect(place.getByRole("option")).toHaveText([
    "At the end",
    "After a scene that isn't there any more",
    "First",
    "After scene 1: Mara hears the signal.",
  ]);
  await expect(place.getByRole("option", { selected: true })).toHaveText("After a scene that isn't there any more");
  await expect(form.getByRole("alert")).toHaveText("The scene it was to go after isn't there any more. Choose another place.");
  await expect(form.getByLabel(/What happens in this scene/)).toHaveValue("Fog rolls in");
  expect(Object.keys((await apiState(request)).scenes["night-signal"])).toEqual(["1", "3"]);

  await place.selectOption({ label: "First" });
  await expect(form.getByRole("alert")).toHaveCount(0);
  await form.getByRole("button", { name: "New scene" }).click();
  await expect(page).toHaveURL("/projects/night-signal/scenes/4");
  await page.goto("/projects/night-signal");
  await expectOrder(page, [4, 1, 3]);
});

test("a new scene goes after one that was gone and is back, and other errors stay as its place is chosen", async ({ page, request }) => {
  const call = await threeScenes(request);
  await openProject(page);
  const form = newScene(page);
  await form.getByLabel(/About how long/).fill("soon");
  await form.getByRole("button", { name: "New scene" }).click();
  await expect(form.getByRole("alert")).toContainText("seconds");
  await form.getByLabel("Where it goes").selectOption({ label: "After scene 2: The ship answers" });
  await expect(form.getByRole("alert")).toContainText("seconds");
  await form.getByLabel(/About how long/).fill("");

  await call("DELETE", "/projects/night-signal/scenes/2");
  await form.getByRole("button", { name: "New scene" }).click();
  await expect(form.getByRole("alert")).toHaveText("The scene it was to go after isn't there any more. Choose another place.");
  await page.getByText("Trash · 1 deleted scene").click();
  await page.getByRole("button", { name: "Restore" }).click();
  await expect(form.getByLabel("Where it goes").getByRole("option", { selected: true })).toHaveText("After scene 2: The ship answers");
  await expect(form.getByRole("alert")).toHaveCount(0);
  await form.getByRole("button", { name: "New scene" }).click();
  await expect(page).toHaveURL("/projects/night-signal/scenes/4");
});

test("a new scene's place starts at the end again on Back", async ({ page, request }) => {
  await threeScenes(request);
  await openProject(page);
  const place = newScene(page).getByLabel("Where it goes");
  await place.selectOption({ label: "First" });
  await leaveAndComeBack(page, place);
  await expect(place.getByRole("option", { selected: true })).toHaveText("At the end");
  await expect(newScene(page)).toContainText("Scene 04");
});

test("a project's first scene has no place to choose", async ({ page, request }) => {
  await project(request);
  await openProject(page);
  await expect(newScene(page)).toContainText("Scene 01");
  await expect(newScene(page).getByLabel("Where it goes")).toHaveCount(0);
});
