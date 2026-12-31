import { expect, test, type APIRequestContext, type Locator, type Page } from "@playwright/test";

import { apiState, makeReferences, moveJobs, openScene, produceScene, project, resetApi } from "./helpers";

test.beforeEach(async ({ request }) => {
  await resetApi(request);
});

// Night Signal's scene: a narrated shot with a gull's cry half a second in, then Mara's line, lip-synced, each on a
// clip of 4 s, with music under both.
const editorOf = (page: Page, name: string) => page.getByRole("dialog", { name, exact: true });
const sceneOf = async (request: APIRequestContext) => (await apiState(request)).scenes["night-signal"]["1"];
const stale = (slots: Record<string, { stale: boolean }>) =>
  Object.entries(slots)
    .filter(([, slot]) => slot.stale)
    .map(([key]) => key)
    .sort();
/** Makes one of the scene's steps, for every shot or for one, as its ▶ on the page does. */
async function makeStep(call: Awaited<ReturnType<typeof project>>, request: APIRequestContext, step: string, shot?: string) {
  await call("POST", "/projects/night-signal/scenes/1/jobs", { data: { step, shot } });
  await moveJobs(request, "finish");
}

test("the scene's editor trims a shot, moves and shortens an effect, shortens the music, and puts the scene together again", async ({
  page,
  request,
}) => {
  const call = await project(request, { scripted: true });
  await produceScene(call, request);
  await openScene(page);
  await page.getByRole("link", { name: "Edit the scene" }).click();
  await expect(page).toHaveURL("/projects/night-signal/scenes/1?edit=scene");
  const editor = editorOf(page, "Scene 1");
  const timeline = editor.getByRole("group", { name: "Timeline" });
  await expect(timeline.getByRole("button", { name: /^Shot \d: plays/ })).toHaveCount(2);
  await expect(editor.getByRole("button", { name: "Save", exact: true })).toBeDisabled();
  // Nothing is selected, so the scene's own opening and ending show.
  await expect(editor.getByRole("region", { name: "How the scene opens and ends" }).getByLabel("Fade out")).toHaveValue("1");

  // The music stops two seconds before the picture does.
  // (Its block is as long as its file plays, and the fake API's is a moment of silence.)
  await timeline.getByRole("button", { name: /^Music: from 0 s/ }).click();
  const music = editor.getByRole("region", { name: "Music" });
  // Left empty, it goes out with the picture, at 8 s.
  await expect(music.getByLabel("Goes out at")).toHaveAttribute("placeholder", "8");
  await music.getByLabel("Goes out at").fill("6");
  // Where it goes out at a time of its own, it fades over a second unless that's set.
  await expect(music.getByLabel("Fade out")).toHaveAttribute("placeholder", "1");

  // The gull cries a little later against the picture: arrow keys nudge the block that has the focus.
  const gull = timeline.getByRole("button", { name: /^Effect 1 of Shot 1/ });
  await gull.focus();
  await gull.press("ArrowRight");
  await gull.press("ArrowRight");
  await expect(gull).toHaveAccessibleName("Effect 1 of Shot 1: starts 0.7 s into the shot");
  const effect = editor.getByRole("region", { name: "Effect 1 · Shot 1" });
  await expect(effect.getByLabel("Starts, into the shot")).toHaveValue("0.7");
  // And it's shortened: half a second off its end, which fades out rather than stopping short. It lasts 1.5 s, and
  // can't be cut down to nothing.
  await effect.getByLabel("Cut from its end").fill("9");
  await effect.getByLabel("Cut from its end").blur();
  await expect(effect.getByLabel("Cut from its end")).toHaveValue("1.4");
  await effect.getByLabel("Cut from its end").fill("0.5");
  await effect.getByLabel("Fade out").fill("0.3");
  await expect(effect).toContainText("Plays 1 s of its 1.5 s");

  // A second off the end of shot 2, which a trim can't take from its line: the line lasts 2.5 s of its 4.
  await timeline.getByRole("button", { name: /^Shot 2: plays/ }).click();
  const shot = editor.getByRole("region", { name: "Shot 2" });
  await shot.getByLabel("Cut from its end").fill("3");
  await shot.getByLabel("Cut from its end").blur();
  await expect(shot.getByLabel("Cut from its end")).toHaveValue("1.5");
  await shot.getByLabel("Cut from its end").fill("1");
  await expect(timeline.getByRole("button", { name: "Shot 2: plays 3 s of its 4 s clip" })).toBeVisible();
  await expect(editor.getByLabel("Time", { exact: true })).toHaveText("0:00.0 / 0:07.0");

  await editor.getByRole("button", { name: "Undo" }).click();
  await expect(timeline.getByRole("button", { name: "Shot 2: plays 4 s of its 4 s clip" })).toBeVisible();
  await editor.getByRole("button", { name: "Redo" }).click();
  await expect(timeline.getByRole("button", { name: "Shot 2: plays 3 s of its 4 s clip" })).toBeVisible();

  // It plays what's there, from the scene's own files.
  await editor.getByRole("button", { name: "Play", exact: true }).click();
  await expect(editor.getByLabel("Time", { exact: true })).not.toHaveText("0:00.0 / 0:07.0");
  await editor.getByRole("button", { name: "Pause", exact: true }).click();
  await expect(editor.getByRole("button", { name: "Play", exact: true })).toBeVisible();

  await editor.getByRole("button", { name: "Save and put together" }).click();
  await expect(page).toHaveURL("/projects/night-signal/scenes/1");
  await expect(editor).toBeHidden();
  const { editing, slots } = await sceneOf(request);
  expect(editing.music).toMatchObject({ start_seconds: null, end_seconds: 6, offset_seconds: 0, gain_db: 0 });
  // What's edited about each shot, its effects' times included, is kept for its video take; the script keeps its plan.
  const unedited = {
    ...{ trim_start_seconds: 0, trim_end_seconds: 0, line_start_seconds: null, line_gain_db: 0, sound_gain_db: 0 },
    ...{ effects: {}, line_heard: null, effects_heard: {}, effects_removed: [] },
  };
  expect(editing.shots).toEqual({
    shot_01: { 1: { ...unedited, effects: {
      sfx_01: { start_seconds: 0.7, trim_start_seconds: 0, trim_end_seconds: 0.5, fade_out_seconds: 0.3, gain_db: 0, removed: false },
    } } },
    shot_02: { 1: { ...unedited, trim_end_seconds: 1 } },
  });
  expect(slots.script.takes).toHaveLength(1);
  expect(stale(slots)).toEqual(["assembly", "subtitles"]);
  // The captions first, then the scene, which is made from them.
  const jobs = (await apiState(request)).jobs.slice(-2);
  expect(jobs.map((job: { kind: string; step: string }) => [job.kind, job.step])).toEqual([["run", "subtitles"], ["run", "assembly"]]);
  await expect(page.getByRole("region", { name: "The whole scene", exact: true })).toContainText("Queued to be put together");
});

test("a shot's editor shows that shot alone, and says when moving its line needs lip sync again", async ({ page, request }) => {
  const call = await project(request, { scripted: true });
  await produceScene(call, request);
  await openScene(page);
  await page.getByRole("link", { name: "Edit Shot 2" }).click();
  await expect(page).toHaveURL("/projects/night-signal/scenes/1?edit=shot_02");
  const editor = editorOf(page, "Shot 2");
  const timeline = editor.getByRole("group", { name: "Timeline" });
  await expect(timeline.getByRole("button", { name: /^Shot \d: plays/ })).toHaveCount(1);
  await expect(timeline.getByRole("button", { name: /^Music/ })).toHaveCount(0);
  await expect(editor.getByLabel("With the scene's music and ambience")).not.toBeChecked();
  await expect(editor.getByLabel("Time", { exact: true })).toHaveText("0:00.0 / 0:04.0");
  // The shot itself is selected to start with.
  await expect(editor.getByRole("region", { name: "Shot 2" }).getByLabel("Cut from its start")).toHaveValue("0");

  await timeline.getByRole("button", { name: "Shot 2's line: starts 0 s into the shot" }).click();
  const line = editor.getByRole("region", { name: "Shot 2's line" });
  await expect(line).toContainText("The shot's mouth is synced to this line");
  await line.getByLabel("Starts, into the shot").fill("0.5");
  await line.getByLabel("Level").fill("-3");
  await expect(line).toContainText("saving puts this shot's lip sync out of date");
  await expect(editor.getByText("Saving moves the lip-synced line of Shot 2")).toBeVisible();
  // The scene can't be put together until lip sync is made again, so it's only saved.
  await expect(editor.getByRole("button", { name: "Save and put together" })).toHaveCount(0);

  await editor.getByRole("button", { name: "Save", exact: true }).click();
  await expect(editor).toBeHidden();
  const { editing, slots } = await sceneOf(request);
  expect(editing.shots.shot_02[1]).toMatchObject({ trim_start_seconds: 0, trim_end_seconds: 0, line_start_seconds: 0.5, line_gain_db: -3 });
  expect(slots.script.takes).toHaveLength(1);
  expect(stale(slots)).toEqual(["assembly", "lipsync/shot_02", "subtitles"]);
  await expect(page.getByRole("link", { name: /^Lip sync: Out of date/ })).toBeVisible();
});

test("what's selected starts or ends where the time stands", async ({ page, request }) => {
  const call = await project(request, { scripted: true });
  await produceScene(call, request);
  await openScene(page);
  await page.goto("/projects/night-signal/scenes/1?edit=scene");
  const editor = editorOf(page, "Scene 1");
  const playhead = editor.getByRole("slider", { name: "Playhead" });
  const time = editor.getByLabel("Time", { exact: true });
  const here = editor.getByRole("group", { name: "At the playhead" });

  // The gull cries from 0.5 s to 2 s. With the time at 1 s, inside it, it ends there: its last second is cut off.
  await editor.getByRole("button", { name: /^Effect 1 of Shot 1/ }).click();
  const effect = editor.getByRole("region", { name: "Effect 1 · Shot 1" });
  await playhead.focus();
  await playhead.press("Shift+ArrowRight");
  await expect(time).toHaveText("0:01.0 / 0:08.0");
  await here.getByRole("button", { name: "End here" }).click();
  await expect(effect.getByLabel("Cut from its end")).toHaveValue("1");
  await expect(effect.getByLabel("Starts, into the shot")).toHaveValue("0.5");
  // It ends where the time stands now, so there's nothing more to end there.
  await expect(here.getByRole("button", { name: "End here" })).toBeDisabled();

  // With the time at 2.5 s, past it, it's moved to start there, as long as it was.
  await playhead.focus();
  await playhead.press("Shift+ArrowRight");
  for (let step = 0; step < 5; step += 1) await playhead.press("ArrowRight");
  await expect(time).toHaveText("0:02.5 / 0:08.0");
  await here.getByRole("button", { name: "Start here" }).click();
  await expect(effect.getByLabel("Starts, into the shot")).toHaveValue("2.5");
  await expect(effect.getByLabel("Cut from its end")).toHaveValue("1");
  // It plays until 3 s. With the time at 3.3 s, past its end, it ends there: what was cut off its end comes back, and
  // its start stays.
  for (let step = 0; step < 8; step += 1) await playhead.press("ArrowRight");
  await expect(time).toHaveText("0:03.3 / 0:08.0");
  await here.getByRole("button", { name: "End here" }).click();
  await expect(effect.getByLabel("Starts, into the shot")).toHaveValue("2.5");
  await expect(effect.getByLabel("Cut from its end")).toHaveValue("0.7");

  // A shot is only cut, at a time inside it: shot 2 plays from 4 s, so at 3.3 s neither button can do anything.
  await editor.getByRole("button", { name: /^Shot 2: plays/ }).click();
  await expect(here.getByRole("button", { name: "Start here" })).toBeDisabled();
  await expect(here.getByRole("button", { name: "End here" })).toBeDisabled();
  // At 7 s, its last second goes; the key for it is ].
  await playhead.focus();
  await playhead.press("End");
  await playhead.press("Shift+ArrowLeft");
  await expect(time).toHaveText("0:07.0 / 0:08.0");
  await editor.getByRole("button", { name: /^Shot 2: plays/ }).press("]");
  await expect(editor.getByRole("region", { name: "Shot 2" }).getByLabel("Cut from its end")).toHaveValue("1");
  await expect(time).toHaveText("0:07.0 / 0:07.0");

  // Its line plays whole, so it moves: to start a second into the shot, at 5 s.
  await editor.getByRole("button", { name: /^Shot 2's line/ }).click();
  await playhead.focus();
  await playhead.press("Shift+ArrowLeft");
  await playhead.press("Shift+ArrowLeft");
  await expect(time).toHaveText("0:05.0 / 0:07.0");
  await page.keyboard.press("[");
  await expect(editor.getByRole("region", { name: "Shot 2's line" }).getByLabel("Starts, into the shot")).toHaveValue("0.5");

  await editor.getByRole("button", { name: "Save", exact: true }).click();
  await expect(editor).toBeHidden();
  const { editing, slots } = await sceneOf(request);
  expect(editing.shots.shot_01[1].effects.sfx_01).toMatchObject({ start_seconds: 2.5, trim_start_seconds: 0, trim_end_seconds: 0.7 });
  expect(editing.shots.shot_02[1]).toMatchObject({ trim_start_seconds: 0, trim_end_seconds: 1, line_start_seconds: 0.5 });
  expect(slots.script.takes).toHaveLength(1);
});

test("zoomed in, the timeline scrolls to keep the time in view", async ({ page, request }) => {
  const call = await project(request, { scripted: true });
  await produceScene(call, request);
  await openScene(page);
  await page.goto("/projects/night-signal/scenes/1?edit=scene");
  const editor = editorOf(page, "Scene 1");
  const playhead = editor.getByRole("slider", { name: "Playhead" });
  // The ruler is as wide as the whole scene, inside the part of it that's in view.
  const view = () =>
    playhead.evaluate((ruler) => {
      const scroller = ruler.parentElement!.parentElement!;
      return { scrolled: scroller.scrollLeft, shown: scroller.clientWidth, whole: scroller.scrollWidth };
    });
  expect((await view()).whole).toBe((await view()).shown);

  await editor.getByLabel("Zoom").fill("240");
  const { shown, whole } = await view();
  expect(whole).toBeGreaterThan(shown);
  // The time moved out of view is scrolled to, and back.
  await playhead.focus();
  await playhead.press("End");
  await expect.poll(async () => (await view()).scrolled).toBeGreaterThan(0);
  await playhead.press("Home");
  await expect.poll(async () => (await view()).scrolled).toBe(0);

  // Played from just before the edge of what's in view, it's followed past it.
  await playhead.click({ position: { x: shown - 24, y: 8 } });
  expect((await view()).scrolled).toBe(0);
  await editor.getByRole("button", { name: "Play", exact: true }).click();
  await expect.poll(async () => (await view()).scrolled).toBeGreaterThan(0);
  await editor.getByRole("button", { name: "Pause", exact: true }).click();
});

/** Drags a block, or one of its edges, by so many pixels, and keeps hold of it. Gives where the pointer is then. */
async function pull(page: Page, handle: Locator, pixels: number) {
  const box = (await handle.boundingBox())!;
  const [x, y] = [Math.round(box.x + box.width / 2), Math.round(box.y + box.height / 2)];
  await page.mouse.move(x, y);
  await page.mouse.down();
  await page.mouse.move(x + pixels, y, { steps: 5 });
  return { x: x + pixels, y };
}

/** The scene's editor, with what a drag needs: how many pixels a second is, and the line that shows where it caught. */
async function openToDrag(page: Page, request: Parameters<typeof project>[0]) {
  const call = await project(request, { scripted: true });
  await produceScene(call, request);
  await openScene(page);
  await page.goto("/projects/night-signal/scenes/1?edit=scene");
  const editor = editorOf(page, "Scene 1");
  const playhead = editor.getByRole("slider", { name: "Playhead" });
  // The scene's 8 s fill the timeline.
  const zoom = (await playhead.boundingBox())!.width / 8;
  return { editor, playhead, zoom, caught: editor.locator("[data-caught]") };
}

// What's dragged catches from 6 pixels away: these stop 4 pixels short of a time, or past it.

test("a dragged effect catches on a cut, unless Ctrl is held", async ({ page, request }) => {
  const { editor, zoom, caught } = await openToDrag(page, request);
  const gull = editor.getByRole("button", { name: /^Effect 1 of Shot 1/ });
  await gull.click();
  const effect = editor.getByRole("region", { name: "Effect 1 · Shot 1" });
  const start = effect.getByLabel("Starts, into the shot");
  // It plays from 0.5 s to 1.8 s, so when it ends at the cut, at 4 s, its start is near nothing else.
  await effect.getByLabel("Cut from its end").fill("0.2");
  const at = await pull(page, gull, Math.round(2.2 * zoom) + 4);
  await expect(start).toHaveValue("2.7");
  await expect(caught).toHaveCount(1);

  await page.keyboard.down("Control");
  await page.mouse.move(at.x + 1, at.y);
  await expect(caught).toHaveCount(0);
  const free = Number(await start.inputValue());
  expect(free).toBeGreaterThan(2.7);
  expect(free).toBeLessThanOrEqual(2.75);
  await page.keyboard.up("Control");
  await page.mouse.move(at.x, at.y);
  await expect(start).toHaveValue("2.7");
  await page.mouse.up();
  await expect(caught).toHaveCount(0);
  // The whole drag undoes as one.
  await editor.getByRole("button", { name: "Undo" }).click();
  await expect(start).toHaveValue("0.5");

  // An arrow key's step stays a step, however near the cut it ends.
  await start.fill("2.62");
  await gull.focus();
  await gull.press("ArrowRight");
  await expect(start).toHaveValue("2.72");

  // Nor does a click that shakes catch: under 3 pixels, nothing moves.
  await pull(page, gull, 2);
  await page.mouse.up();
  await expect(start).toHaveValue("2.72");
});

test("a dragged effect catches on the playhead", async ({ page, request }) => {
  const { editor, playhead, zoom, caught } = await openToDrag(page, request);
  await playhead.focus();
  for (let step = 0; step < 3; step += 1) await playhead.press("Shift+ArrowRight");
  await expect(editor.getByLabel("Time", { exact: true })).toHaveText("0:03.0 / 0:08.0");
  // The gull cries from 0.5 s.
  await pull(page, editor.getByRole("button", { name: /^Effect 1 of Shot 1/ }), Math.round(2.5 * zoom) - 4);
  await expect(editor.getByRole("region", { name: "Effect 1 · Shot 1" }).getByLabel("Starts, into the shot")).toHaveValue("3");
  await expect(caught).toHaveCount(1);
  await page.mouse.up();
  await editor.getByRole("button", { name: "Save", exact: true }).click();
  await expect(editor).toBeHidden();
  expect((await sceneOf(request)).editing.shots.shot_01[1].effects.sfx_01.start_seconds).toBe(3);
});

test("a dragged edge catches on a cut and on the playhead", async ({ page, request }) => {
  const { editor, playhead, zoom, caught } = await openToDrag(page, request);
  const gull = editor.getByRole("button", { name: /^Effect 1 of Shot 1/ });
  await gull.click();
  const effect = editor.getByRole("region", { name: "Effect 1 · Shot 1" });
  // It rings on for half a second past the cut, at 4 s.
  await effect.getByLabel("Starts, into the shot").fill("3");
  await pull(page, gull.locator('[data-side="end"]'), -(Math.round(0.5 * zoom) - 4));
  await expect(effect.getByLabel("Cut from its end")).toHaveValue("0.5");
  await expect(caught).toHaveCount(1);
  await page.mouse.up();

  await playhead.focus();
  await playhead.press("End");
  await playhead.press("Shift+ArrowLeft");
  await expect(editor.getByLabel("Time", { exact: true })).toHaveText("0:07.0 / 0:08.0");
  // The scene still fills the timeline as its last shot gets shorter, which changes how many pixels a second is: the
  // drag goes on as it began.
  await pull(page, editor.getByRole("button", { name: /^Shot 2: plays/ }).locator('[data-side="end"]'), -(Math.round(zoom) - 4));
  await expect(editor.getByRole("region", { name: "Shot 2" }).getByLabel("Cut from its end")).toHaveValue("1");
  await expect(editor.getByLabel("Time", { exact: true })).toHaveText("0:07.0 / 0:07.0");
  await page.mouse.up();
});

test("a sound effect is removed from the scene, and put back", async ({ page, request }) => {
  const call = await project(request, { scripted: true });
  await produceScene(call, request);
  await openScene(page);
  await page.goto("/projects/night-signal/scenes/1?edit=scene");
  const editor = editorOf(page, "Scene 1");
  const timeline = editor.getByRole("group", { name: "Timeline" });

  // Delete removes the selected effect; it stays on the timeline, to be put back, and undo brings it back too.
  await timeline.getByRole("button", { name: /^Effect 1 of Shot 1: starts/ }).click();
  await page.keyboard.press("Delete");
  const removed = timeline.getByRole("button", { name: "Effect 1 of Shot 1: removed" });
  await expect(removed).toBeVisible();
  const effect = editor.getByRole("region", { name: "Effect 1 · Shot 1" });
  await expect(effect.getByLabel("Level")).toHaveCount(0);
  await expect(effect.getByRole("group", { name: "At the playhead" })).toHaveCount(0);
  await editor.getByRole("button", { name: "Undo" }).click();
  await expect(timeline.getByRole("button", { name: /^Effect 1 of Shot 1: starts/ })).toBeVisible();

  // Turned down first, then removed by its button and put back: it keeps its level.
  await effect.getByLabel("Level").fill("-6");
  await effect.getByRole("button", { name: "Remove from the scene" }).click();
  await expect(removed).toBeVisible();
  await page.screenshot({ path: "test-results/effect-removed.png" });
  await effect.getByRole("button", { name: "Put it back" }).click();
  await expect(effect.getByLabel("Level")).toHaveValue("-6");
  await effect.getByRole("button", { name: "Remove from the scene" }).click();

  await editor.getByRole("button", { name: "Save", exact: true }).click();
  await expect(editor).toBeHidden();
  const { editing } = await sceneOf(request);
  expect(editing.shots.shot_01[1].effects.sfx_01).toMatchObject({ gain_db: -6, removed: true });
});

test("what's edited about a shot belongs to its video take: another take plays as the script plans it", async ({
  page,
  request,
}) => {
  const call = await project(request, { scripted: true });
  await produceScene(call, request);
  await openScene(page);
  const open = async () => {
    await page.goto("/projects/night-signal/scenes/1?edit=shot_01");
    const editor = editorOf(page, "Shot 1");
    await editor.getByRole("group", { name: "Timeline" }).getByRole("button", { name: /^Effect 1 of Shot 1/ }).click();
    return { editor, effect: editor.getByRole("region", { name: "Effect 1 · Shot 1" }) };
  };

  // The gull's cry moved and turned down on video take 1.
  let { editor, effect } = await open();
  await effect.getByLabel("Starts, into the shot").fill("1.5");
  await effect.getByLabel("Level").fill("-6");
  await editor.getByRole("button", { name: "Save", exact: true }).click();
  await expect(editor).toBeHidden();

  // Another video take hears it where the script plans it, at its own level.
  await call("POST", "/projects/night-signal/scenes/1/slots/video/takes?shot=shot_01");
  ({ editor, effect } = await open());
  await expect(effect.getByLabel("Starts, into the shot")).toHaveValue("0.5");
  await expect(effect.getByLabel("Level")).toHaveValue("0");
  await expect(effect).toContainText("Set for video take 2");
  await editor.getByRole("button", { name: "Close" }).click();

  // Take 1 chosen again brings its edit back.
  await call("PUT", "/projects/night-signal/scenes/1/slots/video/selected?shot=shot_01", { data: { take: 1 } });
  ({ editor, effect } = await open());
  await expect(effect.getByLabel("Starts, into the shot")).toHaveValue("1.5");
  await expect(effect.getByLabel("Level")).toHaveValue("-6");
  const { editing, slots } = await sceneOf(request);
  expect(Object.keys(editing.shots.shot_01)).toEqual(["1"]);
  expect(slots.script.takes).toHaveLength(1);
});

test("the preview plays slower or faster, clips and time together", async ({ page, request }) => {
  const call = await project(request, { scripted: true });
  await produceScene(call, request);
  // The page's clock is held still, so how far the time goes is exactly what the test lets pass.
  const start = new Date("2026-12-06T10:00:00Z");
  await page.clock.install({ time: start });
  await openScene(page);
  await page.goto("/projects/night-signal/scenes/1?edit=scene");
  const editor = editorOf(page, "Scene 1");
  const time = editor.getByLabel("Time", { exact: true });
  const speed = editor.getByLabel("Speed");
  await expect(speed).toHaveValue("1");
  await page.clock.pauseAt(new Date(start.getTime() + 3_600_000));
  const seconds = async () => {
    const [minutes, rest] = ((await time.textContent()) ?? "").split(" / ")[0].split(":");
    return Number(minutes) * 60 + Number(rest);
  };
  /** Plays for a second of the page's time, then gives how far the scene's time went. */
  const playFor = async () => {
    const before = await seconds();
    await editor.getByRole("button", { name: "Play", exact: true }).click();
    await page.clock.runFor(1000);
    await editor.getByRole("button", { name: "Pause", exact: true }).click();
    return (await seconds()) - before;
  };

  // Twice as fast: two seconds of the scene in one. (The sounds start a moment after Play, and the time waits for
  // them; the time shown is to a tenth.)
  await speed.selectOption("2");
  const twice = await playFor();
  expect(twice).toBeGreaterThanOrEqual(1.7);
  expect(twice).toBeLessThanOrEqual(2.2);
  const clips = editor.getByLabel("Picture", { exact: true }).locator("video");
  expect(await clips.evaluateAll((videos) => videos.map((video) => (video as HTMLVideoElement).playbackRate))).toEqual([2, 2]);

  // Half as fast, which < reaches from 2× in three steps.
  await editor.getByRole("button", { name: "Play", exact: true }).focus();
  for (let step = 0; step < 3; step += 1) await page.keyboard.press("<");
  await expect(speed).toHaveValue("0.5");
  const half = await playFor();
  expect(half).toBeGreaterThanOrEqual(0.3);
  expect(half).toBeLessThanOrEqual(0.6);
  expect(await clips.evaluateAll((videos) => videos.map((video) => (video as HTMLVideoElement).playbackRate))).toEqual([0.5, 0.5]);
  // At the slowest, < goes no further; > goes back up.
  await page.keyboard.press("<");
  await page.keyboard.press("<");
  await expect(speed).toHaveValue("0.25");
  await page.keyboard.press(">");
  await expect(speed).toHaveValue("0.5");
});

test("an edit that doesn't fit says why, and closing with changes asks first", async ({ page, request }) => {
  const call = await project(request, { scripted: true });
  await produceScene(call, request);
  await openScene(page);
  await page.goto("/projects/night-signal/scenes/1?edit=scene");
  const editor = editorOf(page, "Scene 1");

  await editor.getByRole("button", { name: "Transition into Shot 2: Cut" }).click();
  const cut = editor.getByRole("region", { name: "Transition into Shot 2" });
  await cut.getByLabel("Dissolve").check();
  await cut.getByLabel("Over").fill("3");
  await expect(editor.getByRole("button", { name: "Transition into Shot 2: Dissolve · 3 s" })).toBeVisible();
  // A dissolve overlaps the shots, so the scene gets shorter.
  await expect(editor.getByLabel("Time", { exact: true })).toHaveText("0:00.0 / 0:05.0");
  await editor.getByRole("button", { name: "Save", exact: true }).click();
  await expect(editor.getByRole("alert")).toHaveText(
    "The dissolve into shot_02 is 3s, but a transition can take at most half of a shot, and shot_01's clip is 4s",
  );
  expect((await sceneOf(request)).editing.cuts).toEqual({});

  await page.keyboard.press("Escape");
  const asked = editor.getByRole("alertdialog", { name: "Discard your changes?" });
  await asked.getByRole("button", { name: "Keep editing" }).click();
  await expect(cut.getByLabel("Over")).toHaveValue("3");
  await editor.getByRole("button", { name: "Close" }).click();
  await asked.getByRole("button", { name: "Discard" }).click();
  await expect(editor).toBeHidden();
  await expect(page).toHaveURL("/projects/night-signal/scenes/1");
  expect((await sceneOf(request)).editing.cuts).toEqual({});
});

test("a scene still being made can be edited and saved while its outputs are made", async ({ page, request }) => {
  const call = await project(request, { scripted: true });
  await call("POST", "/projects/night-signal/scenes/1/jobs", { data: { step: "voice" } });
  await moveJobs(request, "start");
  await openScene(page);
  await page.getByRole("link", { name: "Preview the scene" }).click();
  const editor = editorOf(page, "Scene 1");
  // Nothing is made yet, so there's nothing to hear, and the scene can't be put together straight away.
  await expect(editor.getByRole("button", { name: "Music: from 0 s to 8 s" })).toBeVisible();
  await editor.getByRole("region", { name: "How the scene opens and ends" }).getByLabel("Black before").fill("1");
  await expect(editor.getByLabel("Time", { exact: true })).toHaveText("0:00.0 / 0:09.0");
  await expect(editor.getByRole("button", { name: "Save and put together" })).toHaveCount(0);
  // The voices being made don't hold up the scene's edit, which only the script being written would.
  const save = editor.getByRole("button", { name: "Save", exact: true });
  await save.click();
  await expect(editor).toBeHidden();
  expect((await sceneOf(request)).editing.opening).toEqual({ fade_seconds: 0, black_seconds: 1 });
});

test("a scene is previewed before its videos are made, each shot shown by its keyframe", async ({ page, request }) => {
  const call = await project(request, { scripted: true });
  await makeReferences(call, request);
  for (const step of ["voice", "keyframe", "music"]) await makeStep(call, request, step);
  // The page's clock is held still, so how far the time goes is exactly what the test lets pass.
  const start = new Date("2026-12-31T10:00:00Z");
  await page.clock.install({ time: start });
  await openScene(page);
  const whole = page.getByRole("region", { name: "The whole scene", exact: true });
  await expect(whole.getByRole("link", { name: "Edit the scene" })).toHaveCount(0);
  await expect(whole).toContainText("so you can check the timing before the videos, which cost the most");
  await whole.getByRole("link", { name: "Preview the scene" }).click();
  await expect(page).toHaveURL("/projects/night-signal/scenes/1?edit=scene");

  const editor = editorOf(page, "Scene 1");
  await expect(editor.getByText("Preview", { exact: true })).toBeVisible();
  await expect(editor).toContainText("Every shot is shown by its keyframe until its video is made.");
  await expect(editor).toContainText("Not made yet, so not heard: 1 sound effect.");
  await expect(editor.getByLabel("Time", { exact: true })).toHaveText("0:00.0 / 0:08.0");
  const picture = editor.getByLabel("Picture", { exact: true });
  await expect(picture.locator("video")).toHaveCount(0);
  const [first, second] = ["shot_01", "shot_02"].map((id) => picture.locator(`img[data-shot="${id}"]`));
  await expect(first).toHaveAttribute("src", /\/slots\/keyframe\/file\?.*shot=shot_01/);
  await expect(second).toHaveAttribute("src", /\/slots\/keyframe\/file\?.*shot=shot_02/);

  // Played, it cuts from one keyframe to the next at 4 s. (The sounds start a moment after Play.)
  await page.clock.pauseAt(new Date(start.getTime() + 3_600_000));
  await editor.getByRole("button", { name: "Play", exact: true }).click();
  await expect(editor.getByRole("button", { name: "Pause", exact: true })).toBeVisible();
  await page.clock.runFor(3500);
  await expect(first).toHaveCSS("opacity", "1");
  await expect(second).toHaveCSS("opacity", "0");
  await page.clock.runFor(1000);
  await expect(first).toHaveCSS("opacity", "0");
  await expect(second).toHaveCSS("opacity", "1");
});

test("a preview after the script was changed says what still plays as it was", async ({ page, request }) => {
  const call = await project(request, { scripted: true });
  await makeReferences(call, request);
  for (const step of ["voice", "keyframe", "sound_effect", "music"]) await makeStep(call, request, step);
  const script = await call("GET", "/projects/night-signal/scenes/1/script");
  script.shots[1].line = "Who's there, after all these years?";
  await call("PUT", "/projects/night-signal/scenes/1/script", { data: script });

  await openScene(page);
  await page.getByRole("link", { name: "Preview the scene" }).click();
  const editor = editorOf(page, "Scene 1");
  await expect(editor).toContainText("Who's there, after all these years?");
  // The old voice, under the new words.
  await expect(editor).toContainText(/Out of date, so still as it was before the change: [^.]*the line of Shot 2/);
  await expect(editor).toContainText("Shot 2 can still get longer: its video is made long enough for its line.");
});

test("a shot with nothing to show yet says what happens in it", async ({ page, request }) => {
  const call = await project(request, { scripted: true });
  await makeReferences(call, request);
  for (const step of ["voice", "keyframe"]) await makeStep(call, request, step, "shot_01");
  await openScene(page);
  await page.goto("/projects/night-signal/scenes/1?edit=scene");
  const editor = editorOf(page, "Scene 1");
  await expect(editor).toContainText("Shot 1 is shown by its keyframe until its video is made.");
  await expect(editor).toContainText("Shot 2 has no picture yet, so the preview says what happens in it.");
  await expect(editor).toContainText("Not made yet, so not heard: the line of Shot 2, 1 sound effect and the music.");
  await expect(editor).toContainText("Shot 2 can still get longer: its video is made long enough for its line.");

  const unseen = editor.getByLabel("Picture", { exact: true }).locator('[data-shot="shot_02"]');
  await expect(unseen).toHaveCSS("opacity", "0");
  const playhead = editor.getByRole("slider", { name: "Playhead" });
  for (let second = 0; second < 4; second += 1) await playhead.press("Shift+ArrowRight");
  await expect(unseen).toHaveCSS("opacity", "1");
  await expect(unseen).toContainText("Shot 2");
  await expect(unseen).toContainText("Mara looks up");
});

test("clips that are made play among the stills, also before their lip sync", async ({ page, request }) => {
  const call = await project(request, { scripted: true });
  await makeReferences(call, request);
  for (const step of ["voice", "keyframe"]) await makeStep(call, request, step);
  await makeStep(call, request, "video", "shot_02");
  await openScene(page);
  await page.getByRole("link", { name: "Preview the scene" }).click();
  const editor = editorOf(page, "Scene 1");
  const picture = editor.getByLabel("Picture", { exact: true });
  await expect(picture.locator('video[data-shot="shot_02"]')).toHaveAttribute("src", /\/slots\/video\/file\?.*shot=shot_02/);
  await expect(picture.locator('img[data-shot="shot_01"]')).toHaveCount(1);
  await expect(editor).toContainText("Shot 1 is shown by its keyframe until its video is made. Shot 2 still waits for its lip sync.");

  // With every shot's video made there's no more to preview: it's there to be edited.
  await makeStep(call, request, "video", "shot_01");
  await page.goto("/projects/night-signal/scenes/1");
  await expect(page.getByRole("link", { name: "Edit the scene" })).toBeVisible();
  await expect(page.getByRole("link", { name: "Preview the scene" })).toHaveCount(0);
});
