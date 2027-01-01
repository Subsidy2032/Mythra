import { expect, test, type APIRequestContext, type BrowserContext, type Locator, type Page } from "@playwright/test";
import sharp from "sharp";
import { PerspectiveCamera, Vector3 } from "three";

import type { LocationSet, Point, SetShape } from "../src/lib/api";
import { startView } from "../src/lib/stage-room";
import {
  ALICE_PASSWORD,
  asksBeforeLeaving,
  endSession,
  logIn,
  moveJobs,
  openScene,
  project,
  resetApi,
  stagedScene,
} from "./helpers";

// The page where a place's set is changed by hand. The lighthouse's (server/tests/stage_scene.json) is 4 m wide and 6 m
// deep, with a cabinet, a post, a bench that the scene's visitor sits on, and a lamp hanging over the floor.

test.beforeEach(async ({ request }) => {
  await resetApi(request);
});

const SET = "/projects/night-signal/locations/lighthouse/set";
const PANEL = "/projects/night-signal?output=set%2Flocation%2Flighthouse";
const drawer = (page: Page) => page.getByRole("dialog");
const list = (page: Page) => page.getByRole("combobox", { name: "Everything in it" });
/** What's chosen on the plan: its spot, and what turns it. */
const spotOf = (page: Page, name: string) => page.getByRole("button", { name: new RegExp(`^${name}, [\\d.]+ m from`) });
const turnOf = (page: Page, name: string) => page.getByRole("button", { name: new RegExp(`^The way ${name} is turned`) });
const field = (page: Page, name: string) => page.getByRole("spinbutton", { name: new RegExp(`^${name} (m|°)$`) });
const undo = (page: Page) => page.getByRole("button", { name: "Undo" });
const save = (page: Page) => page.getByRole("button", { name: "Save", exact: true });
const savingDoes = (page: Page) => page.getByTestId("saving-does");
const newerSet = (page: Page, take = 2) =>
  page.getByRole("status").filter({ hasText: `Lighthouse's set has changed since this was opened: take ${take} is in use` });
/** What goes along with what's chosen. */
const along = (page: Page, name: string) => page.getByRole("group", { name: "Moved with it" }).getByRole("checkbox", { name });

type Call = Awaited<ReturnType<typeof stagedScene>>;
const setOf = (call: Call): Promise<LocationSet> => call("GET", SET);
const named = (set: LocationSet, name: string) => set.shapes.filter((shape) => shape.name === name);

const shape = (name: string, kind: SetShape["kind"], center: number[], size: number[]) => ({
  ...{ name, kind, center, size, turn: 0, colour: "#5f3a1e", glow: false },
});

/** More in the set than it's made with: a table on a rug, with its leg and a cup, and a back behind the bench. */
async function withTable(request: APIRequestContext) {
  const call = await stagedScene(request);
  const set = await setOf(call);
  const shapes = [
    ...set.shapes,
    shape("rug", "box", [1.2, 1.5, 0.005], [2, 2, 0.01]),
    shape("leg", "cylinder", [1.2, 1.5, 0.355], [0.12, 0.12, 0.69]),
    shape("table", "box", [1.2, 1.5, 0.73], [0.8, 1.2, 0.04]),
    shape("cup", "cylinder", [1.2, 1.9, 0.8], [0.1, 0.1, 0.1]),
    shape("back", "box", [3.6, 2.6, 0.5], [0.1, 1.4, 1]),
  ];
  await call("PUT", SET, { data: { ...set, shapes } });
  return call;
}

async function openSet(page: Page) {
  await openScene(page);
  await page.goto(SET);
  await expect(list(page)).toBeVisible();
}

/** Where a spot of the set is on the plan, in pixels of the window, with how many of those a metre is. */
async function onPlan(page: Page, [x, y]: [number, number]) {
  const plan = (await page.getByRole("group", { name: "The plan, from above" }).boundingBox())!;
  const metre = plan.width / 4.6;
  return { x: plan.x + (x + 0.3) * metre, y: plan.y + (6.3 - y) * metre, metre };
}

async function click(page: Page, spot: [number, number]) {
  const { x, y } = await onPlan(page, spot);
  await page.mouse.click(x, y);
}

/** Drags with the mouse from one spot of the set to another. */
async function drag(page: Page, from: [number, number], to: [number, number]) {
  const [start, end] = [await onPlan(page, from), await onPlan(page, to)];
  await page.mouse.move(start.x, start.y);
  await page.mouse.down();
  await page.mouse.move((start.x + end.x) / 2, start.y, { steps: 4 });
  await page.mouse.move(end.x, end.y, { steps: 4 });
  await page.mouse.up();
}

// The set seen from outside

const room = (page: Page) => page.getByTestId("room-view");
const fromAbove = (page: Page) => page.getByRole("button", { name: "From above" });

async function lookRound(page: Page) {
  await page.getByRole("button", { name: "Look round" }).click();
  await expect(room(page)).toHaveAttribute("data-live", "true");
}

/** Where a point of the set is in the room as it opens, in pixels of the window. */
async function inRoom(page: Page, point: Point, size: Point = [4, 6, 3]) {
  const box = (await room(page).boundingBox())!;
  const view = startView(size, box.width / box.height);
  const camera = new PerspectiveCamera(40, box.width / box.height, 0.05, 1000);
  camera.up.set(0, 0, 1);
  camera.position.set(...view.eye);
  camera.lookAt(new Vector3(...view.middle));
  camera.updateMatrixWorld();
  const { x, y } = new Vector3(...point).project(camera);
  return { x: box.x + ((x + 1) / 2) * box.width, y: box.y + ((1 - y) / 2) * box.height };
}

/** The room's picture, without what's over it: its pixels, and how many of them have about this hue, however lit. */
async function seen(page: Page) {
  const style =
    "* { visibility: hidden !important; outline: none !important } " +
    "[data-testid=room-view], [data-testid=room-view] canvas { visibility: visible !important }";
  const { x, y, width, height } = (await room(page).boundingBox())!;
  const clip = { x: Math.round(x), y: Math.round(y), width: Math.floor(width), height: Math.floor(height) };
  const { data } = await sharp(await page.screenshot({ style, clip })).removeAlpha().raw().toBuffer({ resolveWithObject: true });
  const green = () => {
    let count = 0;
    for (let at = 0; at < data.length; at += 3) if (data[at + 1] > 60 && data[at + 1] > 2 * Math.max(data[at], data[at + 2])) count++;
    return count;
  };
  return { data, green };
}
const seesAgain = (page: Page, data: Buffer) => expect.poll(async () => (await seen(page)).data.equals(data)).toBe(true);
const seesAnother = (page: Page, data: Buffer) => expect.poll(async () => (await seen(page)).data.equals(data)).toBe(false);

async function saved(page: Page) {
  await save(page).click();
  await expect(page).toHaveURL(PANEL);
}

test("a cabinet is dragged from the set's panel on, says what that puts out of date, and is saved alone", async ({ page, request }) => {
  const call = await stagedScene(request);
  const before = await setOf(call);
  await openScene(page);
  await page.goto(PANEL);
  await drawer(page).getByRole("link", { name: "Change it by hand" }).click();
  await expect(page).toHaveURL(SET);
  await expect(page.getByRole("heading", { name: "Lighthouse" })).toBeVisible();
  await expect(save(page)).toBeDisabled();

  await drag(page, [2.9, 4.4], [1.9, 4.9]);
  await expect(spotOf(page, "cabinet")).toBeFocused();
  await expect(list(page).getByRole("option", { selected: true })).toHaveText("cabinet");
  await expect(savingDoes(page)).toHaveText(
    "Saving can put out of date: Plate ×2, Keyframe ×2, Video ×2, Lip sync, Subtitles and Scene, in scene 1. Making them " +
      "again calls their models, at a cost. That's about $2.08, at one take of each.",
  );
  await saved(page);
  await expect(drawer(page).getByRole("button", { name: /Take 2/ })).toContainText("In use");
  await expect(drawer(page).getByTestId("run-changes")).toHaveText("Making it again loses what you changed in it; take 2 keeps that.");

  const after = await setOf(call);
  const [x, y, z] = after.shapes[0].center;
  expect(x).toBeCloseTo(1.9, 1);
  expect(y).toBeCloseTo(4.9, 1);
  expect(z).toBe(0.5);
  expect(after).toEqual({ ...before, shapes: [{ ...before.shapes[0], center: [x, y, z] }, ...before.shapes.slice(1)] });
});

test("a piece is changed in every way with the keyboard alone, and Undo takes back each and chooses it", async ({ page, request }) => {
  const call = await stagedScene(request);
  const before = await setOf(call);
  await openSet(page);
  await list(page).focus();
  await page.keyboard.type("cab");
  await expect(list(page).getByRole("option", { selected: true })).toHaveText("cabinet");
  await page.keyboard.press("Tab");
  await expect(spotOf(page, "cabinet")).toBeFocused();
  await page.keyboard.press("ArrowLeft");
  await page.keyboard.press("Shift+ArrowDown");
  await expect(spotOf(page, "cabinet")).toHaveAccessibleName("cabinet, 2.80 m from the left wall and 3.90 m from the entrance");
  await page.keyboard.press("Tab");
  await page.keyboard.press("ArrowRight");
  await expect(turnOf(page, "cabinet")).toHaveAccessibleName("The way cabinet is turned, 35° clockwise from the back wall");

  await field(page, "Height").fill("1.2");
  await field(page, "Height over the floor").fill("0.3");
  await page.getByLabel("Color").fill("#112233");
  await page.getByRole("checkbox", { name: "Lit from inside" }).press("Space");
  await page.getByLabel("Name").fill("cupboard");
  // Enter in a field doesn't save.
  await page.keyboard.press("Enter");
  // Another piece in between, for Undo to come back from.
  await list(page).selectOption("post");
  await field(page, "From the left wall").fill("1");
  const post = { ...before.shapes[1], center: [1, 3.6, 1.1] };
  const cupboard = { ...before.shapes[0], center: [2.8, 3.9, 0.9], size: [1.2, 0.5, 1.2], turn: 35, colour: "#112233", glow: true, name: "cupboard" };
  await saved(page);
  expect(await setOf(call)).toEqual({ ...before, shapes: [cupboard, post, ...before.shapes.slice(2)] });
});

test("a set saved earlier isn't put back by a page shown as it was before, after Back", async ({ page, request }) => {
  await stagedScene(request);
  await openSet(page);
  await list(page).selectOption("bench");
  await spotOf(page, "bench").press("ArrowLeft");
  await saved(page);
  await page.goBack();
  await expect(page).toHaveURL(SET);
  await list(page).selectOption("post");
  await spotOf(page, "post").press("ArrowRight");
  await expect(newerSet(page)).toBeVisible();
});

test("Undo takes back a change at a time, in the piece it was made to, and Redo makes it again", async ({ page, request }) => {
  await stagedScene(request);
  await openSet(page);
  await list(page).selectOption("cabinet");
  await page.getByLabel("Name").fill("cupboard");
  await field(page, "Width").fill("1.5");
  await list(page).selectOption("post");
  await field(page, "From the left wall").fill("1");
  await list(page).selectOption("lamp");
  // From a control that types nothing.
  await page.getByRole("checkbox", { name: "Lit from inside" }).focus();
  await page.keyboard.press("ControlOrMeta+z");
  await expect(spotOf(page, "post")).toHaveAccessibleName(/^post, 0\.70 m/);
  await undo(page).click();
  await expect(field(page, "Width")).toHaveValue("1.2");
  await expect(page.getByLabel("Name")).toHaveValue("cupboard");
  await undo(page).click();
  await expect(page.getByLabel("Name")).toHaveValue("cabinet");
  await expect(undo(page)).toBeDisabled();
  await expect(save(page)).toBeDisabled();
  await list(page).focus();
  for (let time = 0; time < 3; time++) await page.keyboard.press("ControlOrMeta+Shift+z");
  await expect(spotOf(page, "post")).toHaveAccessibleName(/^post, 1\.00 m/);
});

test("pressed again at one place, it's what lies under that, and pressed elsewhere what's on top there", async ({ page, request }) => {
  await withTable(request);
  await openSet(page);
  const chosen = list(page).getByRole("option", { selected: true });
  // And then what's beside it, within a finger's reach, before it's the first again.
  for (const name of ["table", "leg", "rug", "cup", "table"]) {
    await click(page, [1.2, 1.5]);
    await expect(chosen).toHaveText(name);
  }
  // Chosen in the list, the rug isn't what was pressed, so what's over it is taken first, and what's under that next.
  const edge: [number, number] = [0.9, 1.1];
  await list(page).selectOption("rug");
  await click(page, edge);
  await expect(chosen).toHaveText("table");
  await click(page, edge);
  await expect(chosen).toHaveText("rug");
  // What a press came to like that is dragged from there, rather than what's over it.
  await drag(page, edge, [1.3, 1.1]);
  await expect(spotOf(page, "rug")).toHaveAccessibleName(/^rug, 1\.[56]\d m/);
  await undo(page).click();
  await list(page).selectOption("table");
  // The first press on what's chosen is only on that.
  await click(page, edge);
  await expect(chosen).toHaveText("table");
  // Beside something small.
  await click(page, [0.35, 3.6]);
  await expect(chosen).toHaveText("post");
  await expect(undo(page)).toBeDisabled();
});

test("a piece that has been moved away isn't taken hold of where it was pressed before", async ({ page, request }) => {
  await stagedScene(request);
  await openSet(page);
  await click(page, [3.3, 2.1]);
  await expect(spotOf(page, "bench")).toBeFocused();
  for (let time = 0; time < 2; time++) await page.keyboard.press("Shift+ArrowUp");
  await expect(spotOf(page, "bench")).toHaveAccessibleName(/ 3\.60 m from the entrance$/);
  await drag(page, [3.3, 2.1], [2.3, 2.1]);
  await expect(spotOf(page, "bench")).toHaveAccessibleName(/^bench, 3\.30 m .* 3\.60 m/);
});

test("a bench moved from under someone says who, in which scene, before it's saved", async ({ page, request }) => {
  await stagedScene(request);
  await openSet(page);
  await drag(page, [3.3, 2.6], [1.8, 1.6]);
  await expect(savingDoes(page)).toContainText("Saving can put out of date: Staging, Plate ×2,");
  await expect(savingDoes(page)).toContainText("In scene 1, visitor has no seat there any more.");
  await undo(page).click();
  await expect(savingDoes(page)).toHaveCount(0);
});

test("what stands on a table and its legs go along, what touches a bench is offered, and the choice is about all of its moves", async ({
  page,
  request,
}) => {
  const call = await withTable(request);
  const before = await setOf(call);
  await openSet(page);
  await list(page).selectOption("table");
  await expect(along(page, "leg")).toBeChecked();
  await expect(along(page, "cup")).toBeChecked();
  await expect(along(page, "rug")).not.toBeChecked();

  await list(page).selectOption("bench");
  await expect(along(page, "back")).not.toBeChecked();
  const bench = spotOf(page, "bench");
  await bench.press("Shift+ArrowLeft");
  await turnOf(page, "bench").press("ArrowRight");
  // Away from its back by now, which is offered all the same, and goes along with both.
  await along(page, "back").check();
  await page.getByRole("button", { name: "Undo" }).focus();
  await bench.press("ArrowDown");
  await along(page, "back").uncheck();
  await along(page, "back").check();
  await saved(page);

  const after = await setOf(call);
  const [[wasBench], [wasBack]] = [named(before, "bench"), named(before, "back")];
  const [[isBench], [isBack]] = [named(after, "bench"), named(after, "back")];
  expect(isBench).toEqual({ ...wasBench, center: [2.8, 2.5, 0.225], turn: 5 });
  expect(isBack.turn).toBe(5);
  // As far from the bench as it was, turned round it.
  const away = (one: SetShape, other: SetShape) => Math.hypot(one.center[0] - other.center[0], one.center[1] - other.center[1]);
  expect(away(isBack, isBench)).toBeCloseTo(away(wasBack, wasBench), 3);
  expect(isBack.center[1]).toBeLessThan(isBench.center[1]);
  const others = ({ shapes }: LocationSet) => shapes.filter(({ name }) => !["bench", "back"].includes(name));
  expect(others(after)).toEqual(others(before));
});

test("a cup is put on what it's over, and a table's legs reach as it's raised", async ({ page, request }) => {
  const call = await withTable(request);
  await openSet(page);
  await list(page).selectOption("cup");
  await expect(field(page, "Height over the floor")).toHaveValue("0.75");
  // By way of the floor, where the keyboard leaves it, onto the cabinet.
  await spotOf(page, "cup").focus();
  for (let step = 0; step < 3; step++) await page.keyboard.press("Shift+ArrowUp");
  await expect(field(page, "Height over the floor")).toHaveValue("0");
  await field(page, "From the left wall").fill("2.9");
  await field(page, "From the entrance").fill("4.4");
  await expect(field(page, "Height over the floor")).toHaveValue("1");
  await field(page, "Height over the floor").fill("0");
  await page.getByRole("button", { name: "Put it on the cabinet" }).click();
  await expect(field(page, "Height over the floor")).toHaveValue("1");
  await expect(page.getByRole("button", { name: /^Put it on/ })).toHaveCount(0);
  await expect(field(page, "Height over the floor")).toBeFocused();

  await list(page).selectOption("table");
  await field(page, "Height over the floor").fill("0.91");
  await saved(page);
  const set = await setOf(call);
  expect(named(set, "cup")[0].center).toEqual([2.9, 4.4, 1.05]);
  expect(named(set, "table")[0].center).toEqual([1.2, 1.5, 0.93]);
  expect(named(set, "leg")[0].size).toEqual([0.12, 0.12, 0.89]);
});

test("a table is put on what it's over whole, on its legs", async ({ page, request }) => {
  const call = await withTable(request);
  await openSet(page);
  await list(page).selectOption("table");
  await field(page, "From the left wall").fill("2.9");
  await field(page, "From the entrance").fill("4.4");
  await page.getByRole("button", { name: "Put it on the cabinet" }).click();
  await expect(field(page, "Height over the floor")).toHaveValue("1.7");
  await expect(page.getByRole("button", { name: /^Put it on/ })).toHaveCount(0);
  await saved(page);
  const set = await setOf(call);
  expect(named(set, "leg")[0]).toMatchObject({ center: [2.9, 4.4, 1.345], size: [0.12, 0.12, 0.69] });
  expect(named(set, "cup")[0].center).toEqual([2.9, 4.8, 1.79]);
});

test("pieces are copied, added and taken out, and the rest stays in its order", async ({ page, request }) => {
  const call = await withTable(request);
  const before = await setOf(call);
  await openSet(page);
  await list(page).selectOption("table");
  await page.getByRole("button", { name: "Copy" }).click();
  // The copy is chosen, beside the first, with its own leg and cup, and opens on its name.
  await expect(list(page).getByRole("option", { selected: true })).toHaveText("table, 2 of 2");
  await expect(page.getByLabel("Name")).toBeFocused();
  await page.keyboard.type("bar table");
  await expect(along(page, "leg, 2 of 2")).toBeChecked();
  await page.getByRole("button", { name: "Add a cylinder" }).click();
  await expect(page.getByLabel("Name")).toBeFocused();
  await page.keyboard.type("stool");
  await field(page, "Across").fill("0.38");
  await list(page).selectOption("post");
  await page.getByRole("button", { name: "Remove" }).click();
  await expect(list(page)).toBeFocused();
  await expect(list(page).getByRole("option", { selected: true })).toHaveText(`Everything in it (${before.shapes.length + 3 + before.signs.length})`);
  await undo(page).click();
  await expect(list(page).getByRole("option", { selected: true })).toHaveText("post");
  await page.keyboard.press("ControlOrMeta+Shift+z");
  await saved(page);

  const { shapes } = await setOf(call);
  const kept = before.shapes.filter(({ name }) => name !== "post");
  expect(shapes.slice(0, kept.length)).toEqual(kept);
  const [leg, table, cup, stool] = shapes.slice(kept.length);
  const beside = (name: string) => {
    const [of] = named(before, name);
    return { ...of, center: [2.1, of.center[1], of.center[2]] };
  };
  expect([leg, table, cup]).toEqual([beside("leg"), { ...beside("table"), name: "bar table" }, beside("cup")]);
  expect(stool).toMatchObject({ name: "stool", kind: "cylinder", size: [0.38, 0.38, 0.75], colour: "#9a8f80", turn: 0, glow: false });
});

test("no more pieces are put in a set than the API takes", async ({ page, request }) => {
  const call = await stagedScene(request);
  const set = await setOf(call);
  const many = Array.from({ length: 400 }, (_, index) => ({ ...set.shapes[1], name: `post ${index + 1}` }));
  await call("PUT", SET, { data: { ...set, shapes: many } });
  await openSet(page);
  await expect(page.getByRole("button", { name: "Add a box" })).toBeDisabled();
  await list(page).selectOption("post 400");
  await expect(page.getByRole("button", { name: "Copy" })).toBeDisabled();
  await expect(page.getByText("400 at most")).toHaveCount(2);
});

test("a copy counts what's copied with it among what a set can hold", async ({ page, request }) => {
  const call = await withTable(request);
  const set = await setOf(call);
  // Two more fit, and a table is three, with its leg and its cup.
  const posts = Array.from({ length: 398 - set.shapes.length }, (_, index) => ({ ...set.shapes[1], name: `post ${index + 2}` }));
  await call("PUT", SET, { data: { ...set, shapes: [...set.shapes, ...posts] } });
  await openSet(page);
  await list(page).selectOption("table");
  const copy = page.getByRole("button", { name: "Copy" });
  await expect(copy).toBeDisabled();
  await along(page, "cup").uncheck();
  await expect(copy).toBeEnabled();
});

test("a copy has along what was ticked for what it's of, and nothing else", async ({ page, request }) => {
  const call = await withTable(request);
  await openSet(page);
  await list(page).selectOption("bench");
  await along(page, "back").check();
  await page.getByRole("button", { name: "Copy" }).click();
  await expect(along(page, "back, 2 of 2")).toBeChecked();
  await spotOf(page, "bench, 2 of 2").press("Shift+ArrowUp");
  await list(page).selectOption("table");
  await along(page, "cup").uncheck();
  await page.getByRole("button", { name: "Copy" }).click();
  await expect(along(page, "leg, 2 of 2")).toBeChecked();
  await expect(along(page, "cup")).toHaveCount(0);
  await saved(page);
  const set = await setOf(call);
  const [[, bench], [, back]] = [named(set, "bench"), named(set, "back")];
  expect([bench.center[1], back.center[1]]).toEqual([3.1, 3.1]);
  expect(named(set, "cup")).toHaveLength(1);
});

test("something round is turned only while something goes along with it", async ({ page, request }) => {
  const call = await stagedScene(request);
  const set = await setOf(call);
  const more = [shape("barrel", "cylinder", [1, 1.5, 0.5], [0.6, 0.6, 1]), shape("bottle", "cylinder", [1, 1.7, 1.15], [0.1, 0.1, 0.3])];
  await call("PUT", SET, { data: { ...set, shapes: [...set.shapes, ...more] } });
  await openSet(page);
  await list(page).selectOption("post");
  await expect(spotOf(page, "post")).toBeVisible();
  await expect(turnOf(page, "post")).toHaveCount(0);
  await expect(field(page, "Turned")).toHaveCount(0);
  await list(page).selectOption("barrel");
  await expect(turnOf(page, "barrel")).toBeVisible();
  await field(page, "Turned").fill("90");
  await along(page, "bottle").uncheck();
  await expect(turnOf(page, "barrel")).toHaveCount(0);
  await along(page, "bottle").check();
  await saved(page);
  expect(named(await setOf(call), "bottle")[0].center).toEqual([1.2, 1.5, 1.15]);
});

test("a move taken back and made again ends where it did, with the same pieces along", async ({ page, request }) => {
  await withTable(request);
  await openSet(page);
  await list(page).selectOption("cup");
  const [across, back, high] = ["From the left wall", "From the entrance", "Height over the floor"].map((name) => field(page, name));
  // Off the table, and by way of the floor onto the cabinet.
  await across.fill("2.5");
  await expect(high).toHaveValue("0");
  await across.blur();
  const onto = async () => {
    await across.fill("2.9");
    await across.blur();
    await back.fill("4.4");
    await expect(high).toHaveValue("1");
  };
  await onto();
  await undo(page).click();
  await undo(page).click();
  await expect(high).toHaveValue("0");
  await onto();
  // Ticked between two moves, what's taken back is the second alone.
  await list(page).selectOption("bench");
  await spotOf(page, "bench").press("ArrowLeft");
  await along(page, "back").check();
  await turnOf(page, "bench").press("ArrowRight");
  await undo(page).click();
  await expect(along(page, "back")).toBeChecked();
  await spotOf(page, "bench").press("ArrowLeft");
  await list(page).selectOption("back");
  await expect(across).toHaveValue("3.4");
});

test("what was ticked for a piece isn't taken for another's in its place", async ({ page, request }) => {
  const call = await stagedScene(request);
  // In a row, each against the next.
  const crates = [1, 2, 3, 4, 5].map((each) => shape(`crate ${each}`, "box", [each * 0.6, 1, 0.25], [0.6, 0.5, 0.5]));
  await call("PUT", SET, { data: { ...(await setOf(call)), shapes: crates } });
  await openSet(page);
  await list(page).selectOption("crate 3");
  await along(page, "crate 4").check();
  await list(page).selectOption("crate 1");
  await page.getByRole("button", { name: "Remove" }).click();
  // The fourth is where the third was in the list, and the fifth where the fourth was.
  await list(page).selectOption("crate 4");
  await expect(along(page, "crate 5")).not.toBeChecked();
  // The second is where the first was.
  await list(page).selectOption("crate 2");
  await along(page, "crate 3").check();
  await undo(page).click();
  await expect(list(page).getByRole("option", { selected: true })).toHaveText("crate 1");
  await expect(along(page, "crate 2")).not.toBeChecked();
});

test("a copy with no room beside it, right where it's copied from, leaves what stands there", async ({ page, request }) => {
  const call = await stagedScene(request);
  const shapes = [shape("floorboards", "box", [2, 3, 0.1], [3.9, 5.9, 0.2]), shape("cup", "cylinder", [1, 1, 0.25], [0.1, 0.1, 0.1])];
  await call("PUT", SET, { data: { ...(await setOf(call)), shapes } });
  await openSet(page);
  await list(page).selectOption("floorboards");
  await page.getByRole("button", { name: "Copy" }).click();
  await expect(along(page, "cup, 2 of 2")).toBeChecked();
  await expect(along(page, "cup, 1 of 2")).not.toBeChecked();
});

test("a move there and back leaves nothing to undo", async ({ page, request }) => {
  await stagedScene(request);
  await openSet(page);
  await list(page).selectOption("cabinet");
  await page.getByLabel("Color").fill("#112233");
  await list(page).selectOption("lamp");
  await spotOf(page, "lamp").press("ArrowRight");
  await page.keyboard.press("ArrowLeft");
  await undo(page).click();
  // What it takes back is the color.
  await expect(list(page).getByRole("option", { selected: true })).toHaveText("cabinet");
  await expect(page.getByLabel("Color")).not.toHaveValue("#112233");
  await expect(undo(page)).toBeDisabled();
});

test("a press on a rug's own handle stays with the rug, and another there goes under it", async ({ page, request }) => {
  await withTable(request);
  await openSet(page);
  const chosen = list(page).getByRole("option", { selected: true });
  // Pressed beside the table, so its handle, which is over the table, has the focus.
  await click(page, [0.4, 0.7]);
  await expect(chosen).toHaveText("rug");
  await expect(spotOf(page, "rug")).toBeFocused();
  await click(page, [1.2, 1.5]);
  await expect(chosen).toHaveText("rug");
  await click(page, [1.2, 1.5]);
  await expect(chosen).not.toHaveText("rug");
});

test("nothing is changed while it's saved", async ({ page, request }) => {
  const call = await stagedScene(request);
  await openSet(page);
  await list(page).selectOption("bench");
  await spotOf(page, "bench").press("ArrowLeft");
  await expect(savingDoes(page)).toContainText("Saving can put out of date");
  let answer = () => {};
  const held = new Promise<void>((resolve) => (answer = resolve));
  await page.route(`**${SET}`, async (route) => {
    if (route.request().method() === "POST") await held;
    await route.fallback();
  });
  await save(page).click();
  await expect(page.getByRole("button", { name: "Saving…" })).toBeVisible();
  // Out of reach of the mouse and the keyboard.
  await page.keyboard.press("ControlOrMeta+z");
  await click(page, [0.7, 3.6]);
  await list(page).focus();
  await expect(list(page)).not.toBeFocused();
  await expect(spotOf(page, "bench")).toHaveAccessibleName(/^bench, 3\.20 m/);
  answer();
  await expect(page).toHaveURL(PANEL);
  expect(named(await setOf(call), "bench")[0].center[0]).toBe(3.2);
});

test("a measure is typed without touching the others, and a name can't be left empty", async ({ page, request }) => {
  const call = await stagedScene(request);
  const set = await setOf(call);
  // As a model can write them: wider than the room, and not to the centimetre.
  const odd = { ...set.shapes[0], size: [7.1234, 0.5, 1], center: [2.01234, 4.4, 0.5] };
  await call("PUT", SET, { data: { ...set, shapes: [odd, ...set.shapes.slice(1)] } });
  await openSet(page);
  await list(page).selectOption("cabinet");
  await field(page, "Depth").fill("0.");
  await field(page, "Depth").fill("0.62");
  await field(page, "From the entrance").fill("4");
  await page.getByLabel("Name").fill("");
  // Asked of a set whose pieces all have a name.
  await expect(savingDoes(page)).toHaveText("Saving puts nothing more out of date.");
  await page.getByLabel("Name").blur();
  await expect(page.getByLabel("Name")).toHaveValue("cabinet");
  await saved(page);
  expect((await setOf(call)).shapes[0]).toEqual({ ...odd, size: [7.1234, 0.62, 1], center: [2.01234, 4, 0.5] });
});

test("Undo during a drag lets go of a piece whose place another takes", async ({ page, request }) => {
  const call = await stagedScene(request);
  const before = await setOf(call);
  await openSet(page);
  await list(page).selectOption("cabinet");
  await page.getByRole("button", { name: "Remove" }).click();
  // The post is the first now.
  await list(page).selectOption("post");
  const from = await onPlan(page, [0.7, 3.6]);
  await page.mouse.move(from.x, from.y);
  await page.mouse.down();
  await page.mouse.move(from.x + 30, from.y, { steps: 3 });
  for (let time = 0; time < 2; time++) await page.keyboard.press("ControlOrMeta+z");
  await expect(list(page).getByRole("option", { selected: true })).toHaveText("cabinet");
  await page.mouse.move(from.x + 60, from.y + 30, { steps: 3 });
  await page.mouse.up();
  await expect(undo(page)).toBeDisabled();
  await expect(save(page)).toBeDisabled();
  expect(await setOf(call)).toEqual(before);
});

test("the focus stays on the page when Undo takes away what had it", async ({ page, request }) => {
  await stagedScene(request);
  await openSet(page);
  await page.getByRole("button", { name: "Add a box" }).click();
  await spotOf(page, "box").focus();
  await page.keyboard.press("ControlOrMeta+z");
  await expect(list(page)).toBeFocused();
  await expect(list(page)).toHaveValue("");
});

test("leaving with a piece moved asks first", async ({ page, request }) => {
  await stagedScene(request);
  await openSet(page);
  await list(page).selectOption("bench");
  await spotOf(page, "bench").press("ArrowLeft");
  await page.getByRole("link", { name: "Cancel" }).click();
  const question = page.getByRole("dialog", { name: "Leave without saving?" });
  await question.getByRole("button", { name: "Keep editing" }).click();
  await expect(spotOf(page, "bench")).toHaveAccessibleName(/^bench, 3\.20 m/);
  expect(await asksBeforeLeaving(page)).toBe(true);
});

test("a set made again while the page is open holds the save back, and is taken at once or offered over what's changed", async ({
  page,
  request,
}) => {
  const call = await stagedScene(request);
  const again = () => call("POST", "/projects/night-signal/assets/location/lighthouse/jobs?step=set");
  const before = await setOf(call);
  await call("PUT", SET, { data: { ...before, shapes: before.shapes.slice(0, 2) } });
  await again();
  await openSet(page);
  await list(page).selectOption("post");
  await moveJobs(request, "finish");
  // Nothing was changed, so the page goes on from it: with all four, and its signs, and none chosen yet.
  await expect(list(page).getByRole("option")).toHaveCount(5 + before.signs.length);
  await expect(list(page)).toHaveValue("");

  await again();
  await moveJobs(request, "start");
  await page.reload();
  await list(page).selectOption("post");
  await spotOf(page, "post").press("ArrowRight");
  await expect(save(page)).toBeDisabled();
  await expect(page.getByText("wait until what's being made is done to save")).toBeVisible();
  await moveJobs(request, "finish");
  await expect(save(page)).toBeEnabled();
});

test("a set saved in another tab is told of before it's saved over, and opened only when asked", async ({ page, request }) => {
  const call = await stagedScene(request);
  const before = await setOf(call);
  await openSet(page);
  await call("PUT", SET, { data: { ...before, shapes: before.shapes.slice(0, 2) } });
  await list(page).selectOption("bench");
  await spotOf(page, "bench").press("ArrowLeft");
  await expect(newerSet(page)).toBeVisible();
  await expect(spotOf(page, "bench")).toHaveAccessibleName(/^bench, 3\.20 m/);

  // Its load stopped, as the browser's own button does, everything's as it was.
  let stopped = () => {};
  const untilStopped = new Promise<void>((resolve) => (stopped = resolve));
  await page.route(`**${SET}`, async (route) => {
    if (route.request().isNavigationRequest()) await untilStopped;
    await route.fallback().catch(() => {});
  });
  const loading = page.waitForRequest((each) => each.isNavigationRequest());
  const open = async (noWaitAfter = false) => {
    await page.getByRole("button", { name: "Open the new set" }).click();
    await page.getByRole("dialog", { name: "Open the new set?" }).getByRole("button", { name: "Open it" }).click({ noWaitAfter });
  };
  await open(true);
  await loading;
  await (await page.context().newCDPSession(page)).send("Page.stopLoading");
  stopped();
  await expect(page.getByRole("button", { name: "Open the new set" })).toBeEnabled();
  await expect(spotOf(page, "bench")).toHaveAccessibleName(/^bench, 3\.20 m/);

  await open();
  await expect(list(page).getByRole("option")).toHaveCount(3 + before.signs.length);
  await expect(newerSet(page)).toHaveCount(0);
  await expect(save(page)).toBeDisabled();
});

test("a save over a set the page wasn't told of is refused first, and then saved over on purpose", async ({ page, request }) => {
  const call = await stagedScene(request);
  const before = await setOf(call);
  await openSet(page);
  await call("PUT", SET, { data: { ...before, shapes: before.shapes.slice(0, 2) } });
  // The page's first action is the check.
  let failed = false;
  await page.route(`**${SET}`, (route) => {
    if (failed || route.request().method() !== "POST") return route.fallback();
    failed = true;
    return route.abort();
  });
  await list(page).selectOption("bench");
  await spotOf(page, "bench").press("ArrowLeft");
  await expect(savingDoes(page)).toHaveText("What saving puts out of date couldn't be found out.");
  await expect(newerSet(page)).toHaveCount(0);
  await save(page).click();
  await expect(page.getByRole("alert").filter({ hasText: "Nothing was saved: Lighthouse's set is take 2 now" })).toBeVisible();
  await expect(newerSet(page)).toBeVisible();
  expect((await setOf(call)).shapes).toHaveLength(2);
  await saved(page);
  expect((await setOf(call)).shapes).toHaveLength(4);
});

test("what saving does is asked again once something's made, and doesn't name what's out of date already", async ({ page, request }) => {
  const call = await stagedScene(request);
  const before = await setOf(call);
  await call("PUT", SET, { data: { ...before, shapes: [...before.shapes].reverse() } });
  await call("POST", "/projects/night-signal/scenes/1/jobs", { data: { action: "run_all" } });
  await openSet(page);
  await list(page).selectOption("bench");
  await field(page, "Height over the floor").fill("0.02");
  await expect(savingDoes(page)).toHaveText("Saving puts nothing more out of date.");
  await moveJobs(request, "finish");
  await expect(savingDoes(page)).toContainText("Saving can put out of date: Plate ×2,");
});

for (const [how, end] of [
  ["is ended", endSession],
  // The cookie lasts no longer than the session.
  ["has lasted its time", (context: BrowserContext) => context.clearCookies()],
] as const) {
  test(`what's changed is kept when the session ${how}, and saved once it's logged in again`, async ({ page, context, request }) => {
    const call = await stagedScene(request);
    await openSet(page);
    await end(context, request);
    await list(page).selectOption("bench");
    await spotOf(page, "bench").press("ArrowLeft");
    const refused = page.getByTestId("session-refused");
    await expect(refused).toContainText("Your session has ended");
    await expect(save(page)).toBeDisabled();
    const [other] = await Promise.all([context.waitForEvent("page"), page.getByRole("link", { name: "Log in again" }).click()]);
    await logIn(other, "alice", ALICE_PASSWORD);
    await expect(other).toHaveURL("/");
    await page.evaluate(() => window.dispatchEvent(new Event("focus")));
    await expect(refused).toHaveCount(0);
    await expect(spotOf(page, "bench")).toHaveAccessibleName(/^bench, 3\.20 m/);

    // Again, as it's saved.
    await expect(savingDoes(page)).toContainText("Saving can put out of date");
    await end(context, request);
    await save(page).click();
    await expect(refused).toContainText("Your session has ended");
    await expect(spotOf(page, "bench")).toHaveAccessibleName(/^bench, 3\.20 m/);
    expect(named(await setOf(call), "bench")[0].center[0]).toBe(3.3);
  });
}

test("a save that gets no answer says so, and what's changed stays", async ({ page, request }) => {
  const call = await stagedScene(request);
  await openSet(page);
  await list(page).selectOption("bench");
  await spotOf(page, "bench").press("ArrowLeft");
  await expect(savingDoes(page)).toContainText("Saving can put out of date");
  await page.context().setOffline(true);
  await save(page).click();
  await expect(page.getByRole("alert").filter({ hasText: "Mythra didn't answer, so this may or may not be saved." })).toBeVisible();
  await page.context().setOffline(false);
  await saved(page);
  expect(named(await setOf(call), "bench")[0].center[0]).toBe(3.2);
});

test("a place without a set in use has nothing to change by hand", async ({ page, request }) => {
  const call = await project(request);
  await openScene(page);
  // Not staged in 3D.
  expect((await page.goto(SET))!.status()).toBe(404);
  await call("PUT", "/projects/night-signal/workflow", { data: { workflow: "film", choices: { staging: "three_d" } } });
  expect((await page.goto("/projects/night-signal/locations/attic/set"))!.status()).toBe(404);
  await page.goto(SET);
  await expect(page).toHaveURL(PANEL);
  await expect(drawer(page).getByRole("link", { name: "Change it by hand" })).toHaveCount(0);
});

const needed = (call: Call, needed: boolean) =>
  call("PUT", "/projects/night-signal/assets/location/lighthouse/settings?step=set", { data: { needed } });
/** What the page says of a set it can't be saved in any more. */
const gone = (page: Page) => page.getByTestId("gone");
const comeBack = (page: Page) => page.evaluate(() => window.dispatchEvent(new Event("focus")));

test("what's changed stays when the set is turned off elsewhere and a job moves on, and is saved once it's on again", async ({
  page,
  request,
}) => {
  const call = await stagedScene(request);
  await call("POST", "/projects/night-signal/scenes/1/jobs", { data: { action: "redo", step: "music" } });
  await openSet(page);
  await list(page).selectOption("bench");
  await spotOf(page, "bench").press("ArrowLeft");
  await expect(savingDoes(page)).toContainText("Saving can put out of date");
  await needed(call, false);
  await moveJobs(request, "finish");
  await expect(gone(page)).toContainText("Lighthouse has no set in use now, so this can't be saved.");
  await expect(page).toHaveURL(SET);
  await expect(spotOf(page, "bench")).toHaveAccessibleName(/^bench, 3\.20 m/);
  await expect(save(page)).toBeDisabled();
  await expect(savingDoes(page)).toHaveCount(0);
  // It can still be worked on.
  await spotOf(page, "bench").press("ArrowLeft");

  await comeBack(page);
  await expect(gone(page)).toBeVisible();
  // Nothing is heard of it: the page isn't loaded again, which would take what's changed away.
  await page.route(SET, (route) => (route.request().method() === "POST" ? route.abort() : route.fallback()));
  const asked = page.waitForEvent("requestfailed");
  await comeBack(page);
  await asked;
  await expect(gone(page)).toBeVisible();
  await page.unroute(SET);
  await needed(call, true);
  await comeBack(page);
  await expect(gone(page)).toHaveCount(0);
  await expect(savingDoes(page)).toContainText("Saving can put out of date");
  await saved(page);
  expect(named(await setOf(call), "bench")[0].center[0]).toBe(3.1);

  // Opened now, it leads to the panel as ever, and so does one without changes as it's loaded again.
  await page.goto(SET);
  await expect(list(page)).toBeVisible();
  await call("POST", "/projects/night-signal/scenes/1/jobs", { data: { action: "redo", step: "music" } });
  await page.reload();
  await needed(call, false);
  await moveJobs(request, "finish");
  await expect(page).toHaveURL(PANEL);
});

test("what's changed in a set that's gone stays when the session's cookie goes too", async ({ page, request, context }) => {
  const call = await stagedScene(request);
  await openSet(page);
  await needed(call, false);
  await list(page).selectOption("bench");
  await spotOf(page, "bench").press("ArrowLeft");
  await expect(gone(page)).toBeVisible();
  const cookies = await context.cookies();
  await context.clearCookies();
  await comeBack(page);
  await expect(page.getByRole("link", { name: "Log in again" })).toBeVisible();
  await expect(page).toHaveURL(SET);
  await expect(spotOf(page, "bench")).toHaveAccessibleName(/^bench, 3\.20 m/);

  await context.addCookies(cookies);
  await needed(call, true);
  await comeBack(page);
  await expect(gone(page)).toHaveCount(0);
  await expect(page.getByRole("link", { name: "Log in again" })).toHaveCount(0);
  await saved(page);
  expect(named(await setOf(call), "bench")[0].center[0]).toBe(3.2);
});

test("a page whose set is gone stays while there's something to make again", async ({ page, request }) => {
  const call = await stagedScene(request);
  await openSet(page);
  await needed(call, false);
  await list(page).selectOption("bench");
  await spotOf(page, "bench").press("ArrowLeft");
  await expect(gone(page)).toBeVisible();
  await page.keyboard.press("Control+z");
  await comeBack(page);
  await expect(gone(page)).toBeVisible();
  await expect(spotOf(page, "bench")).toHaveAccessibleName(/^bench, 3\.30 m/);
  await page.keyboard.press("Control+Shift+z");
  await expect(spotOf(page, "bench")).toHaveAccessibleName(/^bench, 3\.20 m/);
  await expect(page).toHaveURL(SET);
});

test("a job that ends while nothing is heard of the set is made up for by itself", async ({ page, request }) => {
  const call = await stagedScene(request);
  await call("POST", "/projects/night-signal/assets/location/lighthouse/jobs?step=set");
  await moveJobs(request, "start");
  await openSet(page);
  await list(page).selectOption("bench");
  await spotOf(page, "bench").press("ArrowLeft");
  await expect(savingDoes(page)).toContainText("Saving can put out of date");
  await page.route(SET, (route) => (route.request().method() === "POST" ? route.abort() : route.fallback()));
  const asked = page.waitForEvent("requestfailed");
  await moveJobs(request, "finish");
  await asked;
  const waits = page.getByText("wait until what's being made is done to save");
  await expect(waits).toBeVisible();
  await page.unroute(SET);
  await expect(waits).toHaveCount(0, { timeout: 15_000 });
  await expect(spotOf(page, "bench")).toHaveAccessibleName(/^bench, 3\.20 m/);
});

test("what's changed stays when the project isn't staged in 3D any more", async ({ page, request }) => {
  const call = await stagedScene(request);
  await call("POST", "/projects/night-signal/scenes/1/jobs", { data: { action: "redo", step: "music" } });
  await openSet(page);
  await list(page).selectOption("bench");
  await spotOf(page, "bench").press("ArrowLeft");
  await call("PUT", "/projects/night-signal/workflow", { data: { workflow: "film", choices: {} } });
  await moveJobs(request, "finish");
  await expect(gone(page)).toContainText("Lighthouse isn't in the project any more");
  await expect(spotOf(page, "bench")).toHaveAccessibleName(/^bench, 3\.20 m/);
});

test("with the set turned off elsewhere, the check says so, and the save is refused", async ({ page, request }) => {
  const call = await stagedScene(request);
  await openSet(page);
  await needed(call, false);
  await list(page).selectOption("bench");
  await spotOf(page, "bench").press("ArrowLeft");
  await expect(gone(page)).toContainText("Lighthouse has no set in use now");
  await expect(savingDoes(page)).toHaveCount(0);
  await expect(save(page)).toBeDisabled();
  // Turned off only once the check has answered, it's the save that finds it out.
  await needed(call, true);
  await comeBack(page);
  await expect(savingDoes(page)).toContainText("Saving can put out of date");
  await needed(call, false);
  await save(page).click();
  await expect(page.getByRole("alert").filter({ hasText: "Nothing was saved: Lighthouse has no set now" })).toBeVisible();
  await expect(gone(page)).toBeVisible();
});

test("a set that's turned off leads to where it's turned on again", async ({ page, request }) => {
  const call = await stagedScene(request);
  await call("PUT", "/projects/night-signal/assets/location/lighthouse/settings?step=set", { data: { needed: false } });
  await openScene(page);
  await page.goto(SET);
  await expect(page).toHaveURL(PANEL);
  await expect(drawer(page).getByRole("checkbox", { name: "Needs a set" })).not.toBeChecked();
  await expect(drawer(page).getByRole("link", { name: "Change it by hand" })).toHaveCount(0);
});

test("in the room a press chooses what the plan has under something else, and a drag of it turns the room", async ({ page, request }) => {
  const call = await stagedScene(request);
  const before = await setOf(call);
  const stool = shape("stool", "cylinder", [2, 3.4, 0.3], [0.5, 0.5, 0.6]);
  await call("PUT", SET, { data: { ...before, shapes: [...before.shapes, stool] } });
  await call("POST", "/projects/night-signal/scenes/1/jobs", { data: { action: "run_all" } });
  await moveJobs(request, "finish");
  await openSet(page);
  const chosen = list(page).getByRole("option", { selected: true });
  await click(page, [2, 3.4]);
  await expect(chosen).toHaveText("lamp");

  await lookRound(page);
  const { x, y } = await inRoom(page, [2, 3.4, 0.6]);
  await page.mouse.click(x, y);
  await expect(chosen).toHaveText("stool");
  const { data } = await seen(page);
  await page.mouse.down();
  await page.mouse.move(x + 50, y, { steps: 4 });
  await page.mouse.up();
  await seesAnother(page, data);
  await expect(undo(page)).toBeDisabled();
  await page.getByRole("button", { name: "Start view" }).click();
  await seesAgain(page, data);

  // It's moved with the fields, which the room follows, and the plan has it there too.
  await field(page, "From the left wall").fill("1.3");
  await seesAnother(page, data);
  await expect(savingDoes(page)).toContainText("Saving can put out of date: Plate ×2,");
  const there = await inRoom(page, [1.3, 3.4, 0.6]);
  await list(page).selectOption("bench");
  await page.mouse.click(there.x, there.y);
  await expect(chosen).toHaveText("stool");
  await fromAbove(page).click();
  await expect(spotOf(page, "stool")).toHaveAccessibleName("stool, 1.30 m from the left wall and 3.40 m from the entrance");
  await saved(page);
  expect(await setOf(call)).toEqual({ ...before, shapes: [...before.shapes, { ...stool, center: [1.3, 3.4, 0.3] }] });
});

test("pressed again in the room it's what's behind, and a drag turns the room and chooses nothing", async ({ page, request }) => {
  const call = await stagedScene(request);
  const before = await setOf(call);
  // One right behind the other, as they're seen from where the room opens.
  const eye = new Vector3(...startView([4, 6, 3], 4 / 3).eye);
  const bench = new Vector3(3.3, 2.6, 0.45);
  const way = bench.clone().sub(eye).normalize();
  const behind = bench.clone().addScaledVector(way, -1.2).toArray();
  await call("PUT", SET, { data: { ...before, shapes: [...before.shapes, shape("crate", "box", behind, [0.3, 0.3, 0.3])] } });
  await openSet(page);
  await lookRound(page);
  const chosen = list(page).getByRole("option", { selected: true });
  const place = await inRoom(page, [3.3, 2.6, 0.45]);
  for (const name of ["crate", "bench", "crate"]) {
    await page.mouse.click(place.x, place.y);
    await expect(chosen).toHaveText(name);
  }
  await list(page).selectOption("post");
  const { data } = await seen(page);
  await page.mouse.move(place.x, place.y);
  await page.mouse.down();
  await page.mouse.move(place.x + 60, place.y, { steps: 4 });
  await page.mouse.up();
  await seesAnother(page, data);
  await expect(chosen).toHaveText("post");
  await expect(undo(page)).toBeDisabled();
  await page.getByRole("button", { name: "Start view" }).click();
  await seesAgain(page, data);
});

test("the room shows each change on the same canvas, also as Undo takes it back, and from where it was seen", async ({ page, request }) => {
  await stagedScene(request);
  // Light, where what's around the room, and the marks in it, are the dark theme's all the same.
  await page.emulateMedia({ colorScheme: "light" });
  await openSet(page);
  await lookRound(page);
  await list(page).selectOption("cabinet");
  const canvas = (await room(page).locator("canvas").elementHandle())!;
  await room(page).getByRole("img", { name: "The set from outside" }).focus();
  await page.keyboard.press("ArrowLeft");
  const first = await seen(page);
  expect(first.green()).toBe(0);
  await page.getByLabel("Color").fill("#00ff00");
  await expect.poll(async () => (await seen(page)).green()).toBeGreaterThan(200);
  const coloured = await seen(page);
  await fromAbove(page).click();
  await expect(room(page)).toHaveCount(0);
  await lookRound(page);
  await seesAgain(page, coloured.data);

  const again = (await room(page).locator("canvas").elementHandle())!;
  await field(page, "Height").fill("2.5");
  await seesAnother(page, coloured.data);
  for (let time = 0; time < 2; time++) await undo(page).click();
  await seesAgain(page, first.data);
  // A piece more, and one that's taken out.
  await page.getByRole("button", { name: "Remove" }).click();
  await seesAnother(page, first.data);
  await undo(page).click();
  await seesAgain(page, first.data);
  expect(await again.evaluate((each) => each.isConnected && document.querySelectorAll("canvas").length)).toBe(1);
  expect(await canvas.evaluate((each) => each.isConnected)).toBe(false);
});

test("a newer set that's opened is what the room shows too", async ({ page, request }) => {
  const call = await stagedScene(request);
  const before = await setOf(call);
  await call("PUT", SET, { data: { ...before, room: { ...before.room, width: 6 }, surfaces: { ...before.surfaces, floor: "#00ff00" } } });
  await call("POST", "/projects/night-signal/assets/location/lighthouse/jobs?step=set");
  await openSet(page);
  await lookRound(page);
  await expect.poll(async () => (await seen(page)).green()).toBeGreaterThan(1000);
  await page.getByRole("img", { name: "The set from outside" }).focus();
  await page.keyboard.press("ArrowLeft");
  // Made again meanwhile, as it was first.
  await moveJobs(request, "finish");
  await expect(field(page, "Width")).toHaveValue("4");
  await expect.poll(async () => (await seen(page)).green()).toBe(0);
  expect(await page.locator("canvas").count()).toBe(1);
  await page.getByRole("button", { name: "Start view" }).click();
  const bench = await inRoom(page, [3.3, 2.6, 0.45]);
  await page.mouse.click(bench.x, bench.y);
  await expect(list(page).getByRole("option", { selected: true })).toHaveText("bench");
});

test("a sign is moved along its wall, and up it, lit and taken out, with a mouse, the keyboard and its fields", async ({ page, request }) => {
  const call = await stagedScene(request);
  const before = await setOf(call);
  const at = (set: LocationSet, name: string) => set.signs.find((each) => each.name === name)!;
  await openSet(page);
  // Off its wall, it stays on it.
  await drag(page, [1.6, 5.98], [2.6, 4]);
  await expect(list(page).getByRole("option", { selected: true })).toHaveText("poster");
  await expect(spotOf(page, "poster")).toHaveAccessibleName(/^poster, 2\.[56]\d m from the left wall and 6\.00 m from the entrance$/);
  await expect(spotOf(page, "poster")).toBeFocused();
  for (let time = 0; time < 9; time++) await page.keyboard.press("Shift+ArrowRight");
  // As far as the wall goes.
  await expect(field(page, "From the left wall")).toHaveValue("3.4");
  await page.keyboard.press("ArrowUp");
  await expect(field(page, "From the left wall")).toHaveValue("3.4");
  await expect(field(page, "Height over the floor")).toHaveValue("1.3");
  await field(page, "Height over the floor").fill("0.5");
  await page.getByRole("checkbox", { name: "Lit from inside" }).check();
  await expect(savingDoes(page)).toContainText("Saving can put out of date: Plate ×2,");

  // In the room it's pressed where it hangs now.
  await lookRound(page);
  const clock = await inRoom(page, [0, 2.2, 2]);
  await page.mouse.click(clock.x, clock.y);
  await expect(list(page).getByRole("option", { selected: true })).toHaveText("clock");
  await field(page, "From the entrance").fill("3.2");
  const moved = await inRoom(page, [0, 3.5, 2]);
  await list(page).selectOption("way out");
  await page.mouse.click(moved.x, moved.y);
  await expect(list(page).getByRole("option", { selected: true })).toHaveText("clock");
  await list(page).selectOption("way out");
  await page.getByRole("button", { name: "Remove" }).click();
  await expect(list(page).getByRole("option", { name: "way out" })).toHaveCount(0);
  await undo(page).click();
  await expect(list(page).getByRole("option", { selected: true })).toHaveText("way out");
  await page.getByRole("button", { name: "Remove" }).click();
  await saved(page);

  const after = await setOf(call);
  expect(after.signs.map(({ name }) => name)).toEqual(["poster", "clock"]);
  expect(at(after, "poster")).toEqual({ ...at(before, "poster"), at: [3.4, 6, 0.9], glow: true });
  expect(at(after, "clock")).toEqual({ ...at(before, "clock"), at: [0, 3.2, 2] });
  expect(after.shapes).toEqual(before.shapes);
});

test("the room itself is made another size and color, in other words, and what's at its walls goes along", async ({ page, request }) => {
  const call = await stagedScene(request);
  const before = await setOf(call);
  const door = shape("back door", "box", [3, 5.96, 1], [0.9, 0.08, 2]);
  await call("PUT", SET, { data: { ...before, shapes: [...before.shapes, door] } });
  await call("POST", "/projects/night-signal/scenes/1/jobs", { data: { action: "run_all" } });
  await moveJobs(request, "finish");
  await openSet(page);
  // By way of a room that's smaller than what's in it, and of another field.
  await field(page, "Depth").fill("1");
  await field(page, "Width").fill("5");
  await field(page, "Depth").fill("7.5");
  await expect(savingDoes(page)).toContainText("Saving can put out of date: Plate ×2,");
  await list(page).selectOption("back door");
  await expect(field(page, "From the entrance")).toHaveValue("7.46");
  await page.getByRole("button", { name: "The room itself" }).click();
  await expect(list(page)).toBeFocused();
  await expect(field(page, "Depth")).toHaveValue("7.5");
  await page.getByLabel("Walls").fill("#203040");
  const words = page.getByLabel("What the place looks like");
  await expect(words).toHaveValue("a cold lamp room");
  await words.fill("a warm lamp room");
  await undo(page).click();
  await expect(words).toHaveValue("a cold lamp room");
  await page.getByRole("button", { name: "Redo" }).click();
  await lookRound(page);
  await expect(words).toHaveValue("a warm lamp room");
  await saved(page);

  expect(await setOf(call)).toEqual({
    ...before,
    room: { width: 5, depth: 7.5, height: 3 },
    surfaces: { ...before.surfaces, walls: "#203040" },
    look: "a warm lamp room",
    shapes: [...before.shapes, { ...door, center: [3, 7.46, 1] }],
    signs: before.signs.map((sign) => (sign.wall === "back" ? { ...sign, at: [1.6, 7.5, 1.7] } : sign)),
  });
});

test("taken back, another size of the room leaves what had been done before it: to the room, and to a piece", async ({ page, request }) => {
  const call = await withTable(request);
  const before = await setOf(call);
  await openSet(page);
  const depth = field(page, "Depth");
  const typed = async (length: string) => {
    await depth.fill(length);
    await depth.blur();
  };
  // Each typed by itself: from the second, back to one that's smaller than what's in it, and on from there.
  await typed("1");
  await typed("7");
  await undo(page).click();
  await expect(depth).toHaveValue("1");
  await typed("6");
  await expect(save(page)).toBeDisabled();
  await undo(page).click();
  await undo(page).click();
  await expect(undo(page)).toBeDisabled();

  // A cup over the floor, on its way from the table onto the cabinet, with the room and a sign changed meanwhile.
  await list(page).selectOption("cup");
  await field(page, "From the left wall").fill("2.5");
  await list(page).selectOption("poster");
  await field(page, "From the left wall").fill("2");
  await list(page).selectOption("");
  await typed("7");
  await undo(page).click();
  await expect(list(page)).toHaveValue("");
  await undo(page).click();
  await expect(list(page).getByRole("option", { selected: true })).toHaveText("poster");
  await expect(field(page, "From the left wall")).toHaveValue("1.6");
  await list(page).selectOption("cup");
  await field(page, "From the left wall").fill("2.9");
  await field(page, "From the entrance").fill("4.4");
  await expect(field(page, "Height over the floor")).toHaveValue("1");
  await saved(page);
  const after = await setOf(call);
  expect(named(after, "cup")[0].center).toEqual([2.9, 4.4, 1.05]);
  expect({ ...after, shapes: [] }).toEqual({ ...before, shapes: [] });
});

test("a sign moved there and back leaves nothing to undo, nor does the room", async ({ page, request }) => {
  await stagedScene(request);
  await openSet(page);
  await list(page).selectOption("poster");
  await spotOf(page, "poster").press("ArrowRight");
  await page.keyboard.press("ArrowLeft");
  await expect(undo(page)).toBeDisabled();
  await list(page).selectOption("");
  await field(page, "Width").fill("5");
  await field(page, "Width").fill("4");
  await page.getByLabel("What the place looks like").fill("a warm lamp room");
  await page.getByLabel("What the place looks like").fill("a cold lamp room");
  await expect(undo(page)).toBeDisabled();
});

test("the room stays as it is when its set is turned off elsewhere, and holds still while it's saved", async ({ page, request }) => {
  const call = await stagedScene(request);
  await call("POST", "/projects/night-signal/scenes/1/jobs", { data: { action: "redo", step: "music" } });
  await openSet(page);
  await lookRound(page);
  await list(page).selectOption("bench");
  await field(page, "From the left wall").fill("3.1");
  const { data } = await seen(page);
  const canvas = (await room(page).locator("canvas").elementHandle())!;
  await needed(call, false);
  await moveJobs(request, "finish");
  await expect(gone(page)).toContainText("Lighthouse has no set in use now");
  await seesAgain(page, data);
  const [cabinet, bench] = [await inRoom(page, [2.9, 4.4, 0.5]), await inRoom(page, [3.1, 2.6, 0.45])];
  await page.mouse.click(cabinet.x, cabinet.y);
  await expect(list(page).getByRole("option", { selected: true })).toHaveText("cabinet");
  await page.mouse.click(bench.x, bench.y);
  await needed(call, true);
  await comeBack(page);
  await expect(savingDoes(page)).toContainText("Saving can put out of date");
  expect(await canvas.evaluate((each) => each.isConnected)).toBe(true);

  let answer = () => {};
  const held = new Promise<void>((resolve) => (answer = resolve));
  await page.route(`**${SET}`, async (route) => {
    if (route.request().method() === "POST") await held;
    await route.fallback();
  });
  await save(page).click();
  await expect(page.getByRole("button", { name: "Saving…" })).toBeVisible();
  await page.mouse.click(cabinet.x, cabinet.y);
  await page.mouse.move(cabinet.x, cabinet.y);
  await page.mouse.down();
  await page.mouse.move(cabinet.x + 60, cabinet.y, { steps: 4 });
  await page.mouse.up();
  await expect(list(page).getByRole("option", { selected: true })).toHaveText("bench");
  await seesAgain(page, data);
  answer();
  await expect(page).toHaveURL(PANEL);
  expect(named(await setOf(call), "bench")[0].center[0]).toBe(3.1);
});

test("narrower and wider again leaves everything where it was, with the room's colors changed in between", async ({
  page,
  request,
}) => {
  const call = await stagedScene(request);
  const before = await setOf(call);
  await openSet(page);
  await field(page, "Width").fill("3");
  await field(page, "Width").blur();
  await page.getByLabel("Walls").fill("#203040");
  await field(page, "Width").fill("4");
  await saved(page);
  const after = await setOf(call);
  expect(after.surfaces.walls).toBe("#203040");
  expect([after.room, after.shapes]).toEqual([before.room, before.shapes]);
});

test("another set that's opened while a field of the room has the focus is what the field shows", async ({ page, request }) => {
  const call = await stagedScene(request);
  const before = await setOf(call);
  await call("PUT", SET, { data: { ...before, room: { ...before.room, width: 7 } } });
  await call("POST", "/projects/night-signal/assets/location/lighthouse/jobs?step=set");
  await openSet(page);
  await field(page, "Width").focus();
  await expect(field(page, "Width")).toHaveValue("7");
  await moveJobs(request, "finish");
  await expect(field(page, "Width")).toHaveValue("4");
});

test("a room made smaller says who's left outside, before it's saved", async ({ page, request }) => {
  await stagedScene(request);
  await openSet(page);
  await field(page, "Width").fill("2");
  await expect(savingDoes(page)).toContainText("In scene 1, visitor has no seat there any more.");
  await field(page, "Width").fill("4");
  await expect(savingDoes(page)).toHaveCount(0);
  await expect(save(page)).toBeDisabled();
});

test("without WebGL the room says so, and the plan and the fields have everything", async ({ page, request }) => {
  const call = await stagedScene(request);
  await page.addInitScript(() => {
    const real = HTMLCanvasElement.prototype.getContext;
    HTMLCanvasElement.prototype.getContext = function (this: HTMLCanvasElement, kind: string, ...rest: unknown[]) {
      return kind.startsWith("webgl") ? null : Reflect.apply(real, this, [kind, ...rest]);
    } as typeof real;
  });
  await openSet(page);
  await page.getByRole("button", { name: "Look round" }).click();
  await expect(room(page).getByRole("status")).toHaveText(
    "The room can't be drawn in 3D in this browser. From above has everything there is to change.",
  );
  await list(page).selectOption("bench");
  await field(page, "From the left wall").fill("3.1");
  await fromAbove(page).click();
  await spotOf(page, "bench").press("ArrowLeft");
  await list(page).selectOption("poster");
  await spotOf(page, "poster").press("ArrowRight");
  await saved(page);
  const after = await setOf(call);
  expect([named(after, "bench")[0].center[0], after.signs[0].at[0]]).toEqual([3, 1.7]);
});

for (const [width, height] of [[375, 667], [360, 640], [360, 740], [387, 761], [390, 780], [390, 844], [390, 915]]) {
  test(`on a phone of ${width} by ${height}, a field is in sight once something's changed, and the keyboard goes to it`, async ({
    page,
    request,
  }) => {
    await page.setViewportSize({ width, height });
    await stagedScene(request);
    await openSet(page);
    // With someone who's left outside, there's the most to say of it.
    await field(page, "Width").fill("2");
    await expect(savingDoes(page)).toContainText("visitor has no seat there any more.");
    /** Whether all of a field, its name too, can be seen and pressed. */
    const inSight = (control: Locator) =>
      control.evaluate((input) => {
        const { left, right, top, bottom } = input.closest("label")!.getBoundingClientRect();
        const around = input.getBoundingClientRect();
        const spots = [[left + 2, top + 2], [(around.left + around.right) / 2, around.top + 2], [(around.left + around.right) / 2, around.bottom - 2]];
        const seen = spots.every(([x, y]) => input.closest("label")!.contains(document.elementFromPoint(x, y)));
        return seen && top >= 0 && bottom <= window.innerHeight && right <= window.innerWidth;
      });
    for (const round of [false, true]) {
      if (round) await lookRound(page);
      await page.getByLabel("What the place looks like").focus();
      for (const label of ["Floor", "Ceiling", "Walls", "Height", "Depth", "Width"]) {
        await page.keyboard.press("Shift+Tab");
        const control = ["Floor", "Ceiling", "Walls"].includes(label) ? page.getByLabel(label) : field(page, label);
        await expect(control).toBeFocused();
        await expect.poll(() => inSight(control), { message: label }).toBe(true);
      }
      expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(width);
    }
  });
}

test("on a tablet the plan stays while the fields scroll, and what the keyboard goes to isn't under it", async ({ page, request }) => {
  await page.setViewportSize({ width: 768, height: 1024 });
  await withTable(request);
  await openSet(page);
  await list(page).selectOption("bench");
  await page.getByLabel("Color").scrollIntoViewIfNeeded();
  await page.mouse.move(400, 900);
  await page.mouse.wheel(0, 400);
  await expect.poll(() => page.evaluate(() => window.scrollY)).toBeGreaterThan(100);
  await expect(page.getByRole("group", { name: "The plan, from above" })).toBeInViewport({ ratio: 0.99 });
  await expect(list(page)).toBeInViewport();
  await field(page, "Width").focus();
  const top = (await page.getByRole("region", { name: "The set from above" }).boundingBox())!;
  expect((await field(page, "Width").boundingBox())!.y).toBeGreaterThanOrEqual(top.y + top.height);
});

test.describe("on a phone", () => {
  test.use({ viewport: { width: 390, height: 844 }, hasTouch: true });

  test("a finger on the plan scrolls the page, and its handles can be taken hold of", async ({
    page,
    request,
  }) => {
    await withTable(request);
    await openSet(page);
    const wide = () => page.evaluate(() => document.documentElement.scrollWidth);
    const scrolled = () => page.evaluate(() => window.scrollY);
    const touch = await page.context().newCDPSession(page);
    const swipe = async (from: { x: number; y: number }, across: number, down: number) => {
      const tell = (type: "touchStart" | "touchMove" | "touchEnd", touchPoints: { x: number; y: number }[]) =>
        touch.send("Input.dispatchTouchEvent", { type, touchPoints });
      await tell("touchStart", [from]);
      for (let step = 1; step <= 6; step++) await tell("touchMove", [{ x: from.x + step * across, y: from.y + step * down }]);
      await tell("touchEnd", []);
    };
    const { x, y } = await onPlan(page, [3.3, 2.6]);
    await page.touchscreen.tap(x, y);
    await expect(spotOf(page, "bench")).toBeFocused();
    expect(await wide()).toBe(390);
    const handles: Locator[] = [spotOf(page, "bench"), turnOf(page, "bench")];
    for (const handle of handles) {
      const box = (await handle.boundingBox())!;
      expect(Math.min(box.width, box.height)).toBeGreaterThanOrEqual(44);
    }
    const before = await scrolled();
    await swipe(await onPlan(page, [3.3, 2.6]), -6, 4);
    await expect(spotOf(page, "bench")).not.toHaveAccessibleName(/^bench, 3\.30 m/);
    expect(await scrolled()).toBe(before);

    // Off the handles, it's the page that moves, which glides on after the finger has gone.
    const ended = await page.evaluateHandle(() => ({
      scroll: new Promise((resolve) => document.addEventListener("scrollend", resolve, { once: true })),
    }));
    await swipe(await onPlan(page, [1.2, 4.9]), 0, -30);
    await ended.evaluate(({ scroll }) => scroll.then(() => {}));
    expect(await scrolled()).toBeGreaterThan(before + 100);
    expect(await wide()).toBe(390);
  });

  test("a finger over what's chosen in the room turns it or scrolls the page, and moves nothing; a tap chooses", async ({ page, request }) => {
    await stagedScene(request);
    await openSet(page);
    await lookRound(page);
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(390);
    const chosen = list(page).getByRole("option", { selected: true });
    const bench = await inRoom(page, [3.3, 2.6, 0.45]);
    await page.touchscreen.tap(bench.x, bench.y);
    await expect(chosen).toHaveText("bench");
    const { data } = await seen(page);

    const touch = await page.context().newCDPSession(page);
    const finger = async (from: { x: number; y: number }, [across, down]: [number, number]) => {
      const tell = (type: "touchStart" | "touchMove" | "touchEnd", touchPoints: { x: number; y: number }[]) =>
        touch.send("Input.dispatchTouchEvent", { type, touchPoints });
      await tell("touchStart", [from]);
      for (let step = 1; step <= 8; step++) await tell("touchMove", [{ x: from.x + step * across, y: from.y + step * down }]);
      await tell("touchEnd", []);
    };
    const scrolled = () => page.evaluate(() => window.scrollY);
    const before = await scrolled();
    await finger(bench, [-10, 0]);
    await seesAnother(page, data);
    expect(await scrolled()).toBe(before);
    await page.getByRole("button", { name: "Start view" }).click();
    await seesAgain(page, data);
    await finger(await inRoom(page, [3.3, 2.6, 0.45]), [0, -30]);
    await expect.poll(scrolled).toBeGreaterThan(before + 100);
    await expect(field(page, "From the left wall")).toHaveValue("3.3");
    await expect(chosen).toHaveText("bench");
    await expect(undo(page)).toBeDisabled();
    // Beside something small, where there's nothing.
    await expect(room(page)).toBeInViewport({ ratio: 0.99 });
    const post = await inRoom(page, [0.7, 3.6, 2.2]);
    await page.touchscreen.tap(post.x, post.y - 12);
    await expect(chosen).toHaveText("post");
  });
});
