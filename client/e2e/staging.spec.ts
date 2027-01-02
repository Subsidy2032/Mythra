import { expect, test, type APIRequestContext, type BrowserContext, type Locator, type Page } from "@playwright/test";
import sharp from "sharp";

import { STAGE, type StageView } from "../src/test/stage";
import {
  agreeToMake,
  ALICE_PASSWORD,
  apiState,
  asksBeforeLeaving,
  endSession,
  jobsBar,
  logIn,
  makeQuestion,
  makeReferences,
  moveJobs,
  openScene,
  project,
  resetApi,
  stagedScene,
} from "./helpers";

test.beforeEach(async ({ request }) => {
  await resetApi(request);
});

const drawer = (page: Page) => page.getByRole("dialog");
const staging = (page: Page) => page.getByRole("region", { name: "Staging" });

test("a project staged in 3D makes its sets, stages its scene, and shows each shot's view before drawing it", async ({
  page,
  request,
}) => {
  const call = await project(request);
  await call("PUT", "/projects/night-signal/workflow", { data: { workflow: "film", choices: { staging: "three_d" } } });
  await call("POST", "/projects/night-signal/scenes", { data: { direction: "Mara hears the signal" } });
  await call("POST", "/projects/night-signal/scenes/1/jobs", { data: { step: "script" } });
  await moveJobs(request, "finish");
  await openScene(page);

  // The staging waits for the lighthouse's set, which waits for the lighthouse's image.
  await expect(staging(page)).toContainText("It waits for its location's set");
  await expect(page.getByRole("button", { name: "Make the sets" })).toHaveCount(0);
  await page.getByRole("button", { name: "Make the reference images" }).click();
  await agreeToMake(page, "the reference images");
  await expect(page.getByRole("button", { name: "Making the reference images…" })).toBeDisabled();
  await moveJobs(request, "finish");
  await moveJobs(request, "finish");
  await expect(jobsBar(page)).toBeHidden();

  await page.getByRole("button", { name: "Make the sets" }).click();
  await expect(makeQuestion(page, "the sets").getByRole("listitem")).toHaveText(["Lighthouse about $0.30"]);
  await expect(makeQuestion(page, "the sets")).toContainText("It's a simple 3D model of the place, from its reference images.");
  await agreeToMake(page, "the sets");
  await expect(page.getByRole("button", { name: "Making the sets…" })).toBeDisabled();
  const [set] = (await apiState(request)).jobs.slice(-1);
  expect([set.kind, set.step, set.asset_id]).toEqual(["generate_asset", "set", "lighthouse"]);
  await moveJobs(request, "finish");
  await expect(page.getByRole("link", { name: /Lighthouse · Set/ })).toBeVisible();

  await staging(page).getByRole("button", { name: "Stage it" }).click();
  await expect(jobsBar(page)).toContainText("Staging · Scene 1");
  await moveJobs(request, "finish");
  // The set from above, and each shot's view, before its plate and keyframe are drawn.
  await expect(staging(page).getByRole("listitem")).toHaveText(["From above", "Shot 1", "Shot 2"]);
  // Small pictures, since the server draws each.
  for (const picture of await staging(page).getByRole("listitem").locator("img").all()) {
    await expect(picture).toHaveAttribute("src", /[?&]size=480&/);
  }
  await expect(page.getByRole("columnheader", { name: "Plate" })).toBeVisible();

  // A shot's view opens its plate's takes, which show the view it's drawn from.
  await staging(page).getByRole("link", { name: "Shot 2" }).click();
  await expect(page).toHaveURL("/projects/night-signal/scenes/1?output=plate/shot_02");
  await expect(drawer(page).getByRole("heading", { name: "In the staging" })).toBeVisible();
  await drawer(page).getByRole("link", { name: /open the staging/ }).click();

  // The staging's takes show its pictures, and it's changed by describing the change, with words alone.
  await expect(page).toHaveURL("/projects/night-signal/scenes/1?output=staging/location/lighthouse");
  await expect(drawer(page).getByRole("list", { name: "Pictures of it" }).getByRole("listitem")).toHaveCount(3);
  await expect(drawer(page).getByRole("heading", { name: /Reference images/ })).toHaveCount(0);
  await expect(drawer(page).getByRole("region", { name: "What the model used" }).getByRole("link")).toHaveText(["Lighthouse · Settake 1"]);
  await drawer(page).getByLabel(/Change take 1/).fill("Move Mara to the window");
  await drawer(page).getByRole("button", { name: "Change take 1" }).click();
  await expect.poll(async () => (await apiState(request)).jobs.at(-1)).toMatchObject({
    kind: "change_take",
    step: "staging",
    take: 1,
    change: "Move Mara to the window",
    references: [],
  });
});

test("a script written before its place's set says so, and is fitted to the set without words", async ({ page, request }) => {
  const call = await project(request);
  await call("PUT", "/projects/night-signal/workflow", { data: { workflow: "film", choices: { staging: "three_d" } } });
  for (const scene of [1, 2]) {
    // The second scene's script is written once the lighthouse has its set.
    await call("POST", "/projects/night-signal/scenes", { data: { direction: "Mara hears the signal" } });
    await call("POST", `/projects/night-signal/scenes/${scene}/jobs`, { data: { step: "script" } });
    await moveJobs(request, "finish");
    if (scene === 2) break;
    await makeReferences(call, request);
    await openScene(page);
    await expect(page.getByRole("link", { name: "Edit script" })).toBeVisible();
    await expect(page.getByTestId("script-set")).toHaveCount(0);
    await call("POST", "/projects/night-signal/assets/location/lighthouse/jobs?step=set");
    await moveJobs(request, "finish");
  }

  await page.goto("/projects/night-signal/scenes/2");
  await expect(page.getByRole("link", { name: "Edit script" })).toBeVisible();
  await expect(page.getByTestId("script-set")).toHaveCount(0);

  await page.goto("/projects/night-signal/scenes/1");
  const note = page.getByTestId("script-set");
  await expect(note).toContainText("Written before Lighthouse's set as it is now");
  // The set is there to check first.
  await note.getByRole("link", { name: "Lighthouse's set" }).click();
  await expect(page).toHaveURL("/projects/night-signal/scenes/1?output=set/location/lighthouse");
  await expect(drawer(page).getByRole("heading", { name: "Lighthouse · Set" })).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(drawer(page)).toHaveCount(0);

  await note.getByRole("link", { name: "Fit it to the set" }).click();
  const before = drawer(page).getByTestId("before-set");
  await expect(before).toContainText("Take 1 was written before Lighthouse's set as it is now");
  await expect(before).toContainText("Leave the change empty");
  await drawer(page).getByRole("button", { name: "Fit it to the set" }).click();
  await expect(jobsBar(page)).toContainText("Change of script take 1 · Scene 1");
  expect((await apiState(request)).jobs.at(-1)).toMatchObject({
    kind: "change_take",
    step: "script",
    take: 1,
    change: "",
    shots: null,
    keep_as_rule: false,
  });

  await moveJobs(request, "finish");
  await expect(drawer(page).getByRole("button", { name: /Take 2/ })).toContainText("Changed from take 1");
  await expect(before).toHaveCount(0);
  await page.keyboard.press("Escape");
  await expect(note).toHaveCount(0);
});

test("a shot in other words says that it alone is staged again, wherever a run is started", async ({ page, request }) => {
  const call = await stagedScene(request);
  // A camera moved by hand, which a run leaves as it is.
  const staged = await call("GET", "/projects/night-signal/scenes/1/staging");
  staged.shots.shot_01.camera.position[0] += 0.5;
  await call("PUT", "/projects/night-signal/scenes/1/staging", { data: staged });
  const script = await call("GET", "/projects/night-signal/scenes/1/script");
  script.shots[1].visual = "Mara turns to the window";
  await call("PUT", "/projects/night-signal/scenes/1/script", { data: script });
  const why = "Shot 2 says something else now.";
  const changes = "A run stages Shot 2 again and leaves the rest as it is. Take 2 keeps it as you left it.";

  await openScene(page);
  await expect(staging(page)).toContainText(why);
  await expect(staging(page).getByTestId("staging-changes")).toHaveText(changes);

  await page.getByRole("button", { name: "Run scene" }).click();
  await expect(page.getByTestId("run-staging")).toHaveText(`Staging: ${why} ${changes}`);
  await page.getByRole("button", { name: "Not now" }).click();

  await staging(page).getByRole("link", { name: /2 takes/ }).click();
  await expect(drawer(page).getByTestId("run-changes")).toHaveText(changes);
  await page.keyboard.press("Escape");

  await page.getByRole("button", { name: "Make staging" }).click();
  await expect(makeQuestion(page, "staging")).toContainText(`${why} ${changes}`);
  await agreeToMake(page, "staging");
  await expect(jobsBar(page)).toContainText("Staging · Scene 1");
  await moveJobs(request, "finish");
  await expect(staging(page).getByRole("link", { name: /3 takes/ })).toBeVisible();
  await expect(staging(page)).not.toContainText(why);
  const now = await call("GET", "/projects/night-signal/scenes/1/staging");
  expect(now.shots.shot_01).toEqual(staged.shots.shot_01);
  await staging(page).getByRole("link", { name: /3 takes/ }).click();
  await expect(drawer(page).getByRole("button", { name: /Take 3/ })).toContainText("Changed from take 2");
});

test("a shot that has left the place isn't shown as staged there", async ({ page, request }) => {
  const call = await stagedScene(request);
  const script = await call("GET", "/projects/night-signal/scenes/1/script");
  script.shots[1].location = null;
  await call("PUT", "/projects/night-signal/scenes/1/script", { data: script });
  // The staging still has its camera, for when it's back.
  const staged = await call("GET", "/projects/night-signal/scenes/1/staging");
  expect(Object.keys(staged.shots)).toEqual(["shot_01", "shot_02"]);

  await openScene(page);
  await expect(staging(page).getByRole("listitem")).toHaveText(["From above", "Shot 1"]);
  await staging(page).getByRole("link", { name: /1 take/ }).click();
  await expect(drawer(page).getByRole("list", { name: "Pictures of it" }).getByRole("listitem")).toHaveCount(2);

  await page.goto("/projects/night-signal/scenes/1/staging?shot=shot_02");
  await expect(page.getByRole("group", { name: "Shots" }).getByRole("button")).toHaveText(["Shot 1"]);
});

test("a place keeps its staging while the scene is staged elsewhere", async ({ page, request }) => {
  const call = await stagedScene(request);
  const staged = await call("GET", "/projects/night-signal/scenes/1/staging");
  staged.shots.shot_01.camera.position[0] += 0.5;
  await call("PUT", "/projects/night-signal/scenes/1/staging", { data: staged });
  const { id: harbour } = await call("POST", "/projects/night-signal/locations", { data: { name: "Harbour", description: "Boats" } });
  await call("POST", `/projects/night-signal/assets/location/${harbour}/jobs`);
  await call("POST", `/projects/night-signal/assets/location/${harbour}/jobs?step=set`);
  await moveJobs(request, "finish");
  await moveJobs(request, "finish");
  const script = await call("GET", "/projects/night-signal/scenes/1/script");
  const at = (location: string) => ({ ...script, shots: script.shots.map((shot: object) => ({ ...shot, location })) });
  await call("PUT", "/projects/night-signal/scenes/1/script", { data: at(harbour) });

  // Staged at the harbour, which has none yet, while the lighthouse's is there all along.
  await openScene(page);
  await staging(page).getByRole("button", { name: "Stage it" }).click();
  await expect(jobsBar(page)).toContainText(`Staging · Scene 1, ${harbour}`);
  expect((await apiState(request)).jobs.at(-1)).toMatchObject({ scene: 1, step: "staging", asset_id: harbour });
  await moveJobs(request, "finish");
  await expect(staging(page)).toContainText("Where everyone is in Harbour's set");
  await staging(page).getByRole("link", { name: /1 take/ }).click();
  await expect(page).toHaveURL(`/projects/night-signal/scenes/1?output=staging/location/${harbour}`);
  await expect(drawer(page).getByRole("heading", { name: "Scene 1 · Harbour" })).toBeVisible();

  // The ▶ of the step is for the same one.
  const { shots } = at(harbour);
  await call("PUT", "/projects/night-signal/scenes/1/script", { data: { ...script, shots: [{ ...shots[0], visual: "Nets drying" }, shots[1]] } });
  await page.goto("/projects/night-signal/scenes/1");
  await page.getByRole("button", { name: "Make staging" }).click();
  await agreeToMake(page, "staging");
  await expect(jobsBar(page)).toContainText(`Staging · Scene 1, ${harbour}`);
  expect((await apiState(request)).jobs.at(-1).only.outputs).toEqual([{ shot: null, effect: null, location: harbour }]);
  await moveJobs(request, "finish");

  await call("PUT", "/projects/night-signal/scenes/1/script", { data: at("lighthouse") });
  await page.goto("/projects/night-signal/scenes/1");
  await expect(staging(page).getByRole("link", { name: /2 takes/ })).toBeVisible();
  await expect(staging(page)).toContainText("Where everyone is in Lighthouse's set");
  expect(await call("GET", "/projects/night-signal/scenes/1/staging")).toEqual(staged);
});

/**
 * A finished scene of two shots, the second at a harbour that had no set when it was drawn, and has one now. Returns the
 * harbour's ID with what calls the API. undrawn: with nothing of the scene made yet, and the harbour's set being made.
 */
async function atTwoPlaces(request: APIRequestContext, { undrawn = false } = {}) {
  const call = await project(request);
  await call("PUT", "/projects/night-signal/workflow", { data: { workflow: "film", choices: { staging: "three_d" } } });
  await call("POST", "/projects/night-signal/scenes", { data: { direction: "Mara hears the signal" } });
  const { id: harbour } = await call("POST", "/projects/night-signal/locations", { data: { name: "Harbour", description: "Boats" } });
  await call("POST", "/projects/night-signal/scenes/1/jobs", { data: { step: "script" } });
  await moveJobs(request, "finish");
  const script = await call("GET", "/projects/night-signal/scenes/1/script");
  script.shots[1].location = harbour;
  await call("PUT", "/projects/night-signal/scenes/1/script", { data: script });
  await makeReferences(call, request);
  const sets = ["lighthouse/jobs?step=set", `${harbour}/jobs`, `${harbour}/jobs?step=set`];
  for (const path of sets.slice(0, 2)) {
    await call("POST", `/projects/night-signal/assets/location/${path}`);
    await moveJobs(request, "finish");
  }
  if (!undrawn) {
    await call("POST", "/projects/night-signal/scenes/1/jobs", { data: { action: "run_all" } });
    await moveJobs(request, "finish");
  }
  await call("POST", `/projects/night-signal/assets/location/${sets[2]}`);
  await moveJobs(request, undrawn ? "start" : "finish");
  return { call, harbour };
}

test("a scene at two places is staged at the second once the person says so, and its people are moved there alone", async ({
  page,
  request,
}) => {
  const { call, harbour } = await atTwoPlaces(request);
  const cards = { lighthouse: page.getByRole("region", { name: "Staging · Lighthouse" }), harbour: page.getByRole("region", { name: "Staging · Harbour" }) };
  const settings = `/projects/night-signal/scenes/1/slots/staging/settings?location=${harbour}`;
  const jobs = async () => (await apiState(request)).jobs.length;
  await openScene(page);

  // What was drawn before the harbour had a set is finished, and stays.
  await expect(page.getByRole("button", { name: "All done" })).toBeDisabled();
  await expect(cards.lighthouse.getByRole("listitem")).toHaveText(["From above", "Shot 1"]);
  await expect(cards.harbour).toContainText("Harbour isn't staged in this scene: its shots are drawn from the script.");
  await expect(cards.harbour.getByRole("link")).toHaveText("Not needed");

  // What staging it costs is said where there's something to press for it.
  await expect(cards.lighthouse).toContainText("Staging it costs about $0.10.");
  await expect(cards.harbour).not.toContainText("$");
  // Staging it there makes nothing by itself, and is taken back in its panel.
  const before = await jobs();
  await cards.harbour.getByRole("button", { name: "Stage it here" }).click();
  await expect(cards.harbour).toContainText("Not staged yet");
  await expect(page.getByRole("row", { name: /Shot 2/ }).getByRole("link", { name: /Keyframe/ })).toContainText("Waiting");
  await expect(page.getByRole("row", { name: /Shot 1/ }).getByRole("link", { name: /Keyframe/ })).toContainText("Done");
  await cards.harbour.getByRole("link", { name: "Not made yet" }).click();
  await expect(drawer(page).getByRole("heading", { name: "Scene 1 · Harbour" })).toBeVisible();
  await drawer(page).getByRole("checkbox", { name: "Needs staging" }).uncheck();
  await expect(drawer(page)).toContainText("Turning it on makes nothing by itself");
  await expect(page.getByRole("button", { name: "All done", includeHidden: true })).toBeVisible();
  await drawer(page).getByRole("checkbox", { name: "Needs staging" }).check();
  await expect(drawer(page)).toContainText("Turn it off to have the shots here drawn from the script instead");
  await drawer(page).getByRole("button", { name: "Close" }).click();
  await expect(drawer(page)).toHaveCount(0);
  expect(await jobs()).toBe(before);

  // The run says what that comes to before it starts: the harbour's staging, and its shot.
  await page.getByRole("button", { name: "Run scene" }).click();
  const question = page.getByRole("dialog", { name: "Run scene 1?" });
  await expect(question.getByRole("list").first().getByRole("listitem")).toHaveText([/^Staging1.*0\.10$/, /^Plate1.*0\.05$/, /^Keyframe1.*0\.04$/]);
  await expect(question.getByRole("list", { name: "It may also make" })).toContainText("Video");
  await expect(question.getByTestId("run-staging")).toHaveCount(0);
  await question.getByRole("button", { name: "Run" }).click();
  await expect(jobsBar(page)).toContainText("Everything in Scene 1");
  await moveJobs(request, "finish");
  await expect(page.getByRole("button", { name: "All done" })).toBeDisabled();
  await expect(cards.harbour.getByRole("listitem")).toHaveText(["From above", "Shot 2"]);
  const job = (await apiState(request)).jobs.at(-1);
  expect(job.progress.filter((each: { step: string }) => each.step === "staging")).toMatchObject([{ asset_id: harbour }]);

  // Each place's people are moved on the page there is, and the other's stay.
  const lighthouse = await call("GET", "/projects/night-signal/scenes/1/staging?location=lighthouse");
  await cards.harbour.getByRole("link", { name: "Move people and cameras" }).click();
  await expect(page).toHaveURL("/projects/night-signal/scenes/1/staging?shot=shot_02");
  await expect(page.getByRole("group", { name: "Shots" }).getByRole("button")).toHaveText(["Shot 2"]);
  await camera(page).focus();
  await page.keyboard.press("Shift+ArrowUp");
  await expect(savingDoes(page)).toContainText("Plate, Keyframe, Video");
  await save(page).click();
  await expect(page).toHaveURL("/projects/night-signal/scenes/1");
  await expect(cards.harbour.getByRole("link", { name: /2 takes/ })).toBeVisible();
  await expect(cards.lighthouse.getByRole("link", { name: /1 take/ })).toBeVisible();
  expect(await call("GET", "/projects/night-signal/scenes/1/staging?location=lighthouse")).toEqual(lighthouse);
  await expect(page.getByRole("row", { name: /Shot 1/ }).getByRole("link", { name: /Keyframe/ })).toContainText("Done");

  // Where it's staged waits while a run goes on.
  await call("POST", "/projects/night-signal/scenes/1/jobs", { data: { action: "run_all" } });
  await call("PUT", settings, { data: { needed: false } });
  await page.reload();
  await expect(cards.harbour.getByRole("button", { name: "Stage it here" })).toBeDisabled();
  await expect(cards.harbour.getByRole("button", { name: "Stage it here" })).toHaveAttribute("title", /Wait until what's being made/);
});

test("running a scene while the set of a place without one is made says that it's staged there then", async ({ page, request }) => {
  await atTwoPlaces(request, { undrawn: true });
  await openScene(page);
  await page.getByRole("button", { name: "Run scene" }).click();
  const question = page.getByRole("dialog", { name: "Run scene 1?" });
  await question.getByRole("radio", { name: "Everything", exact: false }).last().check();
  await expect(question.getByTestId("run-staging")).toHaveText("Harbour is staged once its set is made, and its shots are drawn in it.");
  await expect(question.getByRole("list").first().getByRole("listitem")).toContainText(["Staging1", "Plate1", "Keyframe1", "Video1"]);
  // What staging and drawing it there costs isn't known until then.
  const may = question.getByRole("list", { name: "It may also make" }).getByRole("listitem");
  await expect(may).toHaveText([
    "Staging1cost not known", "Plate1cost not known", "Keyframe1cost not known", "Video1about $0.80", "Lip sync1about $0.30", "Scene1",
  ]);

  // Once it's there, all of it is made for certain.
  await moveJobs(request, "finish");
  await page.reload();
  await expect(page.getByRole("region", { name: "Staging · Harbour" })).toContainText("Not staged yet");
  await page.getByRole("button", { name: "Run scene" }).click();
  await expect(question.getByRole("list").first().getByRole("listitem")).toContainText(["Staging2", "Plate2", "Keyframe2"]);
});

test("a shot moved to another place is seen in that one alone", async ({ page, request }) => {
  const call = await stagedScene(request);
  const { id: harbour } = await call("POST", "/projects/night-signal/locations", { data: { name: "Harbour", description: "Boats" } });
  for (const path of ["jobs", "jobs?step=set"]) {
    await call("POST", `/projects/night-signal/assets/location/${harbour}/${path}`);
    await moveJobs(request, "finish");
  }
  const script = await call("GET", "/projects/night-signal/scenes/1/script");
  script.shots[1].location = harbour;
  await call("PUT", "/projects/night-signal/scenes/1/script", { data: script });
  await call("POST", "/projects/night-signal/scenes/1/jobs", { data: { action: "run_all" } });
  await moveJobs(request, "finish");

  // Both stagings have a camera for it, and both are their places' first takes.
  await openScene(page);
  const there = page.getByRole("region", { name: "Staging · Harbour" }).getByRole("listitem");
  await expect(there).toHaveText(["From above", "Shot 2"]);
  await expect(there.last().locator("img")).toHaveAttribute("src", new RegExp(`v=${harbour}-1-1$`));
  await expect(page.getByRole("region", { name: "Staging · Lighthouse" }).getByRole("listitem")).toHaveText(["From above", "Shot 1"]);
  await page.goto("/projects/night-signal/scenes/1?output=staging/location/lighthouse");
  await expect(drawer(page).getByRole("list", { name: "Pictures of it" }).getByRole("listitem")).toHaveCount(2);
});

test("a script says each of its places' sets that it was written before", async ({ page, request }) => {
  const { call, harbour } = await atTwoPlaces(request);
  await openScene(page);
  // The harbour's shot isn't drawn in its set, so what the set has where is nothing to it.
  await expect(page.getByTestId("script-set")).toHaveCount(1);

  await call("PUT", `/projects/night-signal/scenes/1/slots/staging/settings?location=${harbour}`, { data: { needed: true } });
  await page.goto("/projects/night-signal/scenes/1?output=script");
  await expect(drawer(page).getByTestId("before-set")).toHaveText([/Take 2 was written before Lighthouse's set/, /Take 2 was written before Harbour's set/]);
  await drawer(page).getByRole("radio", { name: "Only the shots chosen" }).check();
  await drawer(page).getByRole("checkbox", { name: /^Shot 2/ }).check();
  await expect(drawer(page).getByRole("button", { name: "Fit it to the set" })).toBeEnabled();
});

test("a script written again says that all of the staging goes with it", async ({ page, request }) => {
  const call = await stagedScene(request);
  await call("PUT", "/projects/night-signal/scenes/1/direction", { data: { direction: "Mara leaves" } });
  await openScene(page);
  await page.getByRole("button", { name: "Run scene" }).click();
  await expect(page.getByTestId("run-staging")).toHaveText(
    "Once the script is written, all of the scene is staged anew from it; the staging there is now stays among its takes.",
  );
});

test("a staging that its changed set leaves as it is says to look at its shots, which are shown in the new one", async ({
  page,
  request,
}) => {
  const call = await stagedScene(request);
  await openScene(page);
  const above = staging(page).getByRole("listitem").first().locator("img");
  await expect(above).toHaveAttribute("src", /v=lighthouse-1-1$/);
  await expect(staging(page).getByTestId("staging-set")).toHaveCount(0);

  await call("POST", "/projects/night-signal/assets/location/lighthouse/jobs?step=set");
  await moveJobs(request, "finish");
  await page.reload();

  await expect(staging(page).getByTestId("staging-set")).toContainText("Everyone still fits; look at the shots again");
  await expect(above).toHaveAttribute("src", /v=lighthouse-2-1$/);
  await page.getByRole("button", { name: "Run scene" }).click();
  await expect(page.getByTestId("run-staging")).toContainText("Everyone still fits, so the staging stays");
  await page.getByRole("button", { name: "Not now" }).click();
  await page.getByRole("button", { name: "Make plate" }).click();
  await agreeToMake(page, "plate");
  await expect(jobsBar(page)).toContainText("Plate");
  await moveJobs(request, "finish");
  await expect(staging(page).getByTestId("staging-set")).toHaveCount(0);
});

// The staging's page, where cameras and people are moved by hand

const CAMERAS = "/projects/night-signal/scenes/1/staging";
// The staging itself in the API, which has the same address there.
const STAGING = CAMERAS;
const view = (page: Page) => page.getByTestId("shot-view");
const camera = (page: Page) => page.getByRole("button", { name: /^The camera,/ });
const lookedAt = (page: Page) => page.getByRole("button", { name: /^The point it looks at,/ });
/** What the page says saving does, in the bar at the bottom. */
const savingDoes = (page: Page) => page.getByTestId("saving-does");
const save = (page: Page) => page.getByRole("button", { name: "Save", exact: true });

async function openCameras(page: Page, shot = "shot_01") {
  await openScene(page);
  await page.goto(`${CAMERAS}?shot=${shot}`);
  await expect(view(page)).toHaveAttribute("data-live", "true");
}

/** Drags a handle so many metres to the right and to the back, as the plan's size has them: the set is 4 m wide. */
async function dragBy(page: Page, handle: Locator, [right, back]: [number, number]) {
  const from = (await handle.boundingBox())!;
  const plan = (await page.getByRole("group", { name: "The plan, from above" }).boundingBox())!;
  const metre = plan.width / 4.6;
  const [x, y] = [from.x + from.width / 2, from.y + from.height / 2];
  await page.mouse.move(x, y);
  await page.mouse.down();
  await page.mouse.move(x + (right * metre) / 2, y, { steps: 4 });
  await page.mouse.move(x + right * metre, y - back * metre, { steps: 4 });
  await page.mouse.up();
}

test("a shot's camera is dragged on the plan, says what that puts out of date, and is saved alone", async ({ page, request }) => {
  const call = await stagedScene(request);
  const before = await call("GET", STAGING);
  await openScene(page);
  await staging(page).getByRole("link", { name: "Move people and cameras" }).click();
  await expect(page).toHaveURL(CAMERAS);
  await expect(page.getByRole("button", { name: "Shot 1" })).toHaveAttribute("aria-pressed", "true");
  await expect(page.getByText("The lighthouse at dusk")).toBeVisible();
  await expect(view(page)).toHaveAttribute("data-live", "true");
  await expect(save(page)).toBeDisabled();

  await dragBy(page, camera(page), [1, 0]);

  await expect(camera(page)).toHaveAccessibleName(/^The camera, 2\.\d\d m from the left wall and 0\.\d\d m from the entrance$/);
  await expect(page.getByRole("button", { name: "Shot 1 changed" })).toBeVisible();
  // Shot 1 has no lip sync: its line is the narrator's.
  await expect(savingDoes(page)).toHaveText(
    "Saving can put out of date: Plate, Keyframe, Video, Subtitles and Scene, in scene 1. Making them again calls their " +
      "models, at a cost. That's about $0.89, at one take of each.",
  );
  await save(page).click();
  await expect(page).toHaveURL("/projects/night-signal/scenes/1");

  const after = await call("GET", STAGING);
  const { position, ...rest } = after.shots.shot_01.camera;
  expect(position[0]).toBeGreaterThan(2.7);
  expect(position[0]).toBeLessThan(2.9);
  expect(position[2]).toBe(1.6);
  // It looks at the same point, and nothing else is touched.
  const { look_at, vertical_fov } = before.shots.shot_01.camera;
  expect(rest).toEqual({ look_at, vertical_fov });
  const moved = { ...before.shots.shot_01, camera: after.shots.shot_01.camera };
  expect(after).toEqual({ ...before, shots: { ...before.shots, shot_01: moved } });
});

test("a handle near the entrance is clear of the bar as the page opens, in a small window with wider letters", async ({ page, request }) => {
  await withMara(request);
  await page.setViewportSize({ width: 1280, height: 720 });
  await openCameras(page);
  // As fonts are on some computers: the buttons over the plan mustn't take another row, which moves it down.
  await page.addStyleTag({ content: "* { letter-spacing: 0.4px }" });
  // Nor with everyone of a full scene to choose among.
  await mara(page).chip.evaluate((chip) => {
    for (let more = 0; more < 9; more++) chip.after(chip.cloneNode(true));
  });
  await expect(camera(page)).toHaveAccessibleName("The camera, 1.80 m from the left wall and 0.30 m from the entrance");
  const { x, y, width, height } = (await camera(page).boundingBox())!;
  const pressed = await page.evaluate(([x, y]) => document.elementFromPoint(x, y)?.closest("button")?.ariaLabel, [x + width / 2, y + height / 2]);
  expect(pressed).toMatch(/^The camera,/);
});

test("the keyboard and the sliders move a camera too, and Undo takes each back", async ({ page, request }) => {
  await stagedScene(request);
  await openCameras(page);
  const undo = page.getByRole("button", { name: "Undo" });
  const height = page.getByRole("slider", { name: "Camera height" });
  await expect(camera(page)).toHaveAccessibleName("The camera, 1.80 m from the left wall and 0.30 m from the entrance");

  await camera(page).focus();
  await page.keyboard.press("ArrowRight");
  await page.keyboard.press("Shift+ArrowUp");
  await expect(camera(page)).toHaveAccessibleName("The camera, 1.90 m from the left wall and 0.80 m from the entrance");
  await lookedAt(page).focus();
  await page.keyboard.press("Shift+ArrowLeft");
  await page.keyboard.press("ArrowDown");
  await expect(lookedAt(page)).toHaveAccessibleName("The point it looks at, 1.60 m from the left wall and 3.90 m from the entrance");
  await height.fill("2.2");
  await page.getByRole("slider", { name: "Height it looks at" }).fill("0.5");
  const angle = page.getByRole("slider", { name: "Angle of view" });
  await expect(angle).toHaveAttribute("min", "5");
  await expect(angle).toHaveAttribute("max", "120");
  await angle.fill("30");
  await expect(page.getByText("30°")).toBeVisible();

  // Each slider's movement, and each run of keys, is taken back as one.
  await undo.click();
  await expect(page.getByText("60°")).toBeVisible();
  await undo.click();
  await expect(page.getByText("1.30 m")).toBeVisible();
  await expect(page.getByText("2.20 m")).toBeVisible();
  await undo.click();
  await expect(page.getByText("1.60 m")).toBeVisible();
  await page.keyboard.press("Control+z");
  await expect(lookedAt(page)).toHaveAccessibleName(/^The point it looks at, 2\.10 m .* 4\.00 m/);
  await page.keyboard.press("Control+z");
  await expect(camera(page)).toHaveAccessibleName(/^The camera, 1\.80 m .* 0\.30 m/);
  await expect(undo).toBeDisabled();
  await expect(savingDoes(page)).toHaveCount(0);

  // The other shot is left for the one whose change it is.
  await page.getByRole("button", { name: "Shot 2" }).click();
  await page.getByRole("button", { name: "Redo" }).click();
  await expect(page.getByRole("button", { name: "Shot 1 changed" })).toHaveAttribute("aria-pressed", "true");
  await expect(camera(page)).toHaveAccessibleName(/^The camera, 1\.90 m .* 0\.80 m/);
});

test("the camera's and its point's handles can both be taken hold of when they're close", async ({ page, request }) => {
  await stagedScene(request);
  await openCameras(page, "shot_02");
  // From 3.60 and 0.50 m to right over the point it looks at.
  await camera(page).focus();
  for (let step = 0; step < 4; step++) await page.keyboard.press("Shift+ArrowLeft");
  for (let step = 0; step < 2; step++) await page.keyboard.press("ArrowLeft");
  for (let step = 0; step < 7; step++) await page.keyboard.press("Shift+ArrowUp");
  await expect(camera(page)).toHaveAccessibleName(/ 1\.40 m .* 4\.00 m/);
  await expect(lookedAt(page)).toHaveAccessibleName(/ 1\.40 m .* 4\.00 m/);

  const [one, other] = [(await camera(page).boundingBox())!, (await lookedAt(page).boundingBox())!];
  expect(Math.hypot(one.x - other.x, one.y - other.y)).toBeGreaterThanOrEqual(43);
  await dragBy(page, lookedAt(page), [1, 0]);
  await expect(camera(page)).toHaveAccessibleName(/ 1\.40 m .* 4\.00 m/);
  await expect(lookedAt(page)).toHaveAccessibleName(/ 2\.(3|4)\d m .* 4\.00 m/);
});

test("what someone does in a shot is changed, and the rest of the staging is saved as it was", async ({ page, request }) => {
  const call = await stagedScene(request);
  const before = await call("GET", STAGING);
  await openCameras(page);
  // Nobody the script names is in the first shot.
  await expect(page.getByRole("group", { name: /^What they do/ })).toHaveCount(0);
  await page.getByRole("button", { name: "Shot 2" }).click();
  await expect(page).toHaveURL(`${CAMERAS}?shot=shot_02`);
  await page.getByRole("group", { name: "What they do in Shot 2" }).getByLabel("Mara").fill("Looks towards the right of the picture.");
  // Her keyframe is drawn by the words; the empty place isn't.
  await expect(savingDoes(page)).toContainText("Saving can put out of date: Keyframe, Video, Lip sync, Subtitles and Scene, in scene 1.");
  await save(page).click();
  await expect(page).toHaveURL("/projects/night-signal/scenes/1");

  const shot = { ...before.shots.shot_02, doing: { mara: "Looks towards the right of the picture." } };
  expect(await call("GET", STAGING)).toEqual({ ...before, shots: { ...before.shots, shot_02: shot } });
});

test("leaving with a camera moved asks first", async ({ page, request }) => {
  await stagedScene(request);
  await openCameras(page);
  await camera(page).focus();
  await page.keyboard.press("ArrowRight");
  await page.getByRole("link", { name: "Cancel" }).click();
  const question = page.getByRole("dialog", { name: "Leave without saving?" });
  await expect(question).toBeVisible();
  await question.getByRole("button", { name: "Keep editing" }).click();
  await expect(page).toHaveURL(`${CAMERAS}?shot=shot_01`);
  expect(await asksBeforeLeaving(page)).toBe(true);
});

test("a staging made again while the page is open is taken at once, or offered over what's changed", async ({ page, request }) => {
  const call = await stagedScene(request);
  const again = async (across: number) => {
    const now = await call("GET", STAGING);
    now.shots.shot_01.camera.position[0] = across;
    await call("PUT", STAGING, { data: now });
  };
  // Something that's being made has the page look at the jobs, and load again once it's done.
  await call("POST", "/projects/night-signal/scenes/1/jobs", { data: { action: "redo", step: "music" } });
  await openCameras(page);
  await again(1);
  await moveJobs(request, "finish");
  await expect(camera(page)).toHaveAccessibleName(/^The camera, 1\.00 m/);

  await call("POST", "/projects/night-signal/scenes/1/jobs", { data: { action: "redo", step: "music" } });
  await page.reload();
  await camera(page).focus();
  await page.keyboard.press("ArrowRight");
  await again(3);
  await moveJobs(request, "finish");
  await expect(page.getByText("The scene's staging has changed since this was opened: take 3 is in use.")).toBeVisible();
  await expect(camera(page)).toHaveAccessibleName(/^The camera, 1\.10 m/);
  await page.getByRole("button", { name: "Open the new staging" }).click();
  await page.getByRole("dialog", { name: "Open the new staging?" }).getByRole("button", { name: "Open it" }).click();
  await expect(camera(page)).toHaveAccessibleName(/^The camera, 3\.00 m/);
  await expect(save(page)).toBeDisabled();
});

// People, moved by hand

/** A button over the plan, by what it chooses. */
const chip = (page: Page, name: string) => page.getByRole("toolbar", { name: "What to move" }).getByRole("button", { name, exact: true });
/** Mara's button over the plan, and her two handles on it. */
const mara = (page: Page) => ({
  chip: page.getByRole("toolbar", { name: "What to move" }).getByRole("button", { name: "Mara" }).first(),
  spot: page.getByRole("button", { name: /^Mara, / }),
  turn: page.getByRole("button", { name: /^The way Mara faces, / }),
});

/**
 * The staged scene with Mara in both its shots, where the cast has her unless the second moves her: 1.2 and 3 m. The
 * first shot's camera is on her, or looks at this point; the second's isn't.
 */
async function withMara(request: Parameters<typeof stagedScene>[0], { looks = [1.5, 3.3, 1.3], moved = [] as object[] } = {}) {
  const call = await stagedScene(request);
  const script = await call("GET", "/projects/night-signal/scenes/1/script");
  script.shots[0].characters = ["mara"];
  await call("PUT", "/projects/night-signal/scenes/1/script", { data: script });
  const now = await call("GET", STAGING);
  now.shots.shot_01.camera.look_at = looks;
  now.shots.shot_02.moved = moved;
  await call("PUT", STAGING, { data: now });
  // What that put out of date is made again, so what a move does is told alone.
  await call("POST", "/projects/night-signal/scenes/1/jobs", { data: { action: "run_all" } });
  await moveJobs(request, "finish");
  return call;
}

/** Where a spot on the floor is in the window: the plan shows 0.3 m past the walls of a set of 4 by 6 m. */
async function onPlan(page: Page, [right, back]: [number, number]) {
  const plan = (await page.getByRole("group", { name: "The plan, from above" }).boundingBox())!;
  const metre = plan.width / 4.6;
  return { x: plan.x + (right + 0.3) * metre, y: plan.y + (6.3 - back) * metre, metre };
}

test("someone is taken hold of with the mouse, and moved in every shot that has them there, or in one", async ({ page, request }) => {
  const call = await withMara(request);
  const before = await call("GET", STAGING);
  await openCameras(page);
  await expect(mara(page).chip).toHaveAttribute("aria-pressed", "false");
  await expect(mara(page).spot).toHaveCount(0);

  const { x, y, metre } = await onPlan(page, [1.2, 3]);
  await page.mouse.move(x, y);
  await page.mouse.down();
  await page.mouse.move(x + metre / 2, y, { steps: 4 });
  await page.mouse.move(x + metre, y, { steps: 4 });
  await page.mouse.up();

  await expect(mara(page).chip).toHaveAttribute("aria-pressed", "true");
  await expect(mara(page).spot).toHaveAccessibleName(/^Mara, 2\.(19|2\d) m from the left wall and (2\.99|3\.0\d) m from the entrance$/);
  await expect(mara(page).spot).toBeFocused();
  await expect(camera(page)).toHaveCount(0);
  const there = await mara(page).spot.getAttribute("aria-label");
  const all = page.getByRole("radio", { name: "In Shots 1 and 2" });
  const only = page.getByRole("radio", { name: "Only in Shot 1" });
  const along = page.getByRole("checkbox", { name: "And the camera on them (Shot 1)" });
  await expect(all).toBeChecked();
  await expect(along).toBeChecked();
  for (const shot of ["Shot 1 changed", "Shot 2 changed"]) await expect(page.getByRole("button", { name: shot })).toBeVisible();
  await expect(savingDoes(page)).toContainText("Saving can put out of date: Plate, Keyframe ×2,");

  // The choices go for the move that's made, which stays where it was dropped.
  await only.check();
  await expect(page.getByRole("button", { name: "Shot 2 changed" })).toHaveCount(0);
  await expect(mara(page).spot).toHaveAccessibleName(there!);
  await expect(savingDoes(page)).toContainText("Saving can put out of date: Plate, Keyframe, Video");
  await along.uncheck();
  await expect(savingDoes(page)).toContainText("Saving can put out of date: Keyframe, Video");
  await all.check();
  await along.check();
  await expect(savingDoes(page)).toContainText("Saving can put out of date: Plate, Keyframe ×2,");
  // It's all one change.
  await page.getByRole("button", { name: "Undo" }).click();
  await expect(mara(page).spot).toHaveAccessibleName(/^Mara, 1\.20 m .* 3\.00 m/);
  await expect(page.getByRole("button", { name: "Undo" })).toBeDisabled();
  await page.getByRole("button", { name: "Redo" }).click();

  await save(page).click();
  await expect(page).toHaveURL("/projects/night-signal/scenes/1");
  const after = await call("GET", STAGING);
  const [was, now] = [before.cast[0], after.cast[0]];
  expect(now).toEqual({ ...was, position: now.position });
  const by = [0, 1].map((axis) => now.position[axis] - was.position[axis]);
  expect(by[0]).toBeGreaterThan(0.95);
  const { look_at } = after.shots.shot_01.camera;
  expect(look_at[0]).toBeCloseTo(1.5 + by[0], 6);
  expect(look_at[1]).toBeCloseTo(3.3 + by[1], 6);
  expect(look_at[2]).toBe(1.3);
  const shot = { ...before.shots.shot_01, camera: { ...before.shots.shot_01.camera, look_at } };
  expect(after).toEqual({ ...before, cast: [now], shots: { ...before.shots, shot_01: shot } });
});

test("someone is moved, turned and sat down with the keyboard alone, and Undo takes each back in the shot that's shown", async ({
  page,
  request,
}) => {
  await withMara(request);
  await openCameras(page, "shot_02");
  await chip(page, "Camera").focus();
  await page.keyboard.press("ArrowRight");
  await page.keyboard.press("Enter");
  // The choice stays on its button, and the handles are next but one, whoever else there is to choose.
  await expect(mara(page).chip).toBeFocused();
  await page.keyboard.press("Tab");
  await page.keyboard.press("Tab");
  await expect(mara(page).spot).toBeFocused();
  await page.keyboard.press("ArrowUp");
  await page.keyboard.press("Shift+ArrowRight");
  await expect(mara(page).spot).toHaveAccessibleName("Mara, 1.70 m from the left wall and 3.10 m from the entrance");
  await page.keyboard.press("Tab");
  await page.keyboard.press("ArrowRight");
  await page.keyboard.press("Shift+ArrowLeft");
  await expect(mara(page).turn).toHaveAccessibleName("The way Mara faces, 110° clockwise from the back wall");

  const [standing, sitting] = ["Standing", "Sitting"].map((name) => page.getByRole("button", { name, exact: true }));
  const height = page.getByRole("combobox", { name: "Seat height" });
  await expect(standing).toHaveAttribute("aria-pressed", "true");
  await expect(height).toHaveCount(0);
  await sitting.press("Enter");
  await expect(height.locator("option")).toHaveText(["0.45 m, bench", "1.00 m, cabinet"]);
  await expect(height).toHaveValue("0.45");
  // Onto the cabinet, whose top is a metre up.
  await mara(page).spot.focus();
  for (const key of ["Shift+ArrowRight", "Shift+ArrowRight", "Shift+ArrowUp", "Shift+ArrowUp", "ArrowUp"]) await page.keyboard.press(key);
  await expect(mara(page).spot).toHaveAccessibleName(/^Mara, 2\.70 m .* 4\.20 m/);
  await expect(height).toHaveValue("0.45");
  await page.keyboard.press("Shift+ArrowUp");
  await page.keyboard.press("ArrowDown");
  await expect(height).toHaveValue("1");
  await standing.press("Enter");
  await expect(height).toHaveCount(0);

  // The first shot has all of it too, and isn't gone to.
  await expect(page.getByRole("button", { name: "Shot 1 changed" })).toBeVisible();
  const undo = page.getByRole("button", { name: "Undo" });
  await undo.click();
  await expect(height).toHaveValue("1");
  await undo.click();
  await expect(mara(page).spot).toHaveAccessibleName(/^Mara, 1\.70 m .* 3\.10 m/);
  await expect(height).toHaveValue("0.45");
  await undo.click();
  await expect(height).toHaveCount(0);
  await undo.click();
  await expect(mara(page).turn).toHaveAccessibleName(/ 150° /);
  await undo.click();
  await expect(mara(page).spot).toHaveAccessibleName(/^Mara, 1\.20 m .* 3\.00 m/);
  await expect(undo).toBeDisabled();
  await expect(page.getByRole("button", { name: "Shot 2" })).toHaveAttribute("aria-pressed", "true");
  await expect(page.getByRole("button", { name: /changed/ })).toHaveCount(0);
});

test("a press gets to someone under the point the camera looks at, and back, and the handle that turns them is dragged", async ({
  page,
  request,
}) => {
  await withMara(request, { looks: [1.2, 3, 1.3] });
  await openCameras(page);
  await expect(lookedAt(page)).toHaveAccessibleName(/ 1\.20 m .* 3\.00 m/);
  const { x, y } = await onPlan(page, [1.2, 3]);
  // The first press is on the point, whose arrow keys it's ready for.
  await page.mouse.click(x, y);
  await expect(lookedAt(page)).toBeFocused();
  await page.mouse.click(x, y);
  await expect(mara(page).spot).toBeFocused();
  await expect(page.getByRole("slider")).toHaveCount(0);
  await page.mouse.click(x, y);
  await expect(lookedAt(page)).toBeFocused();
  await expect(page.getByRole("slider", { name: "Camera height" })).toBeVisible();
  await page.mouse.click(x, y);
  // Nothing's there.
  const nothing = await onPlan(page, [2.3, 1.2]);
  await page.mouse.click(nothing.x, nothing.y);
  await expect(mara(page).spot).toBeVisible();
  await expect(page.getByRole("button", { name: "Undo" })).toBeDisabled();

  // She faces 150 degrees, and is turned to face left: from her, the handle goes from below on the right to the left.
  const [spot, turn] = [(await mara(page).spot.boundingBox())!, (await mara(page).turn.boundingBox())!];
  const from = { x: turn.x + turn.width / 2, y: turn.y + turn.height / 2 };
  expect(Math.hypot(turn.x - spot.x, turn.y - spot.y)).toBeCloseTo(44, 0);
  await page.mouse.move(from.x, from.y);
  await page.mouse.down();
  await page.mouse.move(x, y + 60, { steps: 4 });
  await page.mouse.move(x - 50, y, { steps: 4 });
  await page.mouse.up();
  await expect(mara(page).turn).toHaveAccessibleName("The way Mara faces, 270° clockwise from the back wall");
  await expect(mara(page).turn).toBeFocused();
  // Turned where she is: the camera still looks at her.
  await expect(savingDoes(page)).toContainText("Saving can put out of date: Keyframe ×2,");
});

test("someone a shot has elsewhere is moved there alone, and put back where the scene has them", async ({ page, request }) => {
  const moved = [{ character: "mara", position: [1.9, 2.4], facing: 40, pose: "standing", seat_height: 0 }];
  const call = await withMara(request, { moved });
  await openCameras(page, "shot_02");
  await mara(page).chip.click();
  // There's nothing to choose: no other shot has her there.
  await expect(page.getByRole("radio")).toHaveCount(0);
  await mara(page).spot.press("ArrowLeft");
  await expect(page.getByRole("button", { name: "Shot 2 changed" })).toBeVisible();
  await expect(page.getByRole("button", { name: "Shot 1 changed" })).toHaveCount(0);

  await page.getByRole("button", { name: "Back to their place at the start" }).click();
  await expect(mara(page).spot).toHaveAccessibleName(/^Mara, 1\.20 m .* 3\.00 m/);
  await expect(page.getByRole("button", { name: "Back to their place at the start" })).toHaveCount(0);
  await expect(page.getByRole("radio", { name: "In Shots 1 and 2" })).toBeChecked();
  // Another shot starts with the choices as they were.
  await page.getByRole("radio", { name: "Only in Shot 2" }).check();
  await page.getByRole("button", { name: "Shot 1" }).click();
  await expect(page.getByRole("radio", { name: "In Shots 1 and 2" })).toBeChecked();
  await save(page).click();
  await expect(page).toHaveURL("/projects/night-signal/scenes/1");
  expect((await call("GET", STAGING)).shots.shot_02.moved).toEqual([]);
});

test("the choices are about all of someone's moves in a shot, and stay theirs while something else is chosen", async ({ page, request }) => {
  const call = await withMara(request);
  const before = await call("GET", STAGING);
  await openCameras(page);
  const only = page.getByRole("radio", { name: "Only in Shot 1" });
  const along = page.getByRole("checkbox", { name: "And the camera on them (Shot 1)" });
  const second = page.getByRole("button", { name: "Shot 2 changed" });
  await mara(page).chip.click();
  await mara(page).spot.press("Shift+ArrowRight");
  await mara(page).turn.press("ArrowRight");
  await expect(second).toBeVisible();
  // The turn came last, and the move goes for this shot alone too.
  await only.check();
  await expect(second).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Shot 1 changed" })).toBeVisible();

  // Away and back, they're as they were chosen.
  await page.getByRole("button", { name: "Camera", exact: true }).click();
  await mara(page).chip.click();
  await expect(only).toBeChecked();
  await expect(along).toBeChecked();
  await along.uncheck();
  await expect(second).toHaveCount(0);
  await page.getByRole("button", { name: "Shot 2" }).click();
  await page.getByRole("button", { name: "Shot 1 changed" }).click();
  await expect(along).not.toBeChecked();

  // Ctrl+Z undoes from there as from anywhere: the turn, then the move.
  await along.focus();
  await page.keyboard.press("ControlOrMeta+z");
  await expect(mara(page).turn).toHaveAccessibleName(/ 150° /);
  await page.keyboard.press("ControlOrMeta+Shift+z");
  await save(page).click();
  await expect(page).toHaveURL("/projects/night-signal/scenes/1");
  const after = await call("GET", STAGING);
  const there = { ...before.cast[0], position: [1.7, 3], facing: 155 };
  const first = { ...before.shots.shot_01, moved: [there] };
  expect(after).toEqual({ ...before, shots: { ...before.shots, shot_01: first } });
});

test("someone moved where a camera looks doesn't take it along, neither on from there nor back", async ({ page, request }) => {
  const call = await withMara(request, { looks: [2.2, 3, 1.3] });
  const before = await call("GET", STAGING);
  await openCameras(page);
  await mara(page).chip.click();
  const camera = page.getByRole("checkbox", { name: /And the camera on them/ });
  await page.getByRole("radio", { name: "Only in Shot 1" }).check();
  for (const key of ["Shift+ArrowRight", "Shift+ArrowRight"]) await mara(page).spot.press(key);
  await expect(mara(page).spot).toHaveAccessibleName(/^Mara, 2\.20 m .* 3\.00 m/);
  await expect(camera).toHaveCount(0);
  await mara(page).turn.focus();
  await mara(page).spot.press("ArrowUp");
  await expect(camera).toHaveCount(0);
  await page.getByRole("button", { name: "Back to their place at the start" }).click();
  await expect(mara(page).spot).toHaveAccessibleName(/^Mara, 1\.20 m .* 3\.00 m/);
  // It's as it was, so there's nothing to save.
  await expect(save(page)).toBeDisabled();
  expect(await call("GET", STAGING)).toEqual(before);
});

test("someone moved to where another shot has them goes on alone, as the page said", async ({ page, request }) => {
  const moved = [{ character: "mara", position: [1.7, 3], facing: 150, pose: "standing", seat_height: 0 }];
  await withMara(request, { moved });
  await openCameras(page);
  await mara(page).chip.click();
  await expect(page.getByRole("radio")).toHaveCount(0);
  await mara(page).spot.press("Shift+ArrowRight");
  await page.getByRole("button", { name: "Sitting", exact: true }).click();
  await expect(page.getByRole("combobox", { name: "Seat height" })).toBeVisible();
  await expect(page.getByRole("radio")).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Shot 1 changed" })).toBeVisible();
  await expect(page.getByRole("button", { name: "Shot 2 changed" })).toHaveCount(0);
});

test("the live view shows someone sit down, on the same canvas", async ({ page, request }) => {
  await withMara(request);
  // High enough for the whole picture to be clear of the bar, whose words change.
  await page.setViewportSize({ width: 1280, height: 1100 });
  await openCameras(page);
  await wallsLoaded(page);
  await mara(page).chip.click();
  const canvas = (await view(page).locator("canvas").elementHandle())!;
  const drawn = async () => (await view(page).screenshot()).toString("base64");
  const before = await drawn();
  await page.getByRole("button", { name: "Sitting", exact: true }).click();
  await expect.poll(async () => (await drawn()) === before).toBe(false);
  await expect(view(page)).toHaveAttribute("data-live", "true");
  expect(await canvas.evaluate((each) => each.isConnected)).toBe(true);
  await page.getByRole("button", { name: "Undo" }).click();
  await expect.poll(async () => (await drawn()) === before).toBe(true);
});

// Extras and placed props, which are in every shot

/** Where something that's chosen is, on the plan. */
const spotOf = (page: Page, name: string) => page.getByRole("button", { name: new RegExp(`^${name}, `) });

async function add(page: Page, what: string) {
  await page.getByRole("button", { name: "Add", exact: true }).click();
  await page.getByRole("group", { name: "What to add" }).getByRole("button", { name: what }).click();
}

test("someone is put in the background of every shot, moved, sat down and taken out again", async ({ page, request }) => {
  await withMara(request);
  await openCameras(page);
  const adding = page.getByRole("button", { name: "Add", exact: true });
  await adding.press("Enter");
  await expect(adding).toHaveAttribute("aria-expanded", "true");
  await expect(page.getByText("The project has no other props.")).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(adding).toBeFocused();
  await expect(page.getByRole("group", { name: "What to add" })).toHaveCount(0);

  await add(page, "Someone in the background");
  await expect(chip(page, "extra 1")).toHaveAttribute("aria-pressed", "true");
  await expect(chip(page, "extra 1")).toBeFocused();
  for (const shot of ["Shot 1 changed", "Shot 2 changed"]) await expect(page.getByRole("button", { name: shot })).toBeVisible();
  await expect(page.getByText("puts each one's keyframe out of date")).toBeVisible();
  await expect(savingDoes(page)).toContainText("Saving can put out of date: Keyframe ×2,");
  // They're in every shot, so there's nothing to choose.
  await expect(page.getByRole("radio")).toHaveCount(0);

  const there = (await spotOf(page, "extra 1").getAttribute("aria-label"))!;
  await spotOf(page, "extra 1").focus();
  await page.keyboard.press("ArrowDown");
  await page.keyboard.press("Shift+ArrowLeft");
  await expect(spotOf(page, "extra 1")).not.toHaveAccessibleName(there);
  await page.getByRole("button", { name: /^The way extra 1 faces, 180°/ }).press("ArrowRight");
  await expect(page.getByRole("button", { name: /^The way extra 1 faces, 185°/ })).toBeVisible();
  await page.getByRole("button", { name: "Sitting", exact: true }).click();
  await expect(page.getByRole("combobox", { name: "Seat height" })).toHaveValue("0.45");
  const undo = page.getByRole("button", { name: "Undo" });
  await undo.click();
  await undo.click();
  await undo.click();
  await expect(spotOf(page, "extra 1")).toHaveAccessibleName(there);

  await page.getByRole("button", { name: "Remove" }).click();
  await expect(chip(page, "extra 1")).toHaveCount(0);
  await expect(chip(page, "Camera")).toBeFocused();
  await expect(chip(page, "Camera")).toHaveAttribute("aria-pressed", "true");
  await expect(save(page)).toBeDisabled();
  await undo.click();
  await expect(chip(page, "extra 1")).toHaveAttribute("aria-pressed", "false");
  await expect(page.getByRole("button", { name: "Shot 1 changed" })).toHaveAttribute("aria-pressed", "true");
});

test("a prop is put in the scene, sized and colored, and stood on the cabinet, and is saved as that alone", async ({ page, request }) => {
  const call = await withMara(request);
  await call("POST", "/projects/night-signal/props", { data: { name: "Cup", description: "Tin", must_match: true } });
  const before = await call("GET", STAGING);
  // High enough for the whole picture to be clear of the bar.
  await page.setViewportSize({ width: 1280, height: 1100 });
  await openCameras(page, "shot_02");
  await add(page, "Cup");
  await expect(chip(page, "Cup")).toBeFocused();
  await expect(page.getByText("This prop must match its picture")).toBeVisible();
  await expect(page.getByText("puts each one's plate and keyframe out of date")).toBeVisible();
  await expect(savingDoes(page)).toContainText("Saving can put out of date: Plate ×2, Keyframe ×2,");
  const height = page.getByRole("slider", { name: "Height over the floor" });
  await expect(height).toHaveValue("0");

  await page.getByRole("spinbutton", { name: "Width" }).fill("0.5");
  await page.getByRole("spinbutton", { name: "Height" }).fill("0");
  // Nothing has no height: it keeps the one it had.
  await expect(height).toHaveAttribute("max", "2.7");
  await page.getByRole("spinbutton", { name: "Height" }).fill("0.6");
  await page.getByLabel("Color").fill("#ff00ff");
  const from = (await spotOf(page, "Cup").boundingBox())!;
  const to = await onPlan(page, [2.6, 4.5]);
  await page.mouse.move(from.x + 22, from.y + 22);
  await page.mouse.down();
  await page.mouse.move(to.x, to.y, { steps: 8 });
  await page.mouse.up();
  await expect(spotOf(page, "Cup")).toHaveAccessibleName(/^Cup, 2\.(59|6\d?) m .* 4\.(49|5\d?) m/);
  await expect(height).toHaveValue("1");
  // In its color, in the browser's drawing.
  const purple = async () => {
    const { data } = await sharp(await view(page).screenshot()).removeAlpha().raw().toBuffer({ resolveWithObject: true });
    let count = 0;
    for (let at = 0; at < data.length; at += 3) if (data[at] > 100 && data[at + 2] > 100 && data[at + 1] < 40) count++;
    return count;
  };
  await expect.poll(purple).toBeGreaterThan(500);

  await save(page).click();
  await expect(page).toHaveURL("/projects/night-signal/scenes/1");
  const after = await call("GET", STAGING);
  const cup = after.props.at(-1);
  expect({ ...cup, center: [] }).toEqual({ prop: "cup", size: [0.5, 0.3, 0.6], center: [], turn: 0, colour: "#ff00ff" });
  expect(cup.center[2]).toBe(1.3);
  expect(after).toEqual({ ...before, props: [...before.props, cup] });

  // Opened again, it's there, and a press anywhere on it takes hold of it; one on the radio beside it, of that.
  await page.goto(CAMERAS);
  await expect(view(page)).toHaveAttribute("data-live", "true");
  const edge = await onPlan(page, [2.4, 4.5]);
  await page.mouse.click(edge.x, edge.y);
  await expect(spotOf(page, "Cup")).toBeFocused();
  const radio = await onPlan(page, [2.95, 4.35]);
  await page.mouse.click(radio.x, radio.y);
  await expect(spotOf(page, "Radio")).toBeFocused();
  await page.getByRole("button", { name: "Remove" }).click();
  await expect(chip(page, "Radio")).toHaveCount(0);
  // It can be put back, where it was.
  await add(page, "Radio");
  await expect(spotOf(page, "Radio")).toHaveAccessibleName(/^Radio, 2\.90 m .* 4\.40 m/);
  await expect(height).toHaveValue("1");
});

test("Undo during a drag lets go of what goes with it, and leaves everyone else where they are", async ({ page, request }) => {
  const call = await withMara(request);
  const before = await call("GET", STAGING);
  await openCameras(page);
  await add(page, "Someone in the background");
  await chip(page, "visitor").click();
  await page.getByRole("button", { name: "Remove" }).click();
  await chip(page, "extra 1").click();
  const from = (await spotOf(page, "extra 1").boundingBox())!;
  const [x, y] = [from.x + from.width / 2, from.y + from.height / 2];
  await page.mouse.move(x, y);
  await page.mouse.down();
  await page.mouse.move(x + 30, y, { steps: 3 });
  // The drag, then the visitor's removal: it's the visitor who's first now.
  for (let time = 0; time < 2; time++) await page.keyboard.press("ControlOrMeta+z");
  await expect(chip(page, "visitor")).toBeVisible();
  await page.mouse.move(x + 60, y + 30, { steps: 3 });
  await page.mouse.up();
  await page.mouse.move(x, y, { steps: 3 });
  await chip(page, "extra 1").click();
  await page.getByRole("button", { name: "Remove" }).click();
  await expect(save(page)).toBeDisabled();
  expect(await call("GET", STAGING)).toEqual(before);
});

test("the focus stays on the page when Undo takes away what had it", async ({ page, request }) => {
  await withMara(request);
  await openCameras(page);
  await page.getByRole("button", { name: "Add", exact: true }).press("Enter");
  await page.keyboard.press("Tab");
  await page.keyboard.press("Enter");
  await expect(chip(page, "extra 1")).toBeFocused();
  await page.keyboard.press("ControlOrMeta+z");
  await expect(chip(page, "extra 1")).toHaveCount(0);
  await expect(chip(page, "Camera")).toBeFocused();
});

test("a large prop is dragged by any part of it, once it's chosen too", async ({ page, request }) => {
  const call = await withMara(request);
  const now = await call("GET", STAGING);
  now.props[0] = { ...now.props[0], size: [1.6, 1, 0.4], center: [2, 3.5, 0.2] };
  await call("PUT", STAGING, { data: now });
  await openCameras(page);
  const across = async () => Number((await spotOf(page, "Radio").getAttribute("aria-label"))!.match(/, ([\d.]+) m/)![1]);
  await chip(page, "Radio").click();
  for (const at of [2, 2.3]) {
    expect(await across()).toBeCloseTo(at, 1);
    // Near its corner.
    const { x, y, metre } = await onPlan(page, [at + 0.65, 3.85]);
    await page.mouse.move(x, y);
    await page.mouse.down();
    await page.mouse.move(x + 0.3 * metre, y, { steps: 4 });
    await page.mouse.up();
  }
  expect(await across()).toBeCloseTo(2.6, 1);
});

test("no more are put in the background than the API takes", async ({ page, request }) => {
  const call = await stagedScene(request);
  const now = await call("GET", STAGING);
  const [visitor] = now.extras;
  now.extras = Array.from({ length: 60 }, (_, index) => ({ ...visitor, name: `extra ${index + 1}` }));
  await call("PUT", STAGING, { data: now });
  await openCameras(page);
  await page.getByRole("button", { name: "Add", exact: true }).click();
  await expect(page.getByRole("button", { name: "Someone in the background 60 at most" })).toBeDisabled();
});

test("what the extras do, and what's added at the end, is said for a shot alone", async ({ page, request }) => {
  const call = await withMara(request);
  const before = await call("GET", STAGING);
  await openCameras(page, "shot_02");
  const extras = page.getByRole("textbox", { name: "What the extras do in Shot 2" });
  const end = page.getByRole("textbox", { name: "What's added at the end in Shot 2" });
  await expect(extras).toHaveValue("Someone waiting.");
  await expect(extras).toHaveAttribute("maxlength", "1000");
  await extras.fill("Someone asleep.");
  await end.fill("Rain on the window.");
  await expect(savingDoes(page)).toContainText("Saving can put out of date: Keyframe, Video");
  await expect(page.getByRole("button", { name: "Shot 1 changed" })).toHaveCount(0);

  // With nobody in the background there's nothing to say of them.
  await chip(page, "visitor").click();
  await page.getByRole("button", { name: "Remove" }).click();
  await expect(extras).toHaveCount(0);
  await expect(end).toHaveValue("Rain on the window.");
  await page.getByRole("button", { name: "Undo" }).click();
  await save(page).click();
  await expect(page).toHaveURL("/projects/night-signal/scenes/1");
  const shot = { ...before.shots.shot_02, extras: "Someone asleep.", add: "Rain on the window." };
  expect(await call("GET", STAGING)).toEqual({ ...before, shots: { ...before.shots, shot_02: shot } });
});

/** Waits until the page no longer scrolls, as it goes on doing once a finger has let go: a tap before only stops it. */
async function stopped(page: Page) {
  await page.evaluate(async () => {
    let [last, still] = [window.scrollY, 0];
    while (still < 12) {
      await new Promise(requestAnimationFrame);
      still = window.scrollY === last ? still + 1 : 0;
      last = window.scrollY;
    }
  });
}

/** What the page says of a staging that isn't the one it has, above "Save": of the take given, or of any. */
const newerStaging = (page: Page, take?: number) =>
  page.getByText(
    new RegExp(`^The scene's staging has changed since this was opened: take ${take ?? "\\d+"} is in use\\. Saving puts yours in use instead`),
  );
/** Shot 1's camera in use, from the left wall, and how many takes the staging has. */
async function inUse(call: Awaited<ReturnType<typeof stagedScene>>) {
  const { takes } = await call("GET", "/projects/night-signal/scenes/1/slots/staging");
  return { across: (await call("GET", STAGING)).shots.shot_01.camera.position[0], takes: takes.length };
}
/** Saves the scene's staging with shot 1's camera so far from the left wall, as another tab does. */
async function saveElsewhere(call: Awaited<ReturnType<typeof stagedScene>>, across: number) {
  const now = await call("GET", STAGING);
  now.shots.shot_01.camera.position[0] = across;
  await call("PUT", STAGING, { data: now });
}

test("what saving does is said of the scene as it is: what's out of date already isn't, and it's asked again once that's made", async ({
  page,
  request,
}) => {
  const call = await stagedScene(request);
  await saveElsewhere(call, 1);
  await call("POST", "/projects/night-signal/scenes/1/jobs", { data: { action: "run_all" } });
  await openCameras(page);
  await camera(page).focus();
  await page.keyboard.press("ArrowRight");
  await expect(savingDoes(page)).toHaveText("Saving puts nothing more out of date.");

  await moveJobs(request, "finish");

  await expect(savingDoes(page)).toContainText("Saving can put out of date: Plate, Keyframe, Video, Subtitles and Scene, in scene 1.");
});

test("a picture that failed when it was made again is still told as going out of date", async ({ page, request }) => {
  const call = await stagedScene(request);
  await call("POST", "/projects/night-signal/scenes/1/jobs", { data: { action: "redo", step: "plate", shot: "shot_01" } });
  await moveJobs(request, "fail", "The image model refused it");
  await openCameras(page);
  await camera(page).focus();
  await page.keyboard.press("ArrowRight");
  await expect(savingDoes(page)).toContainText("Saving can put out of date: Plate, Keyframe, Video, Subtitles and Scene, in scene 1.");
});

test("a staging saved in another tab is told of before it's saved over, though no job tells of it", async ({ page, request }) => {
  const call = await stagedScene(request);
  await openCameras(page);
  await saveElsewhere(call, 3);
  await camera(page).focus();
  await page.keyboard.press("ArrowRight");
  await expect(newerStaging(page)).toBeVisible();
  await expect(page.getByRole("button", { name: "Open the new staging" })).toBeVisible();
  // What shot 1's camera had made is out of date since the other tab's save.
  await expect(savingDoes(page)).toHaveText("Saving puts nothing more out of date.");
  expect(await inUse(call)).toEqual({ across: 3, takes: 2 });

  // Another after it is told of too.
  await saveElsewhere(call, 2.5);
  await page.keyboard.press("ArrowRight");
  await expect(newerStaging(page, 3)).toBeVisible();

  // Told of it, they save over it on purpose.
  await save(page).click();
  await expect(page).toHaveURL("/projects/night-signal/scenes/1");
  expect(await inUse(call)).toEqual({ across: 2, takes: 4 });
});

test("cameras saved earlier aren't put back by a page shown as it was before, after Back", async ({ page, request }) => {
  const call = await stagedScene(request);
  await openScene(page);
  await staging(page).getByRole("link", { name: "Move people and cameras" }).click();
  await expect(view(page)).toHaveAttribute("data-live", "true");
  await camera(page).focus();
  await page.keyboard.press("Shift+ArrowRight");
  await save(page).click();
  await expect(page).toHaveURL("/projects/night-signal/scenes/1");
  expect(await inUse(call)).toEqual({ across: 2.3, takes: 2 });

  await page.goBack();
  await expect(view(page)).toHaveAttribute("data-live", "true");
  await page.getByRole("button", { name: "Shot 2" }).click();
  await camera(page).focus();
  await page.keyboard.press("Shift+ArrowLeft");
  await expect(newerStaging(page)).toBeVisible();
  await page.getByRole("button", { name: "Open the new staging" }).click();
  await page.getByRole("dialog", { name: "Open the new staging?" }).getByRole("button", { name: "Open it" }).click();
  await page.getByRole("button", { name: "Shot 1" }).click();
  await expect(camera(page)).toHaveAccessibleName(/^The camera, 2\.30 m/);
});

test("a check that fails says so, and a save over a staging the page wasn't told of is refused first", async ({ page, request }) => {
  const call = await stagedScene(request);
  await openCameras(page);
  await saveElsewhere(call, 3);
  // The page's first action is the check. The route stays, since taking it away can lose what's asked just then.
  let failed = false;
  await page.route("**/scenes/1/staging?*", (route) => {
    if (failed || route.request().method() !== "POST") return route.fallback();
    failed = true;
    return route.abort();
  });
  await camera(page).focus();
  await page.keyboard.press("ArrowRight");
  await expect(savingDoes(page)).toHaveText("What saving puts out of date couldn't be found out.");
  await expect(newerStaging(page)).toHaveCount(0);

  await save(page).click();

  await expect(page.getByRole("alert").filter({ hasText: "Nothing was saved: the scene is staged as take 2 now" })).toBeVisible();
  await expect(newerStaging(page)).toBeVisible();
  await expect(page).toHaveURL(`${CAMERAS}?shot=shot_01`);
  expect(await inUse(call)).toEqual({ across: 3, takes: 2 });
  await save(page).click();
  await expect(page).toHaveURL("/projects/night-signal/scenes/1");
  expect(await inUse(call)).toEqual({ across: 1.9, takes: 3 });
});

for (const [how, end] of [
  ["is ended", endSession],
  // The cookie lasts no longer than the session.
  ["has lasted its time", (context: BrowserContext) => context.clearCookies()],
] as const) {
  test(`cameras moved are kept when the session ${how} with nothing being made, and saved once it's logged in again`, async ({
    page,
    context,
    request,
  }) => {
    const call = await stagedScene(request);
    await openCameras(page);
    await end(context, request);
    await camera(page).focus();
    await page.keyboard.press("ArrowRight");
    const refused = page.getByTestId("session-refused");
    await expect(refused).toContainText("Your session has ended");
    await expect(save(page)).toBeDisabled();
    await expect(savingDoes(page)).toHaveCount(0);

    const logInAgain = async () => {
      const link = page.getByRole("link", { name: "Log in again" });
      const [other] = await Promise.all([context.waitForEvent("page"), link.click()]);
      await logIn(other, "alice", ALICE_PASSWORD);
      await expect(other).toHaveURL("/");
      // They come back to this tab.
      await page.evaluate(() => window.dispatchEvent(new Event("focus")));
      await expect(refused).toHaveCount(0);
      await expect(camera(page)).toHaveAccessibleName(/^The camera, 1\.90 m/);
    };
    await logInAgain();
    await expect(savingDoes(page)).toContainText("Saving can put out of date: Plate");

    // Again, once nothing more is asked before "Save".
    await end(context, request);
    await save(page).click();
    await expect(refused).toContainText("Your session has ended");
    expect((await inUse(call)).takes).toBe(1);
    await logInAgain();
    await save(page).click();
    await expect(page).toHaveURL("/projects/night-signal/scenes/1");
    expect(await inUse(call)).toEqual({ across: 1.9, takes: 2 });
  });
}

test("a staging without the script's shots put in place elsewhere doesn't lead away from what's moved here", async ({ page, request }) => {
  const call = await stagedScene(request);
  await openCameras(page);
  await camera(page).focus();
  await page.keyboard.press("ArrowRight");
  await expect(savingDoes(page)).toContainText("Saving can put out of date: Plate");
  // As one from before the script was written again has it, once that's put back in use.
  const SCRIPT = "/projects/night-signal/scenes/1/script";
  const script = await call("GET", SCRIPT);
  await call("PUT", SCRIPT, { data: { ...script, shots: [{ ...script.shots[0], id: "shot_09" }] } });
  const staged = await call("GET", STAGING);
  await call("PUT", STAGING, { data: { ...staged, shots: { shot_09: staged.shots.shot_01 } } });
  await call("PUT", SCRIPT, { data: script });
  await save(page).click();
  await expect(page.getByRole("alert").filter({ hasText: "Nothing was saved: the scene is staged as take 2 now" })).toBeVisible();
  await expect(newerStaging(page)).toBeVisible();
  await expect(camera(page)).toHaveAccessibleName(/^The camera, 1\.90 m/);
  await save(page).click();
  await expect(page).toHaveURL("/projects/night-signal/scenes/1");
  expect(await inUse(call)).toEqual({ across: 1.9, takes: 3 });
});

test("cameras moved stay when the place's set is turned off elsewhere and a job moves on, and are saved once it's on again", async ({
  page,
  request,
}) => {
  const call = await stagedScene(request);
  await call("POST", "/projects/night-signal/scenes/1/jobs", { data: { action: "redo", step: "music" } });
  await openCameras(page);
  await camera(page).focus();
  await page.keyboard.press("ArrowRight");
  await expect(savingDoes(page)).toContainText("Saving can put out of date: Plate");
  const needed = (needed: boolean) => call("PUT", "/projects/night-signal/assets/location/lighthouse/settings?step=set", { data: { needed } });
  await needed(false);
  await moveJobs(request, "finish");
  const gone = page.getByTestId("gone");
  await expect(gone).toContainText("The scene isn't staged as it was any more, so this can't be saved now");
  await expect(camera(page)).toHaveAccessibleName(/^The camera, 1\.90 m/);
  await expect(save(page)).toBeDisabled();
  await needed(true);
  await page.evaluate(() => window.dispatchEvent(new Event("focus")));
  await expect(gone).toHaveCount(0);
  await save(page).click();
  await expect(page).toHaveURL("/projects/night-signal/scenes/1");
  expect(await inUse(call)).toEqual({ across: 1.9, takes: 2 });
});

test("cameras moved while the script is written again stay once it has other shots", async ({ page, request }) => {
  const call = await stagedScene(request);
  await call("POST", "/projects/night-signal/scenes/1/jobs", { data: { action: "redo", step: "script" } });
  await moveJobs(request, "start");
  await openCameras(page);
  await camera(page).focus();
  await page.keyboard.press("ArrowRight");
  await expect(page.getByText("wait until what's being written is done to save")).toBeVisible();
  await moveJobs(request, "finish");
  await expect(page.getByTestId("gone")).toContainText("another script is");
  await expect(camera(page)).toHaveAccessibleName(/^The camera, 1\.90 m/);
  await expect(save(page)).toBeDisabled();
});

/** The scene of atTwoPlaces staged at both, with a third shot, at the harbour too, and a job that's to end later. */
async function stagedAtBoth(request: APIRequestContext) {
  const { call, harbour } = await atTwoPlaces(request);
  const script = await call("GET", "/projects/night-signal/scenes/1/script");
  // A shot without an ID is a new one.
  const third = { ...script.shots[1], id: null, visual: "Nets drying" };
  await call("PUT", "/projects/night-signal/scenes/1/script", { data: { ...script, shots: [...script.shots, third] } });
  const needed = (needed: boolean) =>
    call("PUT", `/projects/night-signal/scenes/1/slots/staging/settings?location=${harbour}`, { data: { needed } });
  await needed(true);
  await call("POST", "/projects/night-signal/scenes/1/jobs", { data: { action: "run_all" } });
  await moveJobs(request, "finish");
  await call("POST", "/projects/night-signal/scenes/1/jobs", { data: { action: "redo", step: "music" } });
  const at = (place: string) => call("GET", `/projects/night-signal/scenes/1/staging?location=${place}`);
  return { call, harbour, needed, at };
}
const shotsShown = (page: Page) => page.getByRole("group", { name: "Shots" }).getByRole("button");

test("the cameras' page is at one place, which it names: the shot's, or without one the first", async ({ page, request }) => {
  await stagedAtBoth(request);
  await openScene(page);
  await page.goto(CAMERAS);
  await expect(page.getByText("Scene 01 · Lighthouse")).toBeVisible();
  await expect(shotsShown(page)).toHaveText(["Shot 1"]);
  await page.goto(`${CAMERAS}?shot=shot_02`);
  await expect(page.getByText("Scene 01 · Harbour")).toBeVisible();
  await expect(shotsShown(page)).toHaveText(["Shot 2", "Shot 3"]);
});

test("cameras moved at one place stay when it's turned off elsewhere and a job moves on, and are saved once it's on again", async ({
  page,
  request,
}) => {
  const { harbour, needed, at } = await stagedAtBoth(request);
  const lighthouse = await at("lighthouse");
  await openCameras(page, "shot_02");
  await camera(page).focus();
  await page.keyboard.press("Shift+ArrowUp");
  await expect(savingDoes(page)).toContainText("Plate, Keyframe, Video");
  const moved = await camera(page).getAttribute("aria-label");
  await needed(false);
  await moveJobs(request, "finish");

  // Not the lighthouse's, which the page would show if it were opened now.
  await expect(page.getByTestId("gone")).toContainText("Harbour's staging is turned off in it");
  await expect(page.getByText("Scene 01 · Harbour")).toBeVisible();
  await expect(camera(page)).toHaveAccessibleName(moved!);
  await expect(save(page)).toBeDisabled();

  await needed(true);
  await page.evaluate(() => window.dispatchEvent(new Event("focus")));
  await expect(page.getByTestId("gone")).toHaveCount(0);
  await expect(newerStaging(page)).toHaveCount(0);
  await save(page).click();
  await expect(page).toHaveURL("/projects/night-signal/scenes/1");
  expect((await at(harbour)).shots.shot_02.camera.position[1]).toBeCloseTo(1, 5);
  expect(await at("lighthouse")).toEqual(lighthouse);
});

test("cameras moved stay, and are saved, when the shot the page was opened at is at another place by now", async ({ page, request }) => {
  const { call, harbour, at } = await stagedAtBoth(request);
  const [lighthouse, before] = [await at("lighthouse"), await at(harbour)];
  await openCameras(page, "shot_02");
  await shotsShown(page).last().click();
  await camera(page).focus();
  await page.keyboard.press("Shift+ArrowUp");
  await expect(savingDoes(page)).toContainText("Plate, Keyframe, Video");
  const moved = await camera(page).getAttribute("aria-label");
  const script = await call("GET", "/projects/night-signal/scenes/1/script");
  script.shots[1].location = "lighthouse";
  await call("PUT", "/projects/night-signal/scenes/1/script", { data: script });
  await moveJobs(request, "finish");

  await expect.poll(async () => (await apiState(request)).jobs.at(-1).status).toBe("succeeded");
  // Once the page has heard of it, and asked whether the staging is still there.
  await page.waitForTimeout(3000);
  await expect(page.getByText("Scene 01 · Harbour")).toBeVisible();
  await expect(camera(page)).toHaveAccessibleName(moved!);
  await expect(page.getByTestId("gone")).toHaveCount(0);
  await expect(newerStaging(page)).toHaveCount(0);
  await save(page).click();
  await expect(page).toHaveURL("/projects/night-signal/scenes/1");
  const third = script.shots[2].id;
  expect((await at(harbour)).shots[third].camera.position[1]).toBeCloseTo(before.shots[third].camera.position[1] + 0.5, 5);
  expect(await at("lighthouse")).toEqual(lighthouse);
});

test("nothing is moved while cameras are saved", async ({ page, request }) => {
  const call = await stagedScene(request);
  await openCameras(page);
  await camera(page).focus();
  await page.keyboard.press("ArrowRight");
  await expect(savingDoes(page)).toContainText("Saving can put out of date: Plate");
  let answer = () => {};
  const held = new Promise<void>((resolve) => (answer = resolve));
  await page.route("**/scenes/1/staging?*", async (route) => {
    if (route.request().method() === "POST") await held;
    await route.fallback();
  });
  await save(page).click();
  await expect(page.getByRole("button", { name: "Saving…" })).toBeVisible();
  await page.keyboard.press("ControlOrMeta+z");
  await camera(page).focus();
  await expect(camera(page)).not.toBeFocused();
  answer();
  await expect(page).toHaveURL("/projects/night-signal/scenes/1");
  expect(await inUse(call)).toEqual({ across: 1.9, takes: 2 });
});

test("another shot chosen while a job has the page load again keeps what's moved", async ({ page, request }) => {
  const call = await stagedScene(request);
  await call("POST", "/projects/night-signal/scenes/1/jobs", { data: { action: "redo", step: "music" } });
  await openScene(page);
  // By its link, which names no shot.
  await staging(page).getByRole("link", { name: "Move people and cameras" }).click();
  await expect(view(page)).toHaveAttribute("data-live", "true");
  await page.getByRole("button", { name: "Shot 2" }).click();
  await expect(page).toHaveURL(`${CAMERAS}?shot=shot_02`);
  await camera(page).focus();
  await page.keyboard.press("ArrowRight");
  const moved = (await camera(page).getAttribute("aria-label"))!;

  let chosen = () => {};
  const untilChosen = new Promise<void>((resolve) => (chosen = resolve));
  const loads: string[] = [];
  await page.route("**/scenes/1/staging*", async (route) => {
    if (route.request().method() === "GET") {
      loads.push(route.request().headers().rsc ? "refresh" : "whole page");
      await untilChosen;
    }
    await route.fallback();
  });
  await moveJobs(request, "finish");
  await expect.poll(() => loads).toEqual(["refresh"]);
  await page.getByRole("button", { name: "Shot 1" }).click();
  chosen();

  await expect(jobsBar(page)).toHaveCount(0);
  await expect(page).toHaveURL(`${CAMERAS}?shot=shot_01`);
  await page.getByRole("button", { name: "Shot 2" }).click();
  await expect(camera(page)).toHaveAccessibleName(moved);
  await expect(page).toHaveURL(`${CAMERAS}?shot=shot_02`);
  expect(loads).toEqual(["refresh"]);
  // The address is what the page is opened at again.
  page.on("dialog", (dialog) => void dialog.accept());
  await page.reload();
  await expect(page.getByRole("button", { name: "Shot 2" })).toHaveAttribute("aria-pressed", "true");
});

test("a newer staging whose load is stopped leaves everything as it was", async ({ page, request }) => {
  const call = await stagedScene(request);
  await openCameras(page);
  await saveElsewhere(call, 3);
  await camera(page).focus();
  await page.keyboard.press("ArrowRight");
  await expect(newerStaging(page)).toBeVisible();
  let stopped = () => {};
  const untilStopped = new Promise<void>((resolve) => (stopped = resolve));
  await page.route("**/scenes/1/staging?*", async (route) => {
    if (route.request().isNavigationRequest()) await untilStopped;
    await route.fallback().catch(() => {});
  });
  const loading = page.waitForRequest((each) => each.isNavigationRequest());
  await page.getByRole("button", { name: "Open the new staging" }).click();
  await page.getByRole("dialog", { name: "Open the new staging?" }).getByRole("button", { name: "Open it" }).click({ noWaitAfter: true });
  await loading;
  // As the browser's own button does.
  await (await page.context().newCDPSession(page)).send("Page.stopLoading");
  stopped();
  await expect(page.getByRole("button", { name: "Open the new staging" })).toBeEnabled();
  await expect(camera(page)).toHaveAccessibleName(/^The camera, 1\.90 m/);
  await save(page).click();
  await expect(page).toHaveURL("/projects/night-signal/scenes/1");
  expect(await inUse(call)).toEqual({ across: 1.9, takes: 3 });
});

test("the shot that's shown stays when the page is loaded again at another one", async ({ page, request }) => {
  const call = await stagedScene(request);
  await call("POST", "/projects/night-signal/scenes/1/jobs", { data: { action: "redo", step: "music" } });
  await openCameras(page);
  await page.getByRole("button", { name: "Shot 2" }).click();
  await expect(page).toHaveURL(`${CAMERAS}?shot=shot_02`);
  await page.getByRole("link", { name: "Cancel" }).click();
  await expect(page).toHaveURL("/projects/night-signal/scenes/1");
  // Back shows it as it opened, at the first shot, with the address of the second.
  await page.goBack();
  const first = page.getByRole("button", { name: "Shot 1" });
  await expect(first).toHaveAttribute("aria-pressed", "true");
  await camera(page).focus();
  await page.keyboard.press("ArrowRight");
  await expect(savingDoes(page)).toContainText("Saving can put out of date");
  // Loaded again, it asks again what saving does.
  const asked = page.waitForResponse((each) => each.request().method() === "POST" && each.url().includes("/staging"));
  await moveJobs(request, "finish");
  await asked;
  await expect(savingDoes(page)).toContainText("Saving can put out of date");
  await expect(first).toHaveAttribute("aria-pressed", "true");
});

for (const [what, fail, mend] of [
  ["no network", (page: Page) => page.context().setOffline(true), (page: Page) => page.context().setOffline(false)],
  [
    "Mythra starting again",
    // What a proxy before it answers.
    (page: Page) => page.route("**/night-signal**", (route) => route.fulfill({ status: 502, body: "Bad Gateway" })),
    (page: Page) => page.unroute("**/night-signal**"),
  ],
] as const) {
  test(`a save that gets no answer says so, and the cameras stay as they were moved: ${what}`, async ({ page, request }) => {
    const call = await stagedScene(request);
    await openCameras(page);
    await camera(page).focus();
    await page.keyboard.press("ArrowRight");
    await expect(savingDoes(page)).toContainText("Saving can put out of date: Plate");
    await fail(page);
    await save(page).click();
    await expect(page.getByRole("alert").filter({ hasText: "Mythra didn't answer, so this may or may not be saved." })).toBeVisible();
    await expect(camera(page)).toHaveAccessibleName(/^The camera, 1\.90 m/);
    await mend(page);
    await save(page).click();
    await expect(page).toHaveURL("/projects/night-signal/scenes/1");
    expect(await inUse(call)).toEqual({ across: 1.9, takes: 2 });
  });
}

test("Enter on a slider doesn't save", async ({ page, request }) => {
  const call = await stagedScene(request);
  await openCameras(page);
  await page.getByRole("slider", { name: "Camera height" }).focus();
  await page.keyboard.press("ArrowRight");
  await page.keyboard.press("Enter");
  // A save would be sent before this is asked.
  await expect(savingDoes(page)).toContainText("Saving can put out of date: Plate");
  await expect(page).toHaveURL(`${CAMERAS}?shot=shot_01`);
  expect((await inUse(call)).takes).toBe(1);
  await save(page).press("Enter");
  await expect(page).toHaveURL("/projects/night-signal/scenes/1");
  expect((await inUse(call)).takes).toBe(2);
});

test.describe("on a phone", () => {
  test.use({ viewport: { width: 390, height: 844 }, hasTouch: true });

  test("a finger drags a camera without scrolling the page, which fits the window", async ({ page, request }) => {
    await stagedScene(request);
    await openCameras(page);
    await camera(page).evaluate((handle) => handle.scrollIntoView({ block: "center" }));
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(390);
    for (const handle of [camera(page), lookedAt(page)]) {
      const box = (await handle.boundingBox())!;
      expect(Math.min(box.width, box.height)).toBeGreaterThanOrEqual(44);
    }

    const box = (await camera(page).boundingBox())!;
    const [x, y] = [box.x + box.width / 2, box.y + box.height / 2];
    // Nothing lies over it there: not the picture that stays at the top, nor the bar at the bottom.
    expect(await camera(page).evaluate((handle, at) => handle.contains(document.elementFromPoint(at[0], at[1])), [x, y])).toBe(true);
    const scrolled = await page.evaluate(() => window.scrollY);
    const touch = await page.context().newCDPSession(page);
    const finger = (type: "touchStart" | "touchMove" | "touchEnd", at: { x: number; y: number }[]) =>
      touch.send("Input.dispatchTouchEvent", { type, touchPoints: at });
    await finger("touchStart", [{ x, y }]);
    for (let step = 1; step <= 6; step++) await finger("touchMove", [{ x: x + step * 5, y: y - step * 15 }]);
    await finger("touchEnd", []);

    await expect(camera(page)).not.toHaveAccessibleName(/ 1\.80 m .* 0\.30 m/);
    await expect(savingDoes(page)).toContainText("Saving can put out of date: Plate");
    expect(await page.evaluate(() => window.scrollY)).toBe(scrolled);
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(390);
  });

  test("a finger scrolls the page over someone, chooses them with a tap, and then drags them", async ({ page, request }) => {
    await withMara(request);
    await openCameras(page);
    const plan = page.getByRole("group", { name: "The plan, from above" });
    // The plan's middle, where she is, clear of the picture at the top and the bar at the bottom.
    await plan.evaluate((each) => each.scrollIntoView({ block: "center" }));
    const scrolled = () => page.evaluate(() => window.scrollY);
    const touch = await page.context().newCDPSession(page);
    const drag = async (from: { x: number; y: number }, across: number, down: number) => {
      const tell = (type: "touchStart" | "touchMove" | "touchEnd", touchPoints: { x: number; y: number }[]) =>
        touch.send("Input.dispatchTouchEvent", { type, touchPoints });
      await tell("touchStart", [from]);
      for (let step = 1; step <= 6; step++) await tell("touchMove", [{ x: from.x + step * across, y: from.y + step * down }]);
      await tell("touchEnd", []);
    };
    const start = await scrolled();
    await drag(await onPlan(page, [1.2, 3]), 0, 10);
    await expect.poll(scrolled).toBeLessThan(start - 20);
    await stopped(page);
    await expect(mara(page).chip).toHaveAttribute("aria-pressed", "false");
    await expect(page.getByRole("button", { name: "Undo" })).toBeDisabled();

    // The page glides on after a swipe, and a tap meanwhile only stops it.
    let last = -1;
    await expect.poll(async () => last === (last = await scrolled()), { intervals: [150] }).toBe(true);
    await plan.evaluate((each) => each.scrollIntoView({ block: "center" }));
    const { x, y } = await onPlan(page, [1.2, 3]);
    await page.touchscreen.tap(x, y);
    await expect(mara(page).spot).toBeFocused();
    for (const handle of [mara(page).spot, mara(page).turn]) {
      const box = (await handle.boundingBox())!;
      expect(Math.min(box.width, box.height)).toBeGreaterThanOrEqual(44);
    }
    const before = await scrolled();
    await drag(await onPlan(page, [1.2, 3]), 8, -6);
    await expect(mara(page).spot).not.toHaveAccessibleName(/^Mara, 1\.20 m .* 3\.00 m/);
    expect(await scrolled()).toBe(before);
    await expect(page.getByRole("radio", { name: "In Shots 1 and 2" })).toBeVisible();
    await expect(savingDoes(page)).toContainText("Keyframe ×2");
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(390);
  });
});

test.describe("on a phone, with a full background", () => {
  test.use({ viewport: { width: 390, height: 844 }, hasTouch: true });

  test("the page fits the window, and everyone can be chosen", async ({ page, request }) => {
    await withMara(request);
    await openCameras(page);
    const wide = () => page.evaluate(() => document.documentElement.scrollWidth);
    for (let more = 1; more <= 9; more++) await add(page, "Someone in the background");
    await expect(chip(page, "extra 9")).toBeInViewport({ ratio: 0.99 });
    expect(await wide()).toBe(390);
    const row = (await page.getByRole("toolbar", { name: "What to move" }).boundingBox())!;
    expect(row.height).toBeLessThanOrEqual(56);
    await page.getByRole("button", { name: "Add", exact: true }).click();
    expect(await wide()).toBe(390);
    await page.keyboard.press("Escape");

    // One chosen on the plan is shown in the row.
    await page.getByRole("group", { name: "The plan, from above" }).evaluate((each) => each.scrollIntoView({ block: "center" }));
    const { x, y } = await onPlan(page, [1.2, 3]);
    await page.touchscreen.tap(x, y);
    await expect(mara(page).spot).toBeFocused();
    const button = (await mara(page).chip.boundingBox())!;
    expect(button.x).toBeGreaterThanOrEqual(row.x - 1);
  });
});

/** Has the browser answer as one without WebGL. */
const withoutWebGL = (page: Page) =>
  page.addInitScript(() => {
    const real = HTMLCanvasElement.prototype.getContext;
    HTMLCanvasElement.prototype.getContext = function (this: HTMLCanvasElement, kind: string, ...rest: unknown[]) {
      return kind.startsWith("webgl") ? null : Reflect.apply(real, this, [kind, ...rest]);
    } as typeof real;
  });

test("without WebGL the picture is the saved one, and a camera is moved all the same", async ({ page, request }) => {
  const call = await stagedScene(request);
  await withoutWebGL(page);
  await openScene(page);
  await page.goto(CAMERAS);
  await expect(page.getByRole("status").filter({ hasText: "so this is Shot 1 as it's saved" })).toBeVisible();
  await expect(view(page).locator("img")).toHaveAttribute("src", "/files/night-signal/scenes/1/shots/shot_01/view?v=lighthouse-1");

  await dragBy(page, camera(page), [1, 0]);
  await expect(savingDoes(page)).toContainText("Saving can put out of date: Plate");
  await save(page).click();
  await expect(page).toHaveURL("/projects/night-signal/scenes/1");
  expect((await call("GET", STAGING)).shots.shot_01.camera.position[0]).toBeGreaterThan(2.7);
});

/** How far, at most, a color on the page is from the server's, over a view's rays (server/tests/stage_scene.py). */
async function farthestFrom(page: Page, drawn: StageView): Promise<{ off: number; at: string }> {
  const { data, info } = await sharp(await view(page).screenshot()).removeAlpha().raw().toBuffer({ resolveWithObject: true });
  let farthest = { off: 0, at: "" };
  for (const ray of drawn.rays) {
    const [column, row] = [
      Math.floor(((ray.pixel[0] + 0.5) / drawn.width) * info.width),
      Math.floor(((ray.pixel[1] + 0.5) / drawn.height) * info.height),
    ];
    const start = (row * info.width + column) * 3;
    const colour = [...data.subarray(start, start + 3)];
    const off = Math.max(...colour.map((each, index) => Math.abs(each - ray.drawn[index])));
    if (off > farthest.off) farthest = { off, at: `${ray.sees} at ${ray.pixel}: ${colour}, not ${ray.drawn}` };
  }
  return farthest;
}

/** The shared scene whole: Mara in both shots, and the image its wall pictures are cut out of. */
async function sharedScene(call: Awaited<ReturnType<typeof stagedScene>>) {
  const script = await call("GET", "/projects/night-signal/scenes/1/script");
  script.shots[0].characters = ["mara"];
  await call("PUT", "/projects/night-signal/scenes/1/script", { data: script });
  // As reference_image in server/tests/stage_scene.py: redder to the right and greener downwards, so a color says the spot.
  const pixels = Buffer.alloc(256 * 256 * 3, 255);
  for (let spot = 0; spot < 256 * 256; spot++) pixels.set([spot % 256, spot >> 8], spot * 3);
  const buffer = await sharp(pixels, { raw: { width: 256, height: 256, channels: 3 } }).png().toBuffer();
  const file = { name: "gradient.png", mimeType: "image/png", buffer };
  const lighthouse = "/projects/night-signal/assets/location/lighthouse";
  await call("POST", `${lighthouse}/images`, { data: { label: "from the stairs", description: "" } });
  await call("POST", `${lighthouse}/takes`, { multipart: { file } });
  await call("POST", `${lighthouse}/takes?image=from_the_stairs`, { multipart: { file } });
}

test("the live view shows what the server draws, and is drawn again after the browser takes it away", async ({ page, request }) => {
  await sharedScene(await stagedScene(request));
  await openCameras(page);
  // Over everything else, and three times as large as the server drew it, so the middle of one of its pixels is that of
  // one here.
  await page.addStyleTag({ content: "[data-testid=shot-view] { position: fixed; inset: 0 auto auto 0; z-index: 999; width: 960px !important }" });
  await expect.poll(async () => (await view(page).boundingBox())!.width).toBe(960);
  for (const drawn of STAGE.views.filter(({ name }) => name === "shot_01" || name === "shot_02")) {
    // By its key, since the picture is over it.
    await page.getByRole("button", { name: drawn.name === "shot_01" ? "Shot 1" : "Shot 2" }).press("Enter");
    // Once the pictures on the walls are there. Another browser may round, and smooth, a little differently.
    await expect(async () => {
      const { off, at } = await farthestFrom(page, drawn);
      expect(off, at).toBeLessThanOrEqual(8);
    }).toPass({ timeout: 15_000 });
  }

  const canvas = view(page).locator("canvas");
  const context = await canvas.evaluateHandle((each) => (each as HTMLCanvasElement).getContext("webgl2")!.getExtension("WEBGL_lose_context")!);
  await context.evaluate((each) => each.loseContext());
  await expect(page.getByRole("status").filter({ hasText: "so this is Shot 2 as it's saved" })).toBeVisible();
  await expect(view(page).locator("img")).toBeVisible();
  await context.evaluate((each) => each.restoreContext());
  await expect(view(page)).toHaveAttribute("data-live", "true");
  await expect(view(page).locator("img")).toHaveCount(0);
  const last = STAGE.views.find(({ name }) => name === "shot_02")!;
  await expect(async () => {
    const { off, at } = await farthestFrom(page, last);
    expect(off, at).toBeLessThanOrEqual(8);
  }).toPass({ timeout: 15_000 });
});

// The room, looked round

const room = (page: Page) => page.getByTestId("room-view");

async function lookRound(page: Page) {
  await page.getByRole("button", { name: "Look round" }).click();
  await expect(room(page)).toHaveAttribute("data-live", "true");
  await wallsLoaded(page);
}

/** Waits for the image that the pictures on the set's walls are cut out of, and for the frame they're drawn with. */
const wallsLoaded = (page: Page) =>
  page.evaluate(async () => {
    const image = new Image();
    image.src = "/files/night-signal/assets/location/lighthouse/file?take=1";
    await image.decode();
    for (let frame = 0; frame < 2; frame++) await new Promise(requestAnimationFrame);
  });

/** The room's picture, without what's over it: its pixels, and how many of them are close to a colour. */
async function seen(page: Page) {
  const style =
    "* { visibility: hidden !important; outline: none !important } " +
    "[data-testid=room-view], [data-testid=room-view] canvas { visibility: visible !important }";
  // By whole pixels, as the browser puts it on the screen wherever the page has it.
  const { x, y, width, height } = (await room(page).boundingBox())!;
  const clip = { x: Math.round(x), y: Math.round(y), width: Math.floor(width), height: Math.floor(height) };
  const { data } = await sharp(await page.screenshot({ style, clip })).removeAlpha().raw().toBuffer({ resolveWithObject: true });
  const like = ([red, green, blue]: number[]) => {
    let count = 0;
    for (let at = 0; at < data.length; at += 3) {
      if (Math.max(Math.abs(data[at] - red), Math.abs(data[at + 1] - green), Math.abs(data[at + 2] - blue)) <= 12) count++;
    }
    return count;
  };
  return { data, like };
}

/** Waits until the room's picture is this one, or is another. */
const seesAgain = (page: Page, data: Buffer) => expect.poll(async () => (await seen(page)).data.equals(data)).toBe(true);
const seesAnother = (page: Page, data: Buffer) => expect.poll(async () => (await seen(page)).data.equals(data)).toBe(false);

test("the room is turned, with the shot's camera in it, and is seen from there when it's opened again", async ({ page, request }) => {
  await stagedScene(request);
  // Light, where the marks in the room are still the dark theme's: what's around it is black.
  await page.emulateMedia({ colorScheme: "light" });
  await openCameras(page, "shot_02");
  await lookRound(page);
  await expect(page.getByRole("group", { name: "The plan, from above" })).toHaveCount(0);
  const picture = page.getByRole("img", { name: "The room from outside, with Shot 2's camera" });
  await expect(picture).toBeVisible();
  // The camera's marks, and Mara.
  await expect.poll(async () => (await seen(page)).like([245, 181, 68])).toBeGreaterThan(100);
  const first = await seen(page);
  let blue = 0;
  for (let at = 0; at < first.data.length; at += 3) if (first.data[at + 2] > 100 && first.data[at + 2] > 2 * first.data[at + 1]) blue++;
  expect(blue).toBeGreaterThan(100);

  await picture.focus();
  for (const key of ["ArrowLeft", "ArrowLeft", "ArrowDown", "+"]) await page.keyboard.press(key);
  await seesAnother(page, first.data);
  const left = await seen(page);
  await page.getByRole("button", { name: "From above" }).click();
  await expect(room(page)).toHaveCount(0);
  await expect(camera(page)).toBeVisible();
  await lookRound(page);
  await seesAgain(page, left.data);
  await page.getByRole("button", { name: "Start view" }).click();
  await seesAgain(page, first.data);

  // Only looked at: there's nothing to take back, or to save.
  await expect(page.getByRole("button", { name: "Undo" })).toBeDisabled();
  await expect(save(page)).toBeDisabled();
  expect(await asksBeforeLeaving(page)).toBe(false);
});

test("the camera in the room follows its sliders, and Undo", async ({ page, request }) => {
  await stagedScene(request);
  await openCameras(page);
  await lookRound(page);
  await expect.poll(async () => (await seen(page)).like([245, 181, 68])).toBeGreaterThan(100);
  const { data } = await seen(page);
  await page.getByRole("slider", { name: "Camera height" }).fill("2.6");
  await seesAnother(page, data);
  await page.getByRole("button", { name: "Undo" }).click();
  await seesAgain(page, data);
});

test("the wheel over the room scrolls the page until the room is pressed", async ({ page, request }) => {
  await stagedScene(request);
  await page.setViewportSize({ width: 1280, height: 500 });
  await openCameras(page);
  await lookRound(page);
  const scrolled = () => page.evaluate(() => window.scrollY);
  // Far enough down for the whole room to be in the window, where it stays.
  await page.evaluate(() => window.scrollTo(0, 250));
  const { data } = await seen(page);
  const before = await scrolled();
  await room(page).hover();
  await page.mouse.wheel(0, 120);
  await expect.poll(scrolled).toBeGreaterThan(before);
  await seesAgain(page, data);

  await room(page).locator("canvas").click();
  const pressed = await scrolled();
  await page.mouse.wheel(0, 240);
  await seesAnother(page, data);
  expect(await scrolled()).toBe(pressed);

  // Once the mouse has been elsewhere, it's the page's again.
  await page.getByRole("button", { name: "From above" }).hover();
  await room(page).hover();
  await page.mouse.wheel(0, -120);
  await expect.poll(scrolled).toBeLessThan(pressed);
});

test("the room's drawing is let go of each time it's left", async ({ page, request }) => {
  await stagedScene(request);
  await openCameras(page);
  // A browser keeps only so many (Chromium 16), and takes the oldest away for another: what the camera sees.
  for (let time = 0; time < 20; time++) {
    await lookRound(page);
    await page.getByRole("button", { name: "From above" }).click();
  }
  await expect(view(page)).toHaveAttribute("data-live", "true");
  await lookRound(page);
});

test.describe("on a phone, in the room", () => {
  test.use({ viewport: { width: 390, height: 844 }, hasTouch: true });

  test("a finger sideways turns the room, and one up or down scrolls the page", async ({ page, request }) => {
    const problems: string[] = [];
    page.on("pageerror", (problem) => problems.push(problem.message));
    await stagedScene(request);
    await openCameras(page);
    await lookRound(page);
    await room(page).evaluate((each) => each.scrollIntoView({ block: "center" }));
    expect((await room(page).boundingBox())!.width).toBeGreaterThan(340);
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(390);
    const { data } = await seen(page);
    const touch = await page.context().newCDPSession(page);
    const finger = async (x: number, y: number, [across, down]: [number, number]) => {
      const tell = (type: "touchStart" | "touchMove" | "touchEnd", touchPoints: { x: number; y: number }[]) =>
        touch.send("Input.dispatchTouchEvent", { type, touchPoints });
      await tell("touchStart", [{ x, y }]);
      for (let step = 1; step <= 8; step++) await tell("touchMove", [{ x: x + step * across, y: y + step * down }]);
      await tell("touchEnd", []);
    };
    const box = (await room(page).boundingBox())!;
    const [x, y] = [box.x + box.width / 2, box.y + box.height * 0.7];
    const scrolled = () => page.evaluate(() => window.scrollY);

    const before = await scrolled();
    await finger(x, y, [0, -8]);
    await expect.poll(scrolled).toBeGreaterThan(before + 30);
    await stopped(page);
    await seesAgain(page, data);

    const after = await scrolled();
    await finger(x, (await room(page).boundingBox())!.y + box.height * 0.7, [10, 0]);
    await seesAnother(page, data);
    expect(await scrolled()).toBe(after);
    expect(problems).toEqual([]);
  });
});

test("without WebGL the room says so, and the plan is still there", async ({ page, request }) => {
  await stagedScene(request);
  await withoutWebGL(page);
  await openScene(page);
  await page.goto(CAMERAS);
  await page.getByRole("button", { name: "Look round" }).click();
  await expect(room(page).getByRole("status")).toHaveText(
    "The room can't be drawn in 3D in this browser. From above has everything there is to move.",
  );
  await expect(page.getByRole("button", { name: "Start view" })).toHaveCount(0);
  await page.getByRole("button", { name: "From above" }).click();
  await expect(camera(page)).toBeVisible();
});

// A set on the project's page, and in its panel

const PROJECT = "/projects/night-signal";
const lighthouse = (page: Page) => page.getByRole("region", { name: "References" }).getByRole("listitem").filter({ hasText: "Lighthouse" });
const setLink = (page: Page) => lighthouse(page).getByRole("link", { name: /^Set/ });

async function openProject(page: Page) {
  await openScene(page);
  await page.goto(PROJECT);
}

test("a place's set is made from the project's page, before any scene is staged there, and compared with its image", async ({
  page,
  request,
}) => {
  const call = await project(request);
  await openProject(page);
  await expect(lighthouse(page)).toBeVisible();
  await expect(setLink(page)).toHaveCount(0);

  await call("PUT", `${PROJECT}/workflow`, { data: { workflow: "film", choices: { staging: "three_d" } } });
  await page.reload();
  await expect(page.getByRole("region", { name: "References" })).toContainText("A place's set is a simple 3D model of it");
  await setLink(page).click();
  await expect(page).toHaveURL(`${PROJECT}?output=set/location/lighthouse`);
  await expect(drawer(page).getByRole("heading", { name: "Lighthouse · Set" })).toBeVisible();
  await expect(drawer(page)).toContainText("It waits for reference images");
  await expect(drawer(page).getByRole("button", { name: "Make it" })).toBeDisabled();

  await call("POST", `${PROJECT}/assets/location/lighthouse/jobs`);
  await moveJobs(request, "finish");
  await page.reload();
  await drawer(page).getByRole("button", { name: "Make it" }).click();
  await expect.poll(async () => (await apiState(request)).jobs.at(-1)).toMatchObject({
    kind: "generate_asset", step: "set", asset_kind: "location", asset_id: "lighthouse",
  });
  await moveJobs(request, "finish");

  const pictures = drawer(page).getByRole("list", { name: "Pictures of it" });
  await expect(pictures.getByRole("listitem")).toHaveText(["From above", "Main imageThe set from there"]);
  await expect(pictures.locator("img").last()).toHaveAttribute(
    "src", "/files/night-signal/locations/lighthouse/set/view?image=main&size=640&v=1-1-1",
  );
  await pictures.getByRole("link", { name: "Main image" }).click();
  await expect(page).toHaveURL(`${PROJECT}?output=reference_image/location/lighthouse`);
  await drawer(page).getByRole("button", { name: "Close" }).click();
  await expect(setLink(page).locator("img")).toHaveAttribute("src", "/files/night-signal/locations/lighthouse/set/view?size=320&v=1");
});

test("a set that's turned off stays on the project's page, where it's turned on again", async ({ page, request }) => {
  await stagedScene(request);
  await openProject(page);
  await setLink(page).click();
  const needed = drawer(page).getByRole("checkbox", { name: "Needs a set" });
  await expect(needed).toBeChecked();
  await expect(drawer(page)).toContainText("Turn it off for a place that isn't worth one, such as a plain sky");
  await needed.uncheck();
  await expect(drawer(page)).toContainText("Lighthouse needs no set: its shots are drawn as without staging");
  await expect(drawer(page)).toContainText("Turned off for this place.");
  await expect(drawer(page)).toContainText("Its pictures are drawn of the take in use, and while it's turned off there's none.");
  await expect(drawer(page).getByRole("button", { name: "Look round" })).toHaveCount(0);

  // The scene isn't staged now, so nothing there leads to the set.
  await page.goto(`${PROJECT}/scenes/1`);
  await expect(page.getByRole("link", { name: "Lighthouse", exact: false }).first()).toBeVisible();
  await expect(page.getByRole("link", { name: /Lighthouse · Set/ })).toHaveCount(0);
  await page.goto(PROJECT);
  await expect(setLink(page)).toContainText("Not needed");
  await expect(setLink(page).locator("img")).toHaveCount(0);
  await setLink(page).click();
  await needed.check();
  await expect(drawer(page).getByRole("list", { name: "Pictures of it" })).toBeVisible();
  await drawer(page).getByRole("button", { name: "Close" }).click();
  await expect(setLink(page).locator("img")).toBeVisible();
  await page.goto(`${PROJECT}/scenes/1`);
  await expect(page.getByRole("link", { name: /Lighthouse · Set/ })).toBeVisible();
});

test("a set is looked round in its panel, on the same canvas while something being made refreshes the page", async ({ page, request }) => {
  const call = await stagedScene(request);
  await call("POST", `${PROJECT}/assets/character/mara/jobs`);
  await openScene(page);
  await page.goto(`${PROJECT}?output=set/location/lighthouse`);
  await lookRound(page);
  const picture = drawer(page).getByRole("img", { name: "The set from outside" });
  await expect(picture).toBeVisible();
  await room(page).evaluate((each) => each.scrollIntoView({ block: "center" }));
  // What's in it, and no camera.
  const { data, like } = await seen(page);
  expect(new Set(data).size).toBeGreaterThan(20);
  expect(like([245, 181, 68])).toBe(0);
  const canvas = (await room(page).locator("canvas").elementHandle())!;
  await picture.focus();
  await page.keyboard.press("ArrowLeft");
  await seesAnother(page, data);
  const turned = await seen(page);

  const portrait = page.locator('a[href="?output=reference_image/character/mara"]');
  await moveJobs(request, "start");
  await expect(portrait).toContainText("Making");
  await moveJobs(request, "finish");
  await expect(portrait).toContainText("Done");
  await expect(jobsBar(page)).toBeHidden();
  expect(await canvas.evaluate((each) => each.isConnected && document.querySelectorAll("canvas").length)).toBe(1);
  await seesAgain(page, turned.data);

  // Put away, its drawing is let go of; opened again, it's seen from where it was left.
  await drawer(page).getByRole("button", { name: "Look round" }).click();
  await expect(room(page)).toHaveCount(0);
  await lookRound(page);
  await seesAgain(page, turned.data);
});

test("a set's panel without WebGL says the room can't be drawn", async ({ page, request }) => {
  await stagedScene(request);
  await withoutWebGL(page);
  await openScene(page);
  await page.goto(`${PROJECT}?output=set/location/lighthouse`);
  await drawer(page).getByRole("button", { name: "Look round" }).click();
  await expect(room(page).getByRole("status")).toHaveText("The room can't be drawn in 3D in this browser.");
});

test("a staging that no longer fits the scene says why above Save, before and after it's pressed", async ({ page, request }) => {
  const call = await stagedScene(request);
  const script = await call("GET", "/projects/night-signal/scenes/1/script");
  script.shots.push({ ...script.shots[0], id: "", visual: "The stairs, empty" });
  await call("PUT", "/projects/night-signal/scenes/1/script", { data: script });
  await openCameras(page);
  await expect(page.getByRole("group", { name: "Shots" }).getByRole("button")).toHaveCount(2);
  await camera(page).focus();
  await page.keyboard.press("ArrowRight");
  const refused = page.locator("footer").getByRole("alert");
  await expect(refused).toHaveText("Shot 3 has no camera.");
  await expect(savingDoes(page)).toHaveCount(0);
  await save(page).click();
  await expect(save(page)).toBeEnabled();
  await expect(refused).toContainText("Shot 3 has no camera");
  await expect(page).toHaveURL(`${CAMERAS}?shot=shot_01`);
});

test("a plate's panel leads to its shot's camera", async ({ page, request }) => {
  await stagedScene(request);
  await openScene(page);
  await page.goto("/projects/night-signal/scenes/1?output=plate/shot_02");
  await drawer(page).getByRole("link", { name: "Move its camera" }).click();
  await expect(page).toHaveURL(`${CAMERAS}?shot=shot_02`);
  await expect(page.getByRole("button", { name: "Shot 2" })).toHaveAttribute("aria-pressed", "true");
});

test("a scene that isn't staged has no cameras to move", async ({ page, request }) => {
  const call = await project(request, { scripted: true });
  await openScene(page);
  expect((await page.goto(CAMERAS))!.status()).toBe(404);
  await call("PUT", "/projects/night-signal/workflow", { data: { workflow: "film", choices: { staging: "three_d" } } });
  await page.goto(CAMERAS);
  await expect(page).toHaveURL("/projects/night-signal/scenes/1");
});
