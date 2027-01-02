import { expect, test, type APIRequestContext, type Page } from "@playwright/test";

import {
  agreeToMake,
  ALICE_PASSWORD,
  apiState,
  asAlice,
  asksBeforeLeaving,
  endSession,
  formError,
  jobsBar,
  leaveAndComeBack,
  logIn,
  makeQuestion,
  makeReferences,
  moveJobs,
  openScene,
  produceScene,
  project,
  questionGone,
  resetApi,
} from "./helpers";
import { API_URL } from "./servers";

test.beforeEach(async ({ request }) => {
  await resetApi(request);
});

// The header row, then a row per shot, leaving out the rows between shots that say how each follows the one before.
const shots = (page: Page) =>
  page.getByRole("table").getByRole("row").filter({ hasNot: page.getByLabel(/^Transition into/) });

// What the jobs bar says of a job that failed: the job in the bar's own words, then how it ended.
const failedLine = (page: Page) => jobsBar(page).getByRole("alert").getByRole("paragraph");

test("a project's page adds a scene from its direction and opens it", async ({ page, request }) => {
  await project(request);
  await logIn(page, "alice", ALICE_PASSWORD);
  await page.getByRole("link", { name: /Night Signal/ }).click();
  await expect(page.getByRole("heading", { name: "Night Signal", level: 1 })).toBeVisible();
  // Mara and the lighthouse, without images yet.
  await expect(page.getByRole("link", { name: /Main/ })).toHaveCount(2);

  await page.getByLabel(/What happens in this scene/).fill("Mara climbs the tower in the storm");
  await page.getByRole("button", { name: "New scene" }).click();
  await expect(page).toHaveURL("/projects/night-signal/scenes/1");
  await expect(page.getByRole("heading", { name: "Mara climbs the tower in the storm", level: 1 })).toBeVisible();
  await expect(page.getByText(/The shots come from the script/)).toBeVisible();

  await page.getByRole("link", { name: "← Night Signal" }).click();
  const card = page.getByRole("link", { name: /Scene 01/ });
  await expect(card).toContainText("Mara climbs the tower in the storm");
  await expect(card).toContainText("No script yet");
});

test("a project's page says which of its steps' models can't run here any more, until they can", async ({ page, request }) => {
  const call = await project(request);
  // As chosen while they ran: a provider's model, whose key was removed since; one whose platform has no client any
  // more; and one its client only dropped, which still runs.
  await call("PUT", "/projects/night-signal/models/video", { data: { platform: "keyed", model_id: "keyed-video" } });
  await call("PUT", "/projects/night-signal/models/music", { data: { platform: "closed", model_id: "closed-music" } });
  await call("PUT", "/projects/night-signal/models/voice", { data: { platform: "gone", model_id: "old-voice" } });
  await logIn(page, "alice", ALICE_PASSWORD);
  await expect(page).toHaveURL("/");
  await page.goto("/projects/night-signal");

  const notice = page.getByRole("complementary", { name: "Models that can't run here" });
  await expect(notice).toContainText("This film uses models that can't run here, so the steps that use them would fail:");
  await expect(notice.getByRole("listitem")).toHaveText([
    "Video: keyed-video (keyed). Keyed's API key isn't set. Add it in Settings to use its models.",
    "Music: closed-music (closed). No client runs closed/closed-music any more.",
  ]);
  await expect(notice).not.toContainText("old-voice");

  // Its links lead to where each is put right: the key on the settings page, another model in the film's form.
  await notice.getByRole("link", { name: "Settings" }).click();
  await expect(page).toHaveURL("/settings#api-keys");
  await expect(page.locator("#api-keys").getByRole("heading", { name: "API keys" })).toBeVisible();
  await page.goBack();
  await notice.getByRole("link", { name: "Choose another model" }).click();
  await expect(page).toHaveURL("/projects/night-signal/edit#models");
  await expect(page.locator("#models").getByRole("heading", { name: "Models" })).toBeVisible();

  await call("PUT", "/settings/keys/keyed", { data: { key: "good-key-1234" } });
  await page.goto("/projects/night-signal");
  await expect(notice).toContainText("This film uses a model that can't run here, so the steps that use it would fail:");
  await expect(notice.getByRole("listitem")).toHaveText([
    "Music: closed-music (closed). No client runs closed/closed-music any more.",
  ]);
  // No key would help the one that's left.
  await expect(notice.getByRole("link", { name: "Settings" })).toHaveCount(0);

  await call("PUT", "/projects/night-signal/models/music", { data: { platform: "fake", model_id: "fake-music" } });
  await page.reload();
  await expect(page.getByRole("heading", { name: "Night Signal", level: 1 })).toBeVisible();
  await expect(notice).toHaveCount(0);
});

test("a scene's length is set with its direction and shown against its plan", async ({ page, request }) => {
  await project(request);
  await logIn(page, "alice", ALICE_PASSWORD);
  await expect(page).toHaveURL("/");
  await page.goto("/projects/night-signal");
  await page.getByLabel(/About how long, in seconds/).fill("20");
  await page.getByRole("button", { name: "New scene" }).click();
  await expect(page).toHaveURL("/projects/night-signal/scenes/1");
  await expect(page.getByText("Aims for about 20 s")).toBeVisible();

  // The fake script's two shots plan no seconds, so each gets the shortest clip, 4 s: far short of 20.
  await page.getByRole("button", { name: "Write script" }).click();
  // The click returns before the page queues the job, so it's only moved on once the page shows it.
  await expect(jobsBar(page)).toContainText("Script · Scene 1");
  await moveJobs(request, "finish");
  await page.reload();
  await expect(page.getByText(/Runs 8 s as planned, aiming for about 20 s — edit the script's shot lengths/)).toBeVisible();

  await page.getByRole("button", { name: "Give it a direction" }).click();
  await page.getByLabel(/About how long, in seconds/).fill("9");
  await page.getByRole("button", { name: "Save direction" }).click();
  await expect(page.getByText("Runs 8 s as planned, aiming for about 9 s", { exact: true })).toBeVisible();
  await expect(page.getByRole("link", { name: /Out of date/ })).toBeVisible();

  await page.getByRole("button", { name: "Give it a direction" }).click();
  await page.getByLabel(/About how long, in seconds/).fill("soon");
  await page.getByRole("button", { name: "Save direction" }).click();
  await expect(page.getByRole("alert").filter({ hasText: "Give the length as a whole number of seconds" })).toBeVisible();
  await page.getByRole("button", { name: "Cancel" }).click();

  // Writing it again asks the length first, starting from the scene's.
  await page.getByRole("button", { name: "Write it again" }).click();
  const dialog = page.getByRole("dialog", { name: "Write the script again?" });
  await expect(dialog.getByLabel(/About how long should the scene run/)).toHaveValue("9");
  await dialog.getByLabel(/About how long should the scene run/).fill("12");
  await dialog.getByRole("button", { name: "Write it" }).click();
  await expect(jobsBar(page)).toContainText("Script · Scene 1");
  await expect(page.getByText(/Runs 8 s as planned, aiming for about 12 s/)).toBeVisible();
});

test("writing the script shows the job, then a row per shot", async ({ page, request }) => {
  await project(request);
  const call = await asAlice(request);
  await call("POST", "/projects/night-signal/scenes", { data: {} });
  await openScene(page);
  await expect(page.getByRole("heading", { name: "The story goes on from the scenes before.", level: 1 })).toBeVisible();

  // A run would write it, and may go on to the videos of shots nobody has seen yet, so it can leave those for later.
  await page.getByRole("button", { name: "Run scene" }).click();
  const dialog = page.getByRole("dialog", { name: "Run scene 1?" });
  await expect(dialog.getByRole("radio", { name: /^Everything but the videos/ })).toBeChecked();
  await expect(dialog).toContainText("Then preview the scene: it plays without its videos");
  // Its shots aren't written yet, so neither price has them, and what they add is what tells the two apart.
  await expect(dialog.getByRole("radio", { name: "Everything about $0.20, plus its shots with their videos" })).toBeVisible();
  await dialog.getByRole("button", { name: "Not now" }).click();

  await page.getByRole("button", { name: "Write script" }).click();
  await expect(jobsBar(page)).toContainText("Script · Scene 1 · waiting for a worker to start it");
  await moveJobs(request, "start");
  await expect(jobsBar(page)).toContainText("Script · Scene 1");
  await expect(page.getByRole("button", { name: "Writing…" })).toBeDisabled();
  await moveJobs(request, "finish");

  await expect(jobsBar(page)).toBeHidden();
  await expect(page.getByText("The story goes on.")).toBeVisible();
  // A header row and two shots: the narration has no lip sync, Mara's line has.
  await expect(shots(page)).toHaveCount(3);
  await expect(shots(page).nth(1)).toContainText("Nobody had lit the lamp in years.");
  await expect(shots(page).nth(2)).toContainText("Mara “Who's there?”");
  // What isn't needed says why from the start, and opens nothing.
  const lipsync = shots(page).nth(1).getByLabel("Lip sync: Not needed");
  await expect(lipsync).toContainText("Only dialogue shots need lip sync");
  await expect(shots(page).nth(1).getByRole("link", { name: /^Lip sync/ })).toHaveCount(0);
  await expect(shots(page).nth(2).getByRole("link", { name: "Lip sync: Waiting" })).toBeVisible();
  await page.goto("/projects/night-signal/scenes/1?output=lipsync/shot_01");
  await expect(shots(page)).toHaveCount(3);
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await expect(shots(page).nth(1).getByRole("link", { name: "Voice: Not made yet" })).toBeVisible();
  await expect(shots(page).nth(1).getByRole("link", { name: "Video: Waiting" })).toBeVisible();
});

test("a badge says where an output stands in the API's words", async ({ page, request }) => {
  // The API says what each state is called: other words here than its own, which the page must follow.
  await resetApi(request, {
    rules: {
      states: [
        { name: "pending", label: "To do" },
        { name: "done", label: "Made" },
        { name: "skipped", label: "Left out" },
        { name: "failed", label: "Failed" },
        { name: "stale", label: "Out of date" },
      ],
    },
  });
  await project(request, { scripted: true });
  await openScene(page);

  // A badge's word, and the name of a cell's link, which says the same.
  await expect(page.getByRole("region", { name: "Script" }).getByRole("link", { name: /^Made/ })).toBeVisible();
  await expect(shots(page).nth(1).getByRole("link", { name: "Voice: To do" })).toBeVisible();
  await expect(shots(page).nth(1).getByLabel("Lip sync: Left out")).toContainText("Only dialogue shots need lip sync");
  // What the page works out itself keeps the page's word: the video waits for what it's made from.
  await expect(shots(page).nth(1).getByRole("link", { name: "Video: Waiting" })).toBeVisible();
});

test("running the scene says what it will make, and its shots wait for the reference images made beside it", async ({ page, request }) => {
  await project(request, { scripted: true });
  await openScene(page);

  await page.getByRole("button", { name: "Run scene" }).click();
  const dialog = page.getByRole("dialog", { name: "Run scene 1?" });
  // No reference images, nor what's drawn with them: a run doesn't make them.
  await expect(dialog.getByRole("list").first().getByRole("listitem")).toHaveText([
    "Voice2about $0.02",
    "Sound effects1about $0.02",
    "Music1about $0.10",
  ]);
  await expect(dialog).toContainText("That's about $0.14, at one take of each.");
  await expect(dialog.getByRole("list").nth(1).getByRole("listitem")).toHaveText(["Shot 1 Lighthouse", "Shot 2 Lighthouse and Mara"]);
  await expect(dialog).toContainText("If you make those while it runs, it goes on to these shots without waiting for you to check them, but not to their videos:");
  // It lists no videos, so there's nothing to choose, and it's told to make none: the images could be made while it
  // runs, and it would go on to them.
  await expect(dialog.getByRole("radio")).toHaveCount(0);
  await dialog.getByRole("button", { name: "Run" }).click();
  await expect(jobsBar(page)).toContainText("Everything but the videos in Scene 1");
  expect((await apiState(request)).jobs.at(-1)).toMatchObject({ without: expect.arrayContaining(["video"]) });
  await moveJobs(request, "finish");

  await expect(jobsBar(page)).toBeHidden();
  // What's left waits for the images, which each shot names.
  await expect(page.getByRole("button", { name: "Run scene" })).toHaveAttribute(
    "title", "What's left waits for reference images, or for you. Subtitles: made with the videos, or with ▶",
  );
  await expect(page.getByRole("button", { name: "Run scene" })).toBeDisabled();
  await expect(shots(page).nth(2)).toContainText("Waits for reference images: Lighthouse, Mara");
  await expect(shots(page).nth(2).getByRole("link", { name: "Keyframe: Waiting" })).toBeVisible();
  await expect(shots(page).nth(1).getByRole("link", { name: "Voice: Done, take 1" })).toBeVisible();

  await page.getByRole("button", { name: "Make the reference images" }).click();
  await agreeToMake(page, "the reference images");
  await expect(page.getByRole("button", { name: "Making the reference images…" })).toBeDisabled();
  const queued = (await apiState(request)).jobs.slice(-2);
  expect(queued.map((job: { kind: string; asset_id: string }) => [job.kind, job.asset_id])).toEqual([
    ["generate_asset", "lighthouse"],
    ["generate_asset", "mara"],
  ]);
  await moveJobs(request, "finish");
  await moveJobs(request, "finish");
  await expect(jobsBar(page)).toBeHidden();
  await expect(page.getByRole("button", { name: /reference images/ })).toHaveCount(0);

  await page.getByRole("button", { name: "Run scene" }).click();
  await dialog.getByRole("radio", { name: "Everything about $1.98", exact: true }).check();
  await expect(dialog.getByRole("list").first().getByRole("listitem")).toHaveText([
    "Keyframe2about $0.08",
    "Video2about $1.60",
    "Lip sync1about $0.30",
    "Subtitles1",
    "Scene1",
  ]);
  await dialog.getByRole("button", { name: "Not now" }).click();
  // Once the videos are what's left, there's nothing to choose, and it can be previewed as it is.
  await page.getByRole("button", { name: "Make keyframe" }).click();
  await agreeToMake(page, "keyframe");
  await expect(jobsBar(page)).toContainText("Keyframe ×2 · Scene 1");
  await moveJobs(request, "finish");
  await expect(jobsBar(page)).toBeHidden();
  await expect(shots(page).nth(2).getByRole("link", { name: "Keyframe: Done, take 1" })).toBeVisible();
  await page.getByRole("button", { name: "Run scene" }).click();
  await expect(dialog).toContainText("To check the timing before paying for the videos, preview the scene first");
  await expect(dialog.getByRole("radio")).toHaveCount(0);
  await dialog.getByRole("button", { name: "Run" }).click();
  await expect(jobsBar(page)).toContainText("Everything in Scene 1");
  await moveJobs(request, "finish");

  await expect(jobsBar(page)).toBeHidden();
  await expect(page.getByRole("button", { name: "All done" })).toBeDisabled();
  // Mara's lip sync too: it finds her by her reference image, so nothing waits for her face to be marked.
  await expect(shots(page).nth(2).getByRole("link", { name: "Lip sync: Done, take 1" })).toBeVisible();
});

test("running the scene while its reference images are made says what it goes on to, and what that costs", async ({ page, request }) => {
  await project(request, { scripted: true });
  await openScene(page);
  await page.getByRole("button", { name: "Make the reference images" }).click();
  await agreeToMake(page, "the reference images");
  await expect(page.getByRole("button", { name: "Making the reference images…" })).toBeDisabled();

  await page.getByRole("button", { name: "Run scene" }).click();
  const dialog = page.getByRole("dialog", { name: "Run scene 1?" });
  // Without the videos, it goes on to the keyframes and stops there.
  await expect(dialog.getByRole("radio", { name: "Everything but the videos up to about $0.22" })).toBeChecked();
  await expect(dialog.getByRole("list", { name: "It may also make" }).getByRole("listitem")).toHaveText(["Keyframe2about $0.08"]);

  await dialog.getByRole("radio", { name: "Everything up to about $2.12", exact: true }).check();
  await expect(dialog).toContainText("That's about $0.14, at one take of each.");
  await expect(dialog.getByRole("list", { name: "It may also make" }).getByRole("listitem")).toHaveText([
    "Keyframe2about $0.08",
    "Video2about $1.60",
    "Lip sync1about $0.30",
    "Scene1",
  ]);
  await expect(dialog).toContainText("That's about $1.98 more, if it makes all of them.");
  await expect(dialog).toContainText("a line that comes out longer than its clip makes the clip longer, which costs more");
  // Its shots aren't said to wait until the images are checked, since the run won't.
  await expect(dialog).not.toContainText("It leaves out these shots");

  // Nor do they show as waiting once it runs: they're its own to make, when the images are done.
  await dialog.getByRole("button", { name: "Run" }).click();
  await expect(page.getByRole("button", { name: "Running…" })).toBeDisabled();
  await expect(shots(page).nth(1).getByRole("link", { name: "Keyframe: Queued" })).toBeVisible();
  await expect(shots(page).nth(2).getByRole("link", { name: "Keyframe: Queued" })).toBeVisible();
});

test("a scene is run without its videos, previewed, and then run again for them", async ({ page, request }) => {
  const call = await project(request, { scripted: true });
  await makeReferences(call, request);
  await openScene(page);

  await page.getByRole("button", { name: "Run scene" }).click();
  const dialog = page.getByRole("dialog", { name: "Run scene 1?" });
  const listed = dialog.getByRole("list").first().getByRole("listitem");
  const choice = dialog.getByRole("group", { name: "What to make" });
  await expect(choice.getByRole("radio", { name: "Everything but the videos about $0.22" })).toBeChecked();
  await expect(listed).toHaveText([
    "Voice2about $0.02",
    "Keyframe2about $0.08",
    "Sound effects1about $0.02",
    "Music1about $0.10",
  ]);
  await expect(dialog).toContainText("That's about $0.22, at one take of each.");
  await expect(dialog).toContainText("Then preview the scene: it plays without its videos");
  // The other lists them, with what they cost.
  await choice.getByRole("radio", { name: "Everything about $2.12", exact: true }).check();
  await expect(listed.filter({ hasText: /^Video/ })).toHaveText("Video2about $1.60");
  await expect(dialog).toContainText("That's about $2.12, at one take of each.");
  // Asked again, it's the one without them that's chosen, also after Back, when the browser puts back what was.
  await dialog.getByRole("button", { name: "Not now" }).click();
  await leaveAndComeBack(page, page.getByRole("button", { name: "Run scene" }));
  await page.getByRole("button", { name: "Run scene" }).click();
  await expect(choice.getByRole("radio", { name: /^Everything but the videos/ })).toBeChecked();
  await dialog.getByRole("button", { name: "Run" }).click();

  await expect(jobsBar(page)).toContainText("Everything but the videos in Scene 1");
  await expect(shots(page).nth(1).getByRole("link", { name: "Keyframe: Queued" })).toBeVisible();
  await expect(shots(page).nth(1).getByRole("link", { name: "Video: Waiting" })).toBeVisible();
  await moveJobs(request, "finish");
  await expect(jobsBar(page)).toBeHidden();
  await expect(shots(page).nth(1).getByRole("link", { name: "Keyframe: Done, take 1" })).toBeVisible();
  await expect(shots(page).nth(1).getByRole("link", { name: "Video: Not made yet" })).toBeVisible();

  await page.getByRole("link", { name: "Preview the scene" }).click();
  const picture = page.getByRole("dialog").getByLabel("Picture", { exact: true });
  await expect(picture.locator("img[data-shot]")).toHaveCount(2);
  await expect(picture.locator("video")).toHaveCount(0);
  await page.goto("/projects/night-signal/scenes/1");

  // The videos are what's left, so the next run makes them, and nothing again.
  await page.getByRole("button", { name: "Run scene" }).click();
  await expect(choice).toHaveCount(0);
  await expect(listed).toHaveText(["Video2about $1.60", "Lip sync1about $0.30", "Subtitles1", "Scene1"]);
  await dialog.getByRole("button", { name: "Run" }).click();
  await expect(jobsBar(page)).toContainText("Everything in Scene 1");
  await moveJobs(request, "finish");
  await expect(page.getByRole("button", { name: "All done" })).toBeDisabled();
  await expect(page.getByText("$2.17 spent", { exact: true })).toBeVisible();
});

test("what a run is to make is asked where a phone shows it first", async ({ page, request }) => {
  await page.setViewportSize({ width: 390, height: 600 });
  await project(request);
  await (await asAlice(request))("POST", "/projects/night-signal/scenes", { data: {} });
  await openScene(page);
  await page.getByRole("button", { name: "Run scene" }).click();
  const dialog = page.getByRole("dialog", { name: "Run scene 1?" });
  await expect(dialog.getByRole("radio", { name: /^Everything but the videos/ })).toBeInViewport();
  // The question is longer than the screen, so it's scrolled to be answered; Enter still keeps things as they are.
  await expect(dialog.getByRole("button", { name: "Run" })).not.toBeInViewport();
  await expect(dialog.getByRole("button", { name: "Not now" })).toBeFocused();
});

/** A character of no scene's, whose image is being made: the page follows its job, and loads again as jobs move on. */
async function imageMadeElsewhere(call: Awaited<ReturnType<typeof project>>) {
  await call("POST", "/projects/night-signal/characters", { data: { name: "Jonah", description: "A sailor" } });
  await call("POST", "/projects/night-signal/assets/character/jonah/jobs");
}

test("a run that leaves out the videos still does once the page has loaded again under its question", async ({ page, request }) => {
  const call = await project(request, { scripted: true });
  await makeReferences(call, request);
  await imageMadeElsewhere(call);
  await openScene(page);
  await page.getByRole("button", { name: "Run scene" }).click();
  const dialog = page.getByRole("dialog", { name: "Run scene 1?" });
  await expect(dialog.getByRole("radio", { name: /^Everything but the videos/ })).toBeChecked();

  // All of that is made meanwhile, as from another tab, so nothing but the videos is left.
  await call("POST", "/projects/night-signal/scenes/1/jobs", { data: { action: "run_all", without_picture: true } });
  await moveJobs(request, "finish");
  await moveJobs(request, "finish");

  await expect(dialog).toContainText("Everything but the videos is made.");
  await expect(dialog.getByRole("radio", { name: /^Everything but the videos/ })).toBeChecked();
  await dialog.getByRole("button", { name: "Run" }).click();
  await expect.poll(async () => (await apiState(request)).jobs.length).toBe(6);
  expect((await apiState(request)).jobs.at(-1)).toMatchObject({ kind: "run_all", without: expect.arrayContaining(["video"]) });
});

test("a run asked about before it could make videos leaves them out once it could", async ({ page, request }) => {
  const call = await project(request, { scripted: true });
  await imageMadeElsewhere(call);
  await openScene(page);
  await page.getByRole("button", { name: "Run scene" }).click();
  const dialog = page.getByRole("dialog", { name: "Run scene 1?" });
  await expect(dialog.getByRole("radio")).toHaveCount(0);
  await expect(dialog).toContainText("That's about $0.14, at one take of each.");

  // Its shots' images are made meanwhile, so a run would go on to the videos, which nobody was told of.
  await moveJobs(request, "finish");
  await makeReferences(call, request);

  await expect(dialog.getByRole("radio", { name: /^Everything but the videos/ })).toBeChecked();
  await dialog.getByRole("button", { name: "Run" }).click();
  await expect(jobsBar(page)).toContainText("Everything but the videos in Scene 1");
});

test("a run asked about while its images are made says what it still makes when one of them fails", async ({ page, request }) => {
  await project(request, { scripted: true });
  await openScene(page);
  await page.getByRole("button", { name: "Make the reference images" }).click();
  await agreeToMake(page, "the reference images");
  await expect(page.getByRole("button", { name: "Making the reference images…" })).toBeDisabled();
  await page.getByRole("button", { name: "Run scene" }).click();
  const dialog = page.getByRole("dialog", { name: "Run scene 1?" });
  await expect(dialog.getByRole("radio", { name: "Everything but the videos up to about $0.22" })).toBeChecked();

  // The lighthouse, which every shot shows.
  await moveJobs(request, "fail", "The provider refused the picture");

  await expect(dialog.getByRole("radio", { name: "Everything but the videos about $0.14" })).toBeChecked();
  await expect(dialog).toContainText("That's about $0.14, at one take of each.");
  await expect(dialog).not.toContainText("Everything but the videos is made.");
});

test("running the scene says what can't be made as it is, makes the rest and ends saying so", async ({ page, request }) => {
  const call = await project(request, { scripted: true });
  const script = await call("GET", "/projects/night-signal/scenes/1/script");
  script.shots[0].sounds[0].start_seconds = 5;
  await call("PUT", "/projects/night-signal/scenes/1/script", { data: script });
  await call("POST", "/projects/night-signal/scenes/1/jobs", { data: { step: "voice" } });
  await moveJobs(request, "finish");
  await openScene(page);

  const late = "Effect 1 starts at 5s but Shot 1's clip is 4s; move it or lengthen the shot";
  await page.getByRole("button", { name: "Run scene" }).click();
  const dialog = page.getByRole("dialog", { name: "Run scene 1?" });
  // The effect isn't counted or priced, and the subtitles, which caption it, come with the videos.
  await expect(dialog.getByRole("list").first().getByRole("listitem")).toHaveText(["Music1about $0.10"]);
  await expect(dialog).toContainText("That's about $0.10, at one take of each.");
  await expect(dialog.getByRole("list").nth(2).getByRole("listitem")).toHaveText([
    `Sound effects · Shot 1, Effect 1 and Subtitles ${late}`,
  ]);
  await dialog.getByRole("button", { name: "Run" }).click();
  await expect(jobsBar(page)).toContainText("Everything but the videos in Scene 1");
  // The jobs bar says it while the run goes on.
  await moveJobs(request, "start");
  await expect(jobsBar(page)).toContainText(`Sound effects · Scene 1, Shot 1, Effect 1: ${late}`);
  // What it leaves out shows as it stands, not as queued.
  await expect(page.getByRole("link", { name: "Subtitles: Not made yet" })).toBeVisible();
  await expect(shots(page).nth(1).getByRole("link", { name: "Keyframe: Waiting" })).toBeVisible();
  await moveJobs(request, "finish");

  // The bar says the scene and that it failed once, and the API's sentence has both again.
  const left = `Shot 1, Effect 1: ${late}`;
  await expect(failedLine(page)).toHaveText(
    `Everything but the videos in Scene 1 failed at Sound effects · ${left} (everything else it could make is made)`,
  );
  expect((await apiState(request)).jobs.at(-1).error).toBe(
    `Everything else it could make is made, but sound effects failed for scene 1, ${left}`,
  );
  await expect(page.getByRole("link", { name: "Music: Done, take 1" })).toBeVisible();
  // With nothing else a run could make, the button says why.
  const run = page.getByRole("button", { name: "Run scene" });
  await expect(run).toBeDisabled();
  await expect(run).toHaveAttribute(
    "title", `Sound effects · Shot 1, Effect 1 and Subtitles can't be made as the scene is now: ${late}`,
  );
});

test("lip sync shows where it finds the speaker, and a mark on their face is used instead", async ({ page, request }) => {
  const call = await project(request, { scripted: true });
  await produceScene(call, request);
  await openScene(page);

  await shots(page).nth(2).getByRole("link", { name: "Lip sync: Done, take 1" }).click();
  await expect(drawer(page).getByRole("heading", { name: "Who speaks: Mara" })).toBeVisible();
  await expect(drawer(page).getByTestId("speaker-found")).toBeVisible();
  await expect(drawer(page)).toContainText("Lip sync looks for Mara in each frame of the video by their reference image, and finds them here.");
  await expect(drawer(page).getByTestId("speaker-dot")).toHaveCount(0);

  await drawer(page).getByRole("button", { name: "Mark the speaker's face" }).click({ position: { x: 20, y: 10 } });
  await expect(drawer(page).getByTestId("speaker-dot")).toBeVisible();
  await expect(drawer(page).getByTestId("speaker-found")).toHaveCount(0);
  const speaker = (await apiState(request)).scenes["night-signal"]["1"].slots["lipsync/shot_02"].settings.speaker;
  expect(speaker.keyframe).toBe(1);
  expect(speaker.x).toBeGreaterThan(0);
  expect(speaker.y).toBeGreaterThan(0);

  // Cleared, lip sync finds her again.
  await drawer(page).getByRole("button", { name: "Let lip sync find them" }).click();
  await expect(drawer(page).getByTestId("speaker-found")).toBeVisible();
  await expect(drawer(page).getByTestId("speaker-dot")).toHaveCount(0);
  expect((await apiState(request)).scenes["night-signal"]["1"].slots["lipsync/shot_02"].settings.speaker).toBeNull();
});

test("costs show with each take, each shot, the scene and the project", async ({ page, request }) => {
  const call = await project(request, { scripted: true });
  await produceScene(call, request);
  await openScene(page);

  // All made, at the fake's prices, so they say only what they cost.
  await expect(page.getByText("$2.17 spent", { exact: true })).toBeVisible();
  await expect(shots(page).nth(1).getByText("$0.87 spent", { exact: true })).toBeVisible();

  await shots(page).nth(1).getByRole("link", { name: "Video: Done, take 1" }).click();
  await expect(drawer(page).getByRole("list", { name: "Takes" })).toContainText("$0.80");
  await expect(drawer(page)).toContainText("Another take costs about $0.80.");
  await expect(drawer(page)).toContainText("Spent on it in all: $0.80");
  await page.keyboard.press("Escape");
  // Closing the panel navigates to the page without it; opening it again before that lands would be undone.
  await expect(page).toHaveURL("/projects/night-signal/scenes/1");

  // Another take of the video puts what's made from it out of date, so there's more to make.
  await shots(page).nth(1).getByRole("link", { name: "Video: Done, take 1" }).click();
  await drawer(page).getByRole("button", { name: "Make another take" }).click();
  await expect(jobsBar(page)).toBeVisible();
  await moveJobs(request, "finish");
  await page.keyboard.press("Escape");
  await expect(shots(page).nth(1).getByText("$1.67 spent", { exact: true })).toBeVisible();

  await page.getByRole("link", { name: /Night Signal/ }).click();
  await expect(page.getByText(/^\$[\d.]+ spent( · about \$[\d.]+ when done)?$/).first()).toBeVisible();
});

test("lip sync is turned off for a shot that doesn't need it, and back on, using its take again", async ({ page, request }) => {
  const call = await project(request, { scripted: true });
  await produceScene(call, request);
  await openScene(page);
  const lipsync = shots(page).nth(2);

  await lipsync.getByRole("link", { name: "Lip sync: Done, take 1" }).click();
  await drawer(page).getByRole("checkbox", { name: "Needs lip sync" }).uncheck();

  // Not needed at once, saying why, and the panel only offers turning it back on.
  await expect(drawer(page)).toContainText("Turned off for this shot");
  await expect(drawer(page).getByRole("button", { name: "Mark the speaker's face" })).toHaveCount(0);
  await expect(drawer(page).getByRole("button", { name: /Make/ })).toHaveCount(0);
  await page.keyboard.press("Escape");
  // Closing the panel navigates to the page without it; opening it again before that lands would be undone.
  await expect(page).toHaveURL("/projects/night-signal/scenes/1");
  const off = lipsync.getByRole("link", { name: "Lip sync: Not needed" });
  await expect(off).toContainText("Turned off for this shot");
  const settings = (await apiState(request)).scenes["night-signal"]["1"].slots["lipsync/shot_02"].settings;
  expect(settings).toEqual({ needed: false });

  await off.click();
  await drawer(page).getByRole("checkbox", { name: "Needs lip sync" }).check();
  await expect(drawer(page).getByRole("checkbox", { name: "Needs lip sync" })).toBeChecked();
  await page.keyboard.press("Escape");
  await expect(lipsync.getByRole("link", { name: "Lip sync: Done, take 1" })).toBeVisible();
});

test("the whole scene plays with its captions once its shots are made, and is put together again after a change", async ({
  page,
  request,
}) => {
  await project(request, { scripted: true });
  const call = await asAlice(request);
  await openScene(page);
  const player = page.getByRole("region", { name: "The whole scene", exact: true });
  await expect(player).toContainText("Once every shot's video and sound is made");
  await expect(player.getByRole("button", { name: /^Put/ })).toHaveCount(0);

  // Made behind the page's back, so it's reloaded to show what's made.
  await produceScene(call, request);
  await page.reload();
  const video = player.getByLabel("The whole scene");
  await expect(video).toHaveAttribute("src", /\/files\/night-signal\/scenes\/1\/slots\/assembly\/file\b/);
  await expect(video).toHaveAttribute("poster", /\/slots\/keyframe\/file\?shot=shot_01/);
  const track = video.locator("track");
  await expect(track).toHaveAttribute("kind", "captions");
  await expect(track).toHaveAttribute("src", /\/slots\/subtitles\/file\b/);
  await expect(player.getByRole("link", { name: /Done/ })).toHaveAttribute("href", "?output=assembly");

  // The video and its captions download, named after the scene, with the captions also as SubRip.
  const downloads = player.getByRole("group", { name: "Download" });
  const [videoFile] = await Promise.all([page.waitForEvent("download"), downloads.getByRole("link", { name: "Video (MP4)" }).click()]);
  expect(videoFile.suggestedFilename()).toBe("night-signal-scene-1.mp4");
  const [srtFile] = await Promise.all([page.waitForEvent("download"), downloads.getByRole("link", { name: "Captions (SRT)" }).click()]);
  expect(srtFile.suggestedFilename()).toBe("night-signal-scene-1.srt");
  await expect(downloads.getByRole("link", { name: "Captions (VTT)" })).toHaveAttribute(
    "href",
    /\/slots\/subtitles\/file\?take=1&download=true$/,
  );

  // A new take of a shot's video puts the scene out of date; it still plays until it's put together again.
  await call("POST", "/projects/night-signal/scenes/1/jobs", { data: { action: "redo", step: "video", shot: "shot_01" } });
  await moveJobs(request, "finish");
  await page.reload();
  await expect(player).toContainText("Out of date");
  await expect(video).toBeVisible();
  await player.getByRole("button", { name: "Put it together again" }).click();
  await expect(jobsBar(page)).toContainText("Scene · Scene 1");
  const [job] = (await apiState(request)).jobs.slice(-1);
  expect([job.kind, job.step]).toEqual(["run", "assembly"]);
});

test("the whole film joins the scenes in order once each is put together, and is made again after one changes", async ({
  page,
  request,
}) => {
  const call = await project(request, { scripted: true });
  await call("POST", "/projects/night-signal/scenes", { data: { direction: "The ship answers" } });
  await produceScene(call, request);
  await openScene(page);
  await page.goto("/projects/night-signal");
  const film = page.getByRole("region", { name: "The whole film", exact: true });
  // Scene 2 isn't put together yet, so the film waits for it, and says where to go.
  await expect(film).toContainText("Scene 2 needs putting together first.");
  await expect(film.getByRole("link", { name: "2", exact: true })).toHaveAttribute("href", "/projects/night-signal/scenes/2");
  await expect(film.getByRole("button", { name: "Make the film" })).toHaveCount(0);

  await produceScene(call, request, 2);
  await page.reload();
  await expect(film).toContainText("Every scene is put together: join them to watch the whole film.");
  await film.getByRole("button", { name: "Make the film" }).click();
  await expect(jobsBar(page)).toContainText("Film");
  const [job] = (await apiState(request)).jobs.slice(-1);
  expect([job.kind, job.scene]).toEqual(["make_film", null]);
  await moveJobs(request, "finish");
  await page.reload();

  // It plays with its captions, shown by the first scene's cover until it does, and downloads named after the project.
  const video = film.getByLabel("The whole film");
  await expect(video).toHaveAttribute("src", /\/files\/night-signal\/slots\/film\/file\?take=1$/);
  await expect(video).toHaveAttribute("poster", /\/scenes\/1\/slots\/keyframe\/file\?shot=shot_01/);
  await expect(video.locator("track")).toHaveAttribute("src", /\/files\/night-signal\/slots\/film_subtitles\/file\?take=1$/);
  const downloads = film.getByRole("group", { name: "Download" });
  const [videoFile] = await Promise.all([page.waitForEvent("download"), downloads.getByRole("link", { name: "Video (MP4)" }).click()]);
  expect(videoFile.suggestedFilename()).toBe("night-signal.mp4");
  const [srtFile] = await Promise.all([page.waitForEvent("download"), downloads.getByRole("link", { name: "Captions (SRT)" }).click()]);
  expect(srtFile.suggestedFilename()).toBe("night-signal.srt");

  // Its takes open from its badge; an up-to-date film would only be made the same again.
  await film.getByRole("link", { name: /Done/ }).click();
  const drawer = page.getByRole("dialog");
  await expect(drawer.getByRole("heading", { name: "The whole film" })).toBeVisible();
  await expect(drawer.getByRole("button", { name: "Make another take" })).toHaveCount(0);
  await page.keyboard.press("Escape");
  await expect(page).toHaveURL("/projects/night-signal");

  // Putting a scene together again puts the film out of date; it still plays until it's made again.
  await call("POST", "/projects/night-signal/scenes/1/jobs", { data: { action: "redo", step: "assembly" } });
  await moveJobs(request, "finish");
  await page.reload();
  await expect(film).toContainText("Out of date");
  await expect(video).toBeVisible();
  await film.getByRole("button", { name: "Make it again" }).click();
  await expect(jobsBar(page)).toContainText("Film");
  await moveJobs(request, "finish");
  await page.reload();
  await expect(video).toHaveAttribute("src", /\/slots\/film\/file\?take=2$/);
});

test("a film that's done says which scenes it shows as they were before a change, and whether they cost to bring up to date", async ({
  page,
  request,
}) => {
  const call = await project(request, { scripted: true });
  await produceScene(call, request);
  await call("POST", "/projects/night-signal/scenes", { data: { direction: "The ship answers" } });
  await produceScene(call, request, 2);
  const rewrite = async (line: string) => {
    const script = await call("GET", "/projects/night-signal/scenes/2/script");
    script.shots[0].line = line;
    await call("PUT", "/projects/night-signal/scenes/2/script", { data: script });
  };
  await rewrite("Nobody had seen the lamp lit.");
  await openScene(page);
  await page.goto("/projects/night-signal");
  const film = page.getByRole("region", { name: "The whole film", exact: true });
  // A film that was never made would join the scene as it was too.
  await expect(film).toContainText(
    "Scene 2 isn't up to date: the film would show it as it was last put together. Make what needs work on its page, " +
      "then make the film. That can cost something",
  );
  await expect(film.getByRole("button", { name: "Make the film" })).toBeVisible();

  await call("POST", "/projects/night-signal/scenes/2/jobs", { data: { action: "run_all" } });
  await moveJobs(request, "finish");
  await call("POST", "/projects/night-signal/film/jobs");
  await moveJobs(request, "finish");
  await page.reload();
  const downloads = film.getByRole("group", { name: "Download" });
  await expect(downloads).toBeVisible();
  await expect(film).not.toContainText("up to date");
  await expect(downloads).toHaveAccessibleDescription("");
  const { jobs } = await apiState(request);

  // A new ending is put together without a model. The film stays done, and can still be downloaded as it is.
  const cut = { fade_seconds: 0, black_seconds: 0 };
  await call("PUT", "/projects/night-signal/scenes/1/edges", { data: { opening: cut, ending: cut } });
  await page.reload();
  const one =
    "Scene 1 isn't up to date: the film shows it as it was last put together. Make what needs work on its page, then " +
    "make the film again. That costs nothing.";
  await expect(film).toContainText(one);
  await expect(downloads).toHaveAccessibleDescription(one);
  await expect(film.getByRole("link", { name: "1", exact: true })).toHaveAttribute("href", "/projects/night-signal/scenes/1");
  await expect(film.getByRole("link", { name: /Done/ })).toBeVisible();
  await expect(downloads.getByRole("link")).toHaveCount(3);
  await expect(film.getByRole("button")).toHaveCount(0);

  // A rewritten line has to be spoken again, though the scene put together from the old one is still done.
  await rewrite("Somebody had lit the lamp.");
  await page.reload();
  await expect(film).toContainText(
    "Scenes 1 and 2 aren't up to date: the film shows them as they were last put together. Make what needs work on " +
      "their pages, then make the film again. That can cost something for scene 2: its page says how much, as far " +
      "as that's known, before anything is made.",
  );
  // Looking at the page makes nothing.
  expect((await apiState(request)).jobs).toEqual(jobs);

  // With scene 1 put together again the film can be made again, and would show scene 2 as it was all the same.
  await call("POST", "/projects/night-signal/scenes/1/jobs", { data: { action: "run_all" } });
  await moveJobs(request, "finish");
  await page.reload();
  await expect(film).toContainText("Out of date");
  await expect(film).toContainText(
    "Scene 2 isn't up to date: the film would show it as it was last put together. Make what needs work on its page, " +
      "then make the film again. That can cost something: its page says how much, as far as that's known, " +
      "before anything is made.",
  );
  await expect(film.getByRole("button", { name: "Make it again" })).toBeVisible();

  await call("POST", "/projects/night-signal/scenes/2/jobs", { data: { action: "run_all" } });
  await moveJobs(request, "finish");
  await page.reload();
  await expect(film).not.toContainText("up to date");
  await film.getByRole("button", { name: "Make it again" }).click();
  await expect(jobsBar(page)).toContainText("Film");
  await moveJobs(request, "finish");
  await page.reload();
  await expect(film.getByRole("link", { name: /Done/ })).toBeVisible();
  await expect(film).not.toContainText("up to date");
});

test("a new take that fails says nothing of a scene that the film shows as it is", async ({ page, request }) => {
  const call = await project(request, { scripted: true });
  await produceScene(call, request);
  await call("POST", "/projects/night-signal/film/jobs");
  await moveJobs(request, "finish");
  await call("POST", "/projects/night-signal/scenes/1/jobs", { data: { action: "redo", step: "video", shot: "shot_01" } });
  await moveJobs(request, "fail", "The provider refused it.");
  await openScene(page);
  await page.goto("/projects/night-signal");
  await expect(page.getByRole("link", { name: /Scene 01/ })).toContainText("1 failed");
  const film = page.getByRole("region", { name: "The whole film", exact: true });
  await expect(film.getByRole("link", { name: /Done/ })).toBeVisible();
  await expect(film).not.toContainText("up to date");
});

test("a film that waits for its scenes says it was made before they changed, for whoever downloads it", async ({ page, request }) => {
  const call = await project(request, { scripted: true });
  await produceScene(call, request);
  await call("POST", "/projects/night-signal/scenes", { data: { direction: "The ship answers" } });
  await openScene(page);
  await page.goto("/projects/night-signal");
  const film = page.getByRole("region", { name: "The whole film", exact: true });
  // There's no film yet for it to be said of.
  await expect(film).toContainText("Scene 2 needs putting together first.");
  await expect(film).not.toContainText("made before");

  await produceScene(call, request, 2);
  await call("POST", "/projects/night-signal/film/jobs");
  await moveJobs(request, "finish");
  const cut = { fade_seconds: 0, black_seconds: 0 };
  await call("PUT", "/projects/night-signal/scenes/1/edges", { data: { opening: cut, ending: cut } });
  await call("POST", "/projects/night-signal/scenes", { data: { direction: "The lamp goes out" } });
  await page.reload();

  // Scene 1 as it was, and no scene 3: each is named once.
  const said =
    "This film was made before the latest changes. Scenes 1 and 3 need putting together first, to make the film again.";
  await expect(film).toContainText(said);
  await expect(film.getByRole("link", { name: "1", exact: true })).toHaveCount(1);
  await expect(film.getByRole("group", { name: "Download" })).toHaveAccessibleDescription(said);
});

test("a series of clips isn't put together as one", async ({ page, request }) => {
  const call = await asAlice(request);
  await call("POST", "/projects", { data: { title: "Night Signal", premise: "Short clips.", aspect_ratio: "9:16", workflow: "clip" } });
  await call("POST", "/projects/night-signal/scenes", { data: { direction: "The lamp" } });
  await openScene(page);
  await page.goto("/projects/night-signal");
  await expect(page.getByRole("heading", { name: "Clips" })).toBeVisible();
  await expect(page.getByRole("region", { name: /The whole/ })).toHaveCount(0);
});

test("shots dissolve into each other, and the scene opens from black, putting only the whole scene out of date", async ({
  page,
  request,
}) => {
  const call = await project(request, { scripted: true });
  await produceScene(call, request);
  await openScene(page);
  const player = page.getByRole("region", { name: "The whole scene", exact: true });
  await expect(player).toContainText("Cuts in · Fades out over 1 s");

  // Between the two shots, how the second follows the first.
  await page.getByRole("button", { name: "Transition into Shot 2: Cut" }).click();
  const form = page.getByRole("form", { name: "Transition into Shot 2" });
  await form.getByLabel("Dissolve").check();
  await form.getByLabel("Seconds").fill("1");
  await form.getByRole("button", { name: "Save" }).click();
  await expect(page.getByRole("button", { name: "Transition into Shot 2: Dissolve · 1 s" })).toBeVisible();
  await expect(player).toContainText("Out of date");

  await player.getByRole("button", { name: "Change how it opens and ends" }).click();
  const edges = player.getByRole("form", { name: "How the scene opens and ends" });
  await edges.getByLabel("Black before, seconds").fill("9");
  await edges.getByRole("button", { name: "Save" }).click();
  await expect(edges.getByRole("alert")).toHaveText("Give the black before in seconds, from 0 to 5");
  await edges.getByLabel("Black before, seconds").fill("1");
  await edges.getByRole("button", { name: "Save" }).click();
  await expect(player).toContainText("1 s of black, then cuts in · Fades out over 1 s");

  const { editing, slots } = (await apiState(request)).scenes["night-signal"]["1"];
  expect(editing).toMatchObject({
    opening: { fade_seconds: 0, black_seconds: 1 },
    ending: { fade_seconds: 1, black_seconds: 0 },
    cuts: { shot_02: { kind: "dissolve", seconds: 1 } },
  });
  const stale = Object.entries(slots as Record<string, { stale: boolean }>).filter(([, slot]) => slot.stale);
  expect(stale.map(([key]) => key).sort()).toEqual(["assembly", "subtitles"]);
});

test("a step runs on its own from the strip", async ({ page, request }) => {
  await project(request, { scripted: true });
  await openScene(page);
  const strip = page.getByRole("navigation", { name: "Steps" });
  await expect(strip.getByRole("listitem").filter({ hasText: "Voice" })).toContainText("0/2");

  // It asks first, with what each costs, what they come to and the model that makes them.
  const make = strip.getByRole("button", { name: "Make voice" });
  await expect(make).toHaveAttribute("title", "Make the 2 voice that can be made now, about $0.02");
  const before = (await apiState(request)).jobs.length;
  await make.click();
  const question = makeQuestion(page, "voice");
  await expect(question).toContainText("This makes one take of each, with fake/fake-speech:");
  await expect(question.getByRole("listitem")).toHaveText(["Shot 1 about $0.01", "Shot 2 about $0.01"]);
  await expect(question).toContainText("That's about $0.02, at one take of each.");
  await expect(question).toContainText("It stops as soon as making one fails.");
  await expect(question).not.toContainText("out of date");
  await expect(question).not.toContainText("It leaves these out");
  await question.getByRole("button", { name: "Not now" }).click();
  await questionGone(page, "voice");
  expect((await apiState(request)).jobs).toHaveLength(before);

  await make.click();
  await question.getByRole("button", { name: "Make 2" }).click();
  await expect(jobsBar(page)).toContainText("Voice ×2 · Scene 1");
  await moveJobs(request, "finish");
  await expect(strip.getByRole("listitem").filter({ hasText: "Voice" })).toContainText("2/2");
  // One job, of what the question listed.
  const [job] = (await apiState(request)).jobs.slice(-1);
  const outputs = [{ shot: "shot_01", effect: null }, { shot: "shot_02", effect: null }];
  expect([job.kind, job.step, job.shot, job.only]).toEqual(["run", "voice", null, { model: "fake/fake-speech", outputs }]);
});

test("a step runs from the strip past what can't be made", async ({ page, request }) => {
  const call = await project(request, { scripted: true });
  const script = await call("GET", "/projects/night-signal/scenes/1/script");
  script.shots[0].sounds[0].start_seconds = 5;
  script.shots[1].sounds.push({ description: "A gull cries", start_seconds: 1, duration_seconds: 1 });
  await call("PUT", "/projects/night-signal/scenes/1/script", { data: script });
  await call("POST", "/projects/night-signal/scenes/1/jobs", { data: { step: "voice" } });
  await moveJobs(request, "finish");
  await openScene(page);

  const late = "Effect 1 starts at 5s but Shot 1's clip is 4s; move it or lengthen the shot";
  const effects = page.getByRole("navigation", { name: "Steps" }).getByRole("listitem").filter({ hasText: "Sound effects" });
  const make = effects.getByRole("button", { name: "Make sound effects" });
  await expect(effects).toContainText("0/2");
  // The count leaves out the one that can't be made, and the title says why.
  await expect(make).toHaveAttribute(
    "title", `Make the one sound effects that can be made now, about $0.02; 1 can't be made as the scene is now: ${late}`,
  );
  await make.click();
  // So does the question, which names both.
  const question = makeQuestion(page, "sound effects");
  await expect(question.getByRole("list", { name: "It makes" }).getByRole("listitem")).toHaveText([
    "Shot 2, Effect 1 about $0.02",
  ]);
  await expect(question.getByRole("list", { name: "It leaves out" }).getByRole("listitem")).toHaveText([
    `Shot 1, Effect 1 ${late}`,
  ]);
  await agreeToMake(page, "sound effects");
  await expect(jobsBar(page)).toContainText("Sound effects · Scene 1, Shot 2, Effect 1");
  await moveJobs(request, "start");
  // While the job has the other, there's nothing else to make, and the button still says why.
  await expect(make).toBeDisabled();
  await expect(make).toHaveAttribute("title", `Sound effects: 1 can't be made as the scene is now: ${late}`);
  await moveJobs(request, "finish");

  // It was told that the other one is left out, so its job doesn't fail for that.
  await expect(jobsBar(page)).toBeHidden();
  await expect(effects).toContainText("1/2");
  expect(await runsOf(request, "sound_effect")).toEqual([["shot_02"]]);
  await expect(make).toBeDisabled();
  await expect(make).toHaveAttribute("title", `Sound effects: 1 can't be made as the scene is now: ${late}`);
});

test("a step run from the strip leaves a voice another job is making to that job, though it fails", async ({ page, request }) => {
  const call = await project(request, { scripted: true });
  await call("POST", "/projects/night-signal/scenes/1/jobs", { data: { step: "voice", shot: "shot_01" } });
  await moveJobs(request, "start");
  await openScene(page);
  const voice = page.getByRole("navigation", { name: "Steps" }).getByRole("listitem").filter({ hasText: "Voice" });
  const make = voice.getByRole("button", { name: "Make voice" });
  await expect(shots(page).nth(1).getByRole("link", { name: "Voice: Making…" })).toBeVisible();
  // The button counts the other voice, so that's all it queues: a run of the whole step would take in the first too.
  await expect(make).toHaveAttribute("title", "Make the one voice that can be made now, about $0.01");
  await make.click();
  const question = makeQuestion(page, "voice");
  await expect(question.getByRole("list", { name: "It makes" }).getByRole("listitem")).toHaveText(["Shot 2 about $0.01"]);
  await expect(question.getByRole("list", { name: "It leaves out" }).getByRole("listitem")).toHaveText([
    "Shot 1 Being made already, or queued to be",
  ]);
  await agreeToMake(page, "voice");
  // The click returns before the page queues the job, so the jobs are only moved on once the page shows it.
  await expect(jobsBar(page)).toContainText("Voice · Scene 1, Shot 1 · 1 more queued");

  // The first voice fails, and nothing makes it again unasked. The bar says which voice once, though the API's
  // sentence names it again.
  await moveJobs(request, "fail", "The speech model is down");
  await expect(failedLine(page)).toHaveText("Voice · Scene 1, Shot 1 failed: The speech model is down");
  await expect(jobsBar(page)).toContainText("Voice · Scene 1, Shot 2 · waiting for a worker to start it");
  await moveJobs(request, "finish");
  await expect(voice).toContainText("1/2");
  await expect(shots(page).nth(1).getByRole("link", { name: /^Voice: Failed/ })).toBeVisible();
  const jobs = (await apiState(request)).jobs.slice(-2);
  expect(jobs[0].error).toBe("Voice failed for scene 1, Shot 1: The speech model is down");
  expect(
    jobs.map((job: RunJob) => [job.kind, job.step, shotsOf(job), job.status, job.progress.length]),
  ).toEqual([["run", "voice", ["shot_01"], "failed", 0], ["run", "voice", ["shot_02"], "succeeded", 1]]);
});

test("a step run from the strip leaves a new take of a voice that's done to its own job, though it fails", async ({ page, request }) => {
  const call = await project(request, { scripted: true });
  const voiced = (action: string) =>
    call("POST", "/projects/night-signal/scenes/1/jobs", { data: { action, step: "voice", shot: "shot_01" } });
  await voiced("run");
  await moveJobs(request, "finish");
  // Another take of the first voice is being made, which a failed try would leave needing work.
  await voiced("redo");
  await moveJobs(request, "start");
  await openScene(page);
  const voice = page.getByRole("navigation", { name: "Steps" }).getByRole("listitem").filter({ hasText: "Voice" });
  const make = voice.getByRole("button", { name: "Make voice" });
  await expect(shots(page).nth(1).getByRole("link", { name: /^Voice: Making…/ })).toBeVisible();
  await expect(make).toHaveAttribute("title", "Make the one voice that can be made now, about $0.01");
  await make.click();
  await agreeToMake(page, "voice");
  await expect(jobsBar(page)).toContainText("1 more queued");

  // The new take fails, and the button's job makes the other voice only: a run of the whole step would have taken in
  // the first too.
  await moveJobs(request, "fail", "The speech model is down");
  await expect(failedLine(page)).toHaveText("New take of voice · Scene 1, Shot 1 failed: The speech model is down");
  await moveJobs(request, "finish");
  // One of the two voices is done: the other, whose new take failed, wasn't made again.
  await expect(voice).toContainText("1/2");
  const jobs = (await apiState(request)).jobs.slice(-2);
  expect(jobs[0].error).toBe("Voice failed for scene 1, Shot 1: The speech model is down");
  expect(
    jobs.map((job: RunJob) => [job.kind, job.step, shotsOf(job), job.status, job.progress.length]),
  ).toEqual([["redo", "voice", ["shot_01"], "failed", 0], ["run", "voice", ["shot_02"], "succeeded", 1]]);
});

/** Changes a shot's keyframe in use, which puts its video out of date once the job is done. */
const changeKeyframe = (call: Awaited<ReturnType<typeof project>>, shot: string) =>
  call("POST", `/projects/night-signal/scenes/1/slots/keyframe/changes?shot=${shot}`, {
    data: { take: 1, change: "Remove the water drops" },
  });

type RunJob = {
  kind: string; step: string; shot: string | null; only: { outputs: { shot: string | null }[] } | null; status: string;
  progress: unknown[];
};

/** The shots a run is of: those it names, or the one it's for; null for one of the whole step. */
const shotsOf = ({ shot, only }: RunJob) => only?.outputs.map((each) => each.shot) ?? (shot ? [shot] : null);

/** The runs of one step queued by now, each with the shots it's of. */
const runsOf = async (request: APIRequestContext, step: string) =>
  (await apiState(request)).jobs.filter((job: RunJob) => job.kind === "run" && job.step === step).map(shotsOf);

test("videos out of date are made again from the strip only once it has said what that costs", async ({ page, request }) => {
  const call = await producedThenSwitched(request);
  for (const shot of ["shot_01", "shot_02"]) {
    await changeKeyframe(call, shot);
    await moveJobs(request, "finish");
  }
  await openScene(page);
  await expect(stripStep(page, "Video")).toContainText("0/2");
  // Out of date, they're ▶'s to make, not ↻'s.
  await expect(remakeOf(page, "Video")).toHaveCount(0);
  const make = page.getByRole("button", { name: "Make video" });
  await expect(make).toHaveAttribute("title", /^Make the 2 video that can be made now, about \$1\.60/);

  await make.click();
  const question = makeQuestion(page, "video");
  await expect(question).toContainText("This makes one take of each, with keyed/keyed-video:");
  await expect(question.getByRole("listitem")).toHaveText(["Shot 1 about $0.80", "Shot 2 about $0.80"]);
  await expect(question).toContainText("That's about $1.60, at one take of each.");
  await expect(question).toContainText("They're all out of date, so they're made again.");
  await question.getByRole("button", { name: "Not now" }).click();
  await questionGone(page, "video");
  expect(await runsOf(request, "video")).toEqual([]);

  await make.click();
  await question.getByRole("button", { name: "Make 2" }).click();
  await expect(jobsBar(page)).toContainText("Video ×2 · Scene 1");
  expect(await runsOf(request, "video")).toEqual([["shot_01", "shot_02"]]);
  await moveJobs(request, "finish");
  await expect(stripStep(page, "Video")).toContainText("2/2");
  expect(await videoTakes(request)).toEqual([[2, 2], [2, 2]]);
});

test("a step's question keeps what it asked while the page loads again", async ({ page, request }) => {
  const call = await project(request, { scripted: true });
  await call("POST", "/projects/night-signal/scenes/1/jobs", { data: { step: "voice", shot: "shot_01" } });
  await moveJobs(request, "start");
  await openScene(page);
  const make = page.getByRole("button", { name: "Make voice", includeHidden: true });
  await make.click();
  const question = makeQuestion(page, "voice");
  await expect(question.getByRole("list", { name: "It makes" }).getByRole("listitem")).toHaveText(["Shot 2 about $0.01"]);

  // The other voice fails meanwhile, so ▶ would make both now.
  await moveJobs(request, "fail", "The speech model is down");
  await expect(make).toHaveAttribute("title", "Make the 2 voice that can be made now, about $0.02");
  await expect(question.getByRole("list", { name: "It makes" }).getByRole("listitem")).toHaveText(["Shot 2 about $0.01"]);
  await question.getByRole("button", { name: "Make it" }).click();
  await expect(jobsBar(page)).toContainText("Voice · Scene 1, Shot 2");
  expect(await runsOf(request, "voice")).toEqual([["shot_01"], ["shot_02"]]);
});

test("a step makes only what its question listed, though more of it went out of date meanwhile", async ({ page, request }) => {
  const call = await producedThenSwitched(request);
  await changeKeyframe(call, "shot_01");
  await moveJobs(request, "finish");
  // Shot 2's video is still up to date while its keyframe waits to be changed.
  await changeKeyframe(call, "shot_02");
  await openScene(page);
  const make = page.getByRole("button", { name: "Make video", includeHidden: true });
  await make.click();
  const question = makeQuestion(page, "video");
  await expect(question.getByRole("listitem")).toHaveText(["Shot 1 about $0.80"]);

  await moveJobs(request, "finish");
  await expect(make).toHaveAttribute("title", /^Make the 2 video/);
  await expect(question.getByRole("listitem")).toHaveText(["Shot 1 about $0.80"]);
  await question.getByRole("button", { name: "Make it" }).click();
  await expect(jobsBar(page)).toContainText("Video · Scene 1");
  await moveJobs(request, "finish");
  await expect(stripStep(page, "Video")).toContainText("1/2");
  // A run of the whole step would have made, and charged for, the other too.
  expect(await runsOf(request, "video")).toEqual([["shot_01"]]);
  expect(await videoTakes(request)).toEqual([[2, 2], [1, 1]]);
});

test("a step's question stays when what it asked about is queued elsewhere, and its ▶ goes", async ({ page, request }) => {
  const call = await project(request, { scripted: true });
  await call("POST", "/projects/night-signal/scenes/1/jobs", { data: { step: "voice" } });
  await moveJobs(request, "finish");
  // One for the page to follow, which loads it again.
  await call("POST", "/projects/night-signal/scenes/1/jobs", { data: { step: "sound_effect" } });
  await openScene(page);
  const make = page.getByRole("button", { name: "Make music", includeHidden: true });
  await make.click();
  const question = makeQuestion(page, "music");
  await expect(question).toBeVisible();

  await call("POST", "/projects/night-signal/scenes/1/jobs", { data: { step: "music" } });
  await moveJobs(request, "finish");
  await expect(make).toHaveCount(0);
  await expect(question.getByRole("listitem")).toHaveText(["Music about $0.10"]);
  await question.getByRole("button", { name: "Not now" }).click();
  await questionGone(page, "music");
  expect(await runsOf(request, "music")).toHaveLength(1);
});

test("what costs nothing is made from the strip without asking", async ({ page, request }) => {
  const call = await project(request, { scripted: true });
  await produceScene(call, request);
  await call("PUT", "/projects/night-signal/scenes/1/cuts/shot_02", { data: { kind: "dissolve", seconds: 1 } });
  await openScene(page);

  const make = page.getByRole("button", { name: "Make subtitles" });
  await expect(make).toHaveAttribute("title", "Make the one subtitles that can be made now");
  await make.click();
  await expect(jobsBar(page)).toContainText("Subtitles · Scene 1");
  await expect(page.getByRole("dialog")).toHaveCount(0);
});

test("a step's question is answered from the keyboard, and fits a phone", async ({ page, request }) => {
  await project(request, { scripted: true });
  await openScene(page);
  const make = page.getByRole("button", { name: "Make voice" });
  const question = makeQuestion(page, "voice");

  // Pressed twice, Enter opens it and closes it again.
  await make.focus();
  await page.keyboard.press("Enter");
  await expect(question.getByRole("button", { name: "Not now" })).toBeFocused();
  await page.keyboard.press("Enter");
  await questionGone(page, "voice");
  await expect(make).toBeFocused();
  expect(await runsOf(request, "voice")).toEqual([]);

  await page.setViewportSize({ width: 390, height: 800 });
  await page.keyboard.press("Enter");
  await expect(question).toBeVisible();
  const box = (await question.boundingBox())!;
  expect(box.x).toBeGreaterThanOrEqual(0);
  expect(box.x + box.width).toBeLessThanOrEqual(390);
  expect(await question.evaluate((dialog) => dialog.scrollWidth - dialog.clientWidth)).toBe(0);
  await page.keyboard.press("Tab");
  await page.keyboard.press("Enter");
  await expect(jobsBar(page)).toContainText("Voice ×2 · Scene 1");
  expect(await runsOf(request, "voice")).toEqual([["shot_01", "shot_02"]]);
});

test("the reference images a scene waits for are made only once it has said what they cost", async ({ page, request }) => {
  const call = await project(request, { scripted: true });
  await call("POST", "/projects/night-signal/props", { data: { name: "Fizz can", description: "", must_match: true } });
  const script = await call("GET", "/projects/night-signal/scenes/1/script");
  script.shots[0].props = ["fizz_can"];
  await call("PUT", "/projects/night-signal/scenes/1/script", { data: script });
  await openScene(page);
  const imageJobs = async () => (await apiState(request)).jobs.filter((job: { kind: string }) => job.kind === "generate_asset");

  await page.getByRole("button", { name: "Make the reference images" }).click();
  const question = makeQuestion(page, "the reference images");
  await expect(question).toContainText("This makes one take of each, with fake/fake-image:");
  await expect(question.getByRole("list", { name: "It makes" }).getByRole("listitem")).toHaveText([
    "Lighthouse about $0.04", "Mara about $0.04",
  ]);
  await expect(question).toContainText("That's about $0.08, at one take of each.");
  await expect(question.getByRole("list", { name: "It leaves out" }).getByRole("listitem")).toHaveText([/^Fizz can /]);
  await expect(question).toContainText("Check each and choose a take before running the scene: running it doesn't make them.");
  await question.getByRole("button", { name: "Not now" }).click();
  await questionGone(page, "the reference images");
  expect(await imageJobs()).toEqual([]);

  // The strip's ▶ asks the same of the same images.
  await page.getByRole("button", { name: "Make reference images" }).click();
  const fromStrip = makeQuestion(page, "reference images");
  await expect(fromStrip.getByRole("list", { name: "It makes" }).getByRole("listitem")).toHaveCount(2);
  await expect(fromStrip).toContainText("Each is a job of its own, so one that fails doesn't stop the others.");
  await fromStrip.getByRole("button", { name: "Make 2" }).click();
  await expect(page.getByRole("button", { name: "Making the reference images…" })).toBeDisabled();
  expect((await imageJobs()).map((job: { asset_id: string }) => job.asset_id)).toEqual(["lighthouse", "mara"]);
});

/** Leaves the scene's page for the project's by its link, and comes Back to it as the browser kept it. */
async function backToScene(page: Page, meanwhile: () => Promise<unknown>) {
  await page.getByRole("link", { name: /Night Signal/ }).first().click();
  await expect(page).toHaveURL("/projects/night-signal");
  await meanwhile();
  await page.goBack();
  await expect(page).toHaveURL(/scenes\/1$/);
}

test("reference images made since the page was loaded aren't made again from it", async ({ page, request }) => {
  const call = await project(request, { scripted: true });
  await openScene(page);
  await expect(page.getByRole("button", { name: "Make the reference images" })).toBeVisible();
  await backToScene(page, () => makeReferences(call, request));

  // The page is as it was left, and still offers them.
  await page.getByRole("button", { name: "Make the reference images" }).click();
  await agreeToMake(page, "the reference images");
  await expect(page.getByRole("button", { name: "Make the reference images" })).toHaveCount(0);
  await expect(stripStep(page, "Reference images")).toContainText("2/2");
  const images = (await apiState(request)).jobs.filter((job: { kind: string }) => job.kind === "generate_asset");
  expect(images.map((job: { status: string }) => job.status)).toEqual(["succeeded", "succeeded"]);
});

test("reference images aren't made with another model than the page said", async ({ page, request }) => {
  const call = await project(request, { scripted: true });
  await openScene(page);
  await call("PUT", "/projects/night-signal/models/reference_image", { data: { platform: "fake", model_id: "fake-image-wide" } });
  await page.getByRole("button", { name: "Make reference images" }).click();
  await agreeToMake(page, "reference images");

  await expect(stripStep(page, "Reference images").getByRole("alert")).toHaveText(
    "The model was changed to fake/fake-image-wide since, so nothing was made. Look again at what it costs.",
  );
  await page.getByRole("button", { name: "Make reference images" }).click();
  await expect(makeQuestion(page, "reference images")).toContainText("with fake/fake-image-wide:");
  expect((await apiState(request)).jobs.some((job: { kind: string }) => job.kind === "generate_asset")).toBe(false);
});

test("a page that's old makes only what it listed, though more of the step went out of date since", async ({ page, request }) => {
  const call = await producedThenSwitched(request);
  await changeKeyframe(call, "shot_01");
  await moveJobs(request, "finish");
  await openScene(page);
  const make = page.getByRole("button", { name: "Make video" });
  await expect(make).toHaveAttribute("title", /^Make the one video/);
  await backToScene(page, async () => {
    await changeKeyframe(call, "shot_02");
    await moveJobs(request, "finish");
  });

  await make.click();
  await expect(makeQuestion(page, "video").getByRole("listitem")).toHaveText(["Shot 1 about $0.80"]);
  await agreeToMake(page, "video");
  await expect(jobsBar(page)).toContainText("Video · Scene 1, Shot 1");
  await moveJobs(request, "finish");
  await expect(make).toHaveAttribute("title", /^Make the one video/);
  expect(await videoTakes(request)).toEqual([[2, 2], [1, 1]]);
});

test("a step that was free isn't made with a model that costs, chosen since the page was loaded", async ({ page, request }) => {
  await resetApi(request, { free: ["fake/fake-video"] });
  const call = await project(request, { scripted: true });
  await call("POST", "/projects/night-signal/scenes/1/jobs", { data: { step: "voice" } });
  await moveJobs(request, "finish");
  await makeReferences(call, request);
  await call("POST", "/projects/night-signal/scenes/1/jobs", { data: { step: "keyframe" } });
  await moveJobs(request, "finish");
  await call("PUT", "/settings/keys/keyed", { data: { key: "good-key-1234" } });
  await openScene(page);
  const make = page.getByRole("button", { name: "Make video" });
  await expect(make).toHaveAttribute("title", "Make the 2 video that can be made now");
  await call("PUT", "/projects/night-signal/models/video", { data: KEYED });

  // Free as the page has it, so it doesn't ask, but its job is held to the model that was.
  await make.click();
  await expect(jobsBar(page)).toContainText("Video ×2 · Scene 1");
  await moveJobs(request, "finish");
  await expect(failedLine(page)).toHaveText(
    "Video ×2 · Scene 1 failed: Video is made with keyed/keyed-video now, so nothing more was made with fake/fake-video",
  );
  await expect(make).toHaveAttribute("title", "Make the 2 video that can be made now, about $1.60");
  await make.click();
  await expect(makeQuestion(page, "video")).toContainText("This makes one take of each, with keyed/keyed-video:");
});

test("a step's question names the model only of what calls it", async ({ page, request }) => {
  const call = await project(request, { scripted: true });
  const script = await call("GET", "/projects/night-signal/scenes/1/script");
  Object.assign(script.shots[1], { match_shot: "shot_01", crop: true });
  await call("PUT", "/projects/night-signal/scenes/1/script", { data: script });
  await makeReferences(call, request);
  await openScene(page);

  await page.getByRole("button", { name: "Make keyframe" }).click();
  const question = makeQuestion(page, "keyframe");
  await expect(question).toContainText("This makes one take of each, and calls fake/fake-image for what costs:");
  await expect(question.getByRole("listitem")).toHaveText(["Shot 1 about $0.04", "Shot 2 costs nothing"]);
});

test("a price that's known only in part is said to be", async ({ page, request }) => {
  const gap = "Music leaves out its seconds until a take has been made with fake/fake-music";
  await resetApi(request, { gaps: { music: gap } });
  const call = await project(request, { scripted: true });
  await call("POST", "/projects/night-signal/scenes/1/jobs", { data: { step: "voice" } });
  await moveJobs(request, "finish");
  await openScene(page);

  const make = page.getByRole("button", { name: "Make music" });
  await expect(make).toHaveAttribute("title", "Make the one music that can be made now, at least $0.10");
  await make.click();
  const question = makeQuestion(page, "music");
  await expect(question.getByRole("listitem")).toHaveText(["Music at least $0.10"]);
  await expect(question).toContainText(`${gap}.`);
  await question.getByRole("button", { name: "Not now" }).click();
  await questionGone(page, "music");

  // Of all that a run may come to, what isn't known makes it neither the least nor the most.
  await page.getByRole("button", { name: "Make the reference images" }).click();
  await agreeToMake(page, "the reference images");
  await expect(page.getByRole("button", { name: "Making the reference images…" })).toBeDisabled();
  await page.getByRole("button", { name: "Run scene" }).click();
  const run = page.getByRole("dialog", { name: "Run scene 1?" });
  await expect(run.getByRole("radio", { name: "Everything but the videos up to about $0.20, plus what isn't known" })).toBeChecked();
  await expect(run).toContainText("That's at least $0.12, at one take of each.");
  await expect(run).toContainText("That's about $0.08 more, if it makes all of them.");
});

test("a step's question says when a take in use is up to date though another one failed", async ({ page, request }) => {
  const call = await project(request, { scripted: true });
  await produceScene(call, request);
  await call("POST", "/projects/night-signal/scenes/1/jobs", { data: { action: "redo", step: "video", shot: "shot_01" } });
  await moveJobs(request, "fail", "The video model is down");
  await openScene(page);
  await page.getByRole("button", { name: "Make video" }).click();
  await expect(makeQuestion(page, "video")).toContainText(
    "Only another take of it failed: the one in use is up to date. The new take is used once it's made, and the one there " +
      "is now is kept. To keep the one there is, which costs nothing, press \"Keep as it is\" in its takes.",
  );
});

test("a take of what a run leaves out can't be changed until the run is done", async ({ page, request }) => {
  const call = await project(request, { scripted: true });
  await produceScene(call, request);
  await call("POST", "/projects/night-signal/characters", { data: { name: "Kane", description: "A captain" } });
  const script = await call("GET", "/projects/night-signal/scenes/1/script");
  Object.assign(script.shots[1], { visual: "Mara and Kane look up", characters: ["mara", "kane"] });
  await call("PUT", "/projects/night-signal/scenes/1/script", { data: script });
  await call("POST", "/projects/night-signal/scenes/1/jobs", { data: { action: "run_all" } });
  await moveJobs(request, "start");
  await openScene(page);
  await shots(page).nth(2).getByRole("link", { name: "Keyframe: Waiting" }).click();
  await drawer(page).getByLabel(/Change take 1/).fill("Remove the water drops");

  // The run would go on from the changed keyframe to the video, which it said it leaves out.
  const change = drawer(page).getByRole("button", { name: "Change take 1" });
  await expect(change).toBeDisabled();
  await expect(change).toHaveAttribute("title", /^Wait until the run that leaves it out is done/);
  await moveJobs(request, "finish");
  await expect(change).toBeEnabled();
});

test("a failed job says why, and stopping cancels what waits", async ({ page, request }) => {
  await project(request, { scripted: true });
  const call = await asAlice(request);
  await call("POST", "/projects/night-signal/scenes/1/jobs", { data: { step: "voice" } });
  await call("POST", "/projects/night-signal/scenes/1/jobs", { data: { step: "keyframe" } });
  await openScene(page);
  await expect(jobsBar(page)).toContainText("1 more queued");

  // The job is of every voice, so the bar says which it failed at.
  await moveJobs(request, "fail", "The speech model is down");
  await expect(failedLine(page)).toHaveText("Voice · Scene 1 failed at Shot 1: The speech model is down");
  await jobsBar(page).getByRole("button", { name: "Stop" }).click();
  await expect(jobsBar(page).getByRole("button", { name: "Stop" })).toBeHidden();
  await jobsBar(page).getByRole("button", { name: "Dismiss" }).click();
  await expect(jobsBar(page)).toBeHidden();
  expect((await apiState(request)).jobs.map((job: { status: string }) => job.status)).toEqual([
    "succeeded",
    "failed",
    "cancelled",
  ]);
});

test("a scene's run that fails says at which of its outputs", async ({ page, request }) => {
  const call = await project(request, { scripted: true });
  await call("POST", "/projects/night-signal/scenes/1/jobs", { data: { action: "run_all" } });
  await moveJobs(request, "start");
  await openScene(page);
  await expect(jobsBar(page)).toContainText("Voice · Scene 1, Shot 1");

  // The bar's words for the job name the scene alone, so the step and the shot follow.
  await moveJobs(request, "fail", "The speech model is down");
  await expect(failedLine(page)).toHaveText("Everything in Scene 1 failed at Voice · Shot 1: The speech model is down");
});

test("a reference image's job and the film's say what failed once", async ({ page, request }) => {
  const call = await project(request, { scripted: true });
  await produceScene(call, request);
  await call("POST", "/projects/night-signal/assets/character/mara/jobs");
  await moveJobs(request, "start");
  await openScene(page);
  await expect(jobsBar(page)).toContainText("Reference images · mara");

  await moveJobs(request, "fail", "The image model is down");
  await expect(failedLine(page)).toHaveText("Reference images · mara failed: The image model is down");
  const image = (await apiState(request)).jobs.at(-1);
  expect(image.error).toBe("Reference images failed for character Mara: The image model is down");
  await jobsBar(page).getByRole("button", { name: "Dismiss" }).click();

  // The film's job makes its captions first, which the bar's word for the job doesn't say.
  await page.goto("/projects/night-signal");
  const film = page.getByRole("region", { name: "The whole film", exact: true });
  await film.getByRole("button", { name: "Make the film" }).click();
  await expect(jobsBar(page)).toContainText("Film");
  const why = "Scene 1's length isn't known; put it together again";
  await moveJobs(request, "fail", why);
  await expect(failedLine(page)).toHaveText(`Film failed at Film subtitles: ${why}`);
  expect((await apiState(request)).jobs.at(-1).error).toBe(`Film subtitles failed for the whole film: ${why}`);
});

// Where a page's checks of its jobs go; its "Stop" goes to another address under /live/.
const CHECKS = /\/live\/[^/]+\?seen=/;

test("a job the API can't tell of doesn't hold up the others, and says why it failed once it can", async ({ page, request }) => {
  await project(request, { scripted: true });
  const call = await asAlice(request);
  const voice = await call("POST", "/projects/night-signal/scenes/1/jobs", { data: { step: "voice" } });
  await call("POST", "/projects/night-signal/scenes/1/jobs", { data: { step: "keyframe" } });
  // The checks answer as they do while the API can't say how the voice job ended.
  await page.route(CHECKS, async (route) => {
    const response = await route.fetch();
    const live = await response.json();
    const finished = live.finished.filter((job: { id: number }) => job.id !== voice.id);
    const unanswered = finished.length < live.finished.length ? [voice.id] : [];
    await route.fulfill({ response, json: { ...live, finished, unanswered } });
  });
  await openScene(page);
  await expect(jobsBar(page)).toContainText("1 more queued");

  // What loads the page again: a refresh asks for it with the rsc header (the pages its links lead to, fetched ahead,
  // don't count).
  const loads: string[] = [];
  page.on("request", (each) => {
    if (each.headers().rsc && !each.headers()["next-router-prefetch"]) loads.push(each.url());
  });
  const check = () => page.waitForRequest((each) => each.url().includes("/live/"));
  await moveJobs(request, "fail", "The speech model is down");
  await expect(jobsBar(page)).toContainText("Keyframe · Scene 1 · waiting for a worker to start it");
  await expect(jobsBar(page).getByRole("alert")).toHaveCount(0);
  // The voice job leaving the unfinished ones is news, once: the page is loaded again for it, which also shows that
  // a load would be seen here.
  await expect.poll(() => loads.length).toBeGreaterThan(0);
  // While the API can't say how it ended, a check hears nothing new, so the page isn't loaded again from one check to
  // the next.
  await check();
  loads.length = 0;
  await check();
  expect(loads).toEqual([]);
  await jobsBar(page).getByRole("button", { name: "Stop" }).click();
  await expect(jobsBar(page)).toBeHidden();

  // The page still asks about it, with no bar.
  await page.unroute(CHECKS);
  await expect(jobsBar(page).getByRole("alert")).toContainText("failed at Shot 1: The speech model is down");
});

// What the jobs bar says in place of the jobs once a check of them is refused.
const SESSION_ENDED = "Your session has ended, so the jobs aren't followed here any more.";
const jobsChecked = (page: Page) => page.waitForResponse(CHECKS);
// The person comes back to the window, as from another tab.
const comeBackTo = (page: Page) => page.evaluate(() => window.dispatchEvent(new Event("focus")));
// The next check of the jobs fails for another reason than the session, once, as when the API is down for a moment.
const failNextCheck = (page: Page) =>
  page.route("**/live/**", (route) => route.fulfill({ status: 500, body: "Internal Server Error" }), { times: 1 });

test("the jobs bar says that the session has ended and asks no more, until it's logged in again elsewhere", async ({
  page,
  context,
  request,
}) => {
  const call = await project(request, { scripted: true });
  await call("POST", "/projects/night-signal/scenes/1/jobs", { data: { step: "voice" } });
  // The page's clock is held still further on, so the time its checks would wait is exactly what the test lets pass.
  const start = new Date("2026-12-06T10:00:00Z");
  await page.clock.install({ time: start });
  await openScene(page);
  await expect(jobsBar(page)).toContainText("Voice · Scene 1");

  await endSession(context, request);
  const ended = jobsBar(page).getByRole("alert");
  await expect(ended).toHaveText(SESSION_ENDED);
  await expect(jobsBar(page).getByRole("button", { name: "Stop" })).toHaveCount(0);
  await expect(jobsBar(page)).not.toContainText("Voice · Scene 1");
  // It doesn't leave by itself: the page may hold what isn't saved.
  await expect(page).toHaveURL("/projects/night-signal/scenes/1");

  // Nothing is asked on the clock: no check waits for its time, now or after one that's refused again, so the only
  // ones made are those that coming back to the page brings.
  const checks: string[] = [];
  page.on("request", (each) => {
    if (each.url().includes("/live/")) checks.push(each.url());
  });
  await page.clock.pauseAt(new Date(start.getTime() + 3_600_000));
  await page.clock.runFor(10_000);
  const refused = jobsChecked(page);
  await comeBackTo(page);
  expect((await refused).status()).toBe(401);
  expect(checks).toHaveLength(1);
  await page.clock.runFor(10_000);
  // The page being shown again brings one too: all that tells of coming back where the window gets no focus.
  expect(await page.evaluate(() => document.visibilityState)).toBe("visible");
  const refusedAgain = jobsChecked(page);
  await page.evaluate(() => document.dispatchEvent(new Event("visibilitychange")));
  expect((await refusedAgain).status()).toBe(401);
  expect(checks).toHaveLength(2);
  await page.clock.runFor(10_000);
  // Coming back five times at once is one check, and one more after it for those that came while it was under way.
  const answers: number[] = [];
  page.on("response", (each) => {
    if (each.url().includes("/live/")) answers.push(each.status());
  });
  await page.evaluate(() => {
    for (let times = 0; times < 5; times++) window.dispatchEvent(new Event("focus"));
  });
  await expect.poll(() => answers).toEqual([401, 401]);
  await page.clock.runFor(10_000);
  expect(checks).toHaveLength(4);
  await page.clock.resume();

  // Logged in again in another tab, the next check on coming back is answered, and the jobs are followed as before.
  const other = await context.newPage();
  await logIn(other, "alice", ALICE_PASSWORD);
  await expect(other).toHaveURL("/");
  const answered = jobsChecked(page);
  await comeBackTo(page);
  expect((await answered).status()).toBe(200);
  expect(checks).toHaveLength(5);
  await expect(jobsBar(page)).toContainText("Voice · Scene 1");
  await expect(ended).toHaveCount(0);
  await moveJobs(request, "finish");
  await expect(jobsBar(page)).toBeHidden();
});

test("the jobs bar asks again by itself when the check on coming back got no answer", async ({
  page,
  context,
  request,
}) => {
  const call = await project(request, { scripted: true });
  await call("POST", "/projects/night-signal/scenes/1/jobs", { data: { step: "voice" } });
  await openScene(page);
  await expect(jobsBar(page)).toContainText("Voice · Scene 1");
  await endSession(context, request);
  const ended = jobsBar(page).getByRole("alert");
  await expect(ended).toHaveText(SESSION_ENDED);
  const other = await context.newPage();
  await logIn(other, "alice", ALICE_PASSWORD);
  await expect(other).toHaveURL("/");

  // The check that coming back brings gets no answer about the session.
  await failNextCheck(page);
  const unanswered = jobsChecked(page);
  await comeBackTo(page);
  expect((await unanswered).status()).toBe(500);
  // Nobody comes back a second time: the next check comes with the clock, and is answered.
  expect((await jobsChecked(page)).status()).toBe(200);
  await expect(jobsBar(page)).toContainText("Voice · Scene 1");
  await expect(ended).toHaveCount(0);
  await moveJobs(request, "finish");
  await expect(jobsBar(page)).toBeHidden();
});

test("the jobs bar says so when the session's cookie is gone too, and leads to the login page", async ({
  page,
  context,
  request,
}) => {
  const call = await project(request, { scripted: true });
  await call("POST", "/projects/night-signal/scenes/1/jobs", { data: { step: "voice" } });
  await logIn(page, "alice", ALICE_PASSWORD);
  await expect(page).toHaveURL("/");
  await page.goto("/projects/night-signal");
  await expect(jobsBar(page)).toContainText("Voice · Scene 1");
  // A check is answered first, so the page is at rest: the cookie doesn't go while its links are being fetched ahead.
  await jobsChecked(page);

  // As when the cookie expires: a guest's does with the guest.
  await context.clearCookies();
  await expect(jobsBar(page).getByRole("alert")).toHaveText(SESSION_ENDED);
  await expect(page).toHaveURL("/projects/night-signal");
  await jobsBar(page).getByRole("link", { name: "Log in again" }).click();
  await expect(page).toHaveURL("/login");
  await expect(page.getByRole("button", { name: "Log in" })).toBeVisible();
});

test("stopping passes over a job that was stopped with its scene, and stops the rest", async ({ page, request }) => {
  const call = await project(request, { scripted: true });
  await call("POST", "/projects/night-signal/scenes", { data: { direction: "The ship answers" } });
  // The one that's stopped with its scene is asked between the other two.
  await call("POST", "/projects/night-signal/scenes/1/jobs", { data: { step: "voice" } });
  await call("POST", "/projects/night-signal/scenes/2/jobs", { data: { step: "script" } });
  await call("POST", "/projects/night-signal/scenes/1/jobs", { data: { step: "keyframe" } });
  await moveJobs(request, "start");
  // No check gets through, so the bar still lists the job that was stopped when it's asked to stop.
  await page.route(CHECKS, (route) => route.abort());
  await openScene(page);
  await expect(jobsBar(page)).toContainText("Voice · Scene 1, Shot 1 · 2 more queued");

  // Deleted elsewhere, the scene has its queued job stopped.
  await call("DELETE", "/projects/night-signal/scenes/2");
  await jobsBar(page).getByRole("button", { name: "Stop" }).click();
  // The voice being made goes on to its end, so the bar stays, and says nothing of the job that had nothing to stop.
  await expect(jobsBar(page).getByRole("button", { name: "Stopping once these finish…" })).toBeDisabled();
  await expect(jobsBar(page).getByRole("alert")).toHaveCount(0);
  // The scene's job was stopped already, the voice was asked, and so was the keyframe, listed after that one.
  type Asked = { scene: number; step: string; status: string; cancel_requested: boolean };
  const jobs: Asked[] = (await apiState(request)).jobs;
  expect(jobs.map((job) => [job.scene, job.step, job.status, job.cancel_requested])).toEqual([
    [1, "script", "succeeded", false],
    [1, "voice", "running", true],
    [2, "script", "cancelled", false],
    [1, "keyframe", "cancelled", false],
  ]);
});

/** Has the fake API fail the next cancel of each of the jobs, as when the API itself fails. */
async function failCancels(request: APIRequestContext, jobs: { id: number }[]) {
  for (const job of jobs) {
    // A fake API left running from before it could do this would answer 404, and "Stop" would then just work.
    const response = await request.post(`${API_URL}/__fail-cancel/${job.id}`);
    expect(response.ok(), `fail the cancel of job ${job.id}`).toBe(true);
  }
}

test('a "Stop" the API fails to answer for one job keeps the page, says how many, and can be asked again', async ({
  page,
  request,
}) => {
  const call = await project(request, { scripted: true });
  const voice = await call("POST", "/projects/night-signal/scenes/1/jobs", { data: { step: "voice" } });
  await call("POST", "/projects/night-signal/scenes/1/jobs", { data: { step: "keyframe" } });
  await openScene(page);
  await expect(jobsBar(page)).toContainText("1 more queued");
  const statuses = async () => (await apiState(request)).jobs.map((job: { status: string }) => job.status);

  // The API fails once, at the voice job, which is asked first.
  await failCancels(request, [voice]);
  const stop = jobsBar(page).getByRole("button", { name: "Stop" });
  const told = jobsBar(page).getByRole("alert");
  await stop.click();
  await expect(told).toHaveText("1 of 2 jobs couldn't be asked to stop. Try again in a moment.");
  // Still the scene's page, not the error page.
  await expect(page).toHaveURL("/projects/night-signal/scenes/1");
  await expect(page.getByRole("heading", { name: "Mara hears the signal", level: 1 })).toBeVisible();
  // The keyframe job, asked after it, was stopped; the next check lists the voice job alone, which goes on.
  expect(await statuses()).toEqual(["succeeded", "queued", "cancelled"]);
  await expect(jobsBar(page)).toContainText("Voice · Scene 1 · waiting for a worker to start it");
  await expect(jobsBar(page)).not.toContainText("more queued");
  await expect(told).toHaveCount(1);

  // Asked again, the API answers.
  await expect(stop).toBeEnabled();
  await stop.click();
  await expect(jobsBar(page)).toBeHidden();
  expect(await statuses()).toEqual(["succeeded", "cancelled", "cancelled"]);
});

test('a "Stop" the API answers for no job says so, and doesn\'t load the page again for it', async ({
  page,
  request,
}) => {
  const call = await project(request, { scripted: true });
  const voice = await call("POST", "/projects/night-signal/scenes/1/jobs", { data: { step: "voice" } });
  const keyframe = await call("POST", "/projects/night-signal/scenes/1/jobs", { data: { step: "keyframe" } });
  await moveJobs(request, "start");
  await openScene(page);
  await expect(jobsBar(page)).toContainText("Voice · Scene 1, Shot 1 · 1 more queued");
  // The two jobs, after the script's: how each stands, and whether it was asked to stop.
  type Asked = { status: string; cancel_requested: boolean };
  const asked = async (): Promise<[string, boolean][]> =>
    (await apiState(request)).jobs.slice(1).map((job: Asked) => [job.status, job.cancel_requested]);
  // A check is answered first, so the page is at rest.
  await jobsChecked(page);
  await failCancels(request, [voice, keyframe]);

  // What loads the page again, as above.
  const loads: string[] = [];
  page.on("request", (each) => {
    if (each.headers().rsc && !each.headers()["next-router-prefetch"]) loads.push(each.url());
  });
  const stop = jobsBar(page).getByRole("button", { name: "Stop" });
  const told = jobsBar(page).getByRole("alert");
  await stop.click();
  await expect(told).toHaveText("The jobs couldn't be asked to stop. Try again in a moment.");
  // The API may fail the page's reads too, so the page isn't loaded again: the checks go on, and tell nothing new.
  await jobsChecked(page);
  expect(loads).toEqual([]);
  await expect(page).toHaveURL("/projects/night-signal/scenes/1");
  await expect(jobsBar(page)).toContainText("Voice · Scene 1, Shot 1 · 1 more queued");
  expect(await asked()).toEqual([
    ["running", false],
    ["queued", false],
  ]);

  // Asked again, the API answers for both: the voice being made goes on to its end, so the bar stays, and no longer
  // says what couldn't be done.
  await stop.click();
  await expect(jobsBar(page).getByRole("button", { name: "Stopping once these finish…" })).toBeDisabled();
  await expect(told).toHaveCount(0);
  expect(await asked()).toEqual([
    ["running", true],
    ["cancelled", false],
  ]);
});

test('"Stop" can\'t be asked twice while the page hasn\'t heard that the jobs were asked', async ({ page, request }) => {
  const call = await project(request, { scripted: true });
  await call("POST", "/projects/night-signal/scenes/1/jobs", { data: { step: "voice" } });
  await moveJobs(request, "start");
  await openScene(page);
  await expect(jobsBar(page)).toContainText("Voice · Scene 1, Shot 1");
  // No check tells the page, and the answer to "Stop" waits.
  await page.route(CHECKS, (route) => route.abort());
  let answer = () => {};
  const held = new Promise<void>((resolve) => (answer = resolve));
  await page.route(/\/live\/[^/]+\/stop/, async (route) => {
    await held;
    await route.continue();
  });
  await jobsBar(page).getByRole("button", { name: "Stop" }).click();
  await expect(jobsBar(page).getByRole("button", { name: "Stopping…" })).toBeDisabled();
  answer();
  await page.unroute(CHECKS);
  await expect(jobsBar(page).getByRole("button", { name: "Stopping once these finish…" })).toBeDisabled();
});

test('a "Stop" that doesn\'t reach the client\'s server says so, and can be asked again', async ({ page, request }) => {
  const call = await project(request, { scripted: true });
  await call("POST", "/projects/night-signal/scenes/1/jobs", { data: { step: "voice" } });
  await openScene(page);
  await expect(jobsBar(page)).toContainText("Voice · Scene 1");

  await page.route(/\/live\/[^/]+\/stop/, (route) => route.abort(), { times: 1 });
  const stop = jobsBar(page).getByRole("button", { name: "Stop" });
  await stop.click();
  const told = jobsBar(page).getByRole("alert");
  await expect(told).toHaveText("The job couldn't be asked to stop. Try again in a moment.");
  // Still the scene's page, not the error page.
  await expect(page.getByRole("heading", { name: "Mara hears the signal", level: 1 })).toBeVisible();

  await stop.click();
  await expect(jobsBar(page)).toBeHidden();
  expect((await apiState(request)).jobs.at(-1).status).toBe("cancelled");
});

test('what a "Stop" couldn\'t do isn\'t said beside the session\'s end', async ({ page, context, request }) => {
  const call = await project(request, { scripted: true });
  const voice = await call("POST", "/projects/night-signal/scenes/1/jobs", { data: { step: "voice" } });
  await openScene(page);
  await expect(jobsBar(page)).toContainText("Voice · Scene 1");
  await failCancels(request, [voice]);
  await jobsBar(page).getByRole("button", { name: "Stop" }).click();
  const told = jobsBar(page).getByRole("alert");
  await expect(told).toHaveText("The job couldn't be asked to stop. Try again in a moment.");

  // The next check is refused: another "Stop" would be too, so the bar says that alone.
  await endSession(context, request);
  await expect(told).toHaveText(SESSION_ENDED);
});

test('what a "Stop" couldn\'t do is no longer said once its job is stopped elsewhere', async ({ page, request }) => {
  const call = await project(request, { scripted: true });
  const voice = await call("POST", "/projects/night-signal/scenes/1/jobs", { data: { step: "voice" } });
  await moveJobs(request, "start");
  await openScene(page);
  await expect(jobsBar(page)).toContainText("Voice · Scene 1, Shot 1");
  await failCancels(request, [voice]);
  await jobsBar(page).getByRole("button", { name: "Stop" }).click();
  const told = jobsBar(page).getByRole("alert");
  await expect(told).toHaveText("The job couldn't be asked to stop. Try again in a moment.");

  // Asked to stop elsewhere, as from another tab. The voice being made goes on to its end, so the next check still
  // lists the job and the bar stays: there's nothing left for "Stop" to ask, so nothing is said of the one that failed.
  await call("POST", `/jobs/${voice.id}/cancel`);
  await expect(jobsBar(page).getByRole("button", { name: "Stopping once these finish…" })).toBeDisabled();
  await expect(told).toHaveCount(0);
  const [job] = (await apiState(request)).jobs.slice(-1);
  expect([job.status, job.cancel_requested]).toEqual(["running", true]);
});

test('what a "Stop" couldn\'t do isn\'t said again of the next job', async ({ page, request }) => {
  const call = await project(request, { scripted: true });
  const voice = await call("POST", "/projects/night-signal/scenes/1/jobs", { data: { step: "voice" } });
  await openScene(page);
  await expect(jobsBar(page)).toContainText("Voice · Scene 1");
  await failCancels(request, [voice]);
  await jobsBar(page).getByRole("button", { name: "Stop" }).click();
  const told = jobsBar(page).getByRole("alert");
  await expect(told).toHaveText("The job couldn't be asked to stop. Try again in a moment.");

  // The job goes on to its end, and the bar goes with it.
  await moveJobs(request, "finish");
  await expect(jobsBar(page)).toBeHidden();
  // Another is queued from the page, which isn't opened afresh for it: the bar that comes back is the one that said so,
  // now with the new job alone, which that "Stop" wasn't for.
  await page.getByRole("navigation", { name: "Steps" }).getByRole("button", { name: "Make sound effects" }).click();
  await agreeToMake(page, "sound effects");
  await expect(jobsBar(page)).toContainText("Sound effects · Scene 1, Shot 1, Effect 1 · waiting for a worker to start it");
  await expect(told).toHaveCount(0);
  await expect(jobsBar(page).getByRole("button", { name: "Stop" })).toBeEnabled();
});

test("stopping a run shows what it hasn't started as it stands, to be made again", async ({ page, request }) => {
  const call = await project(request, { scripted: true });
  await call("POST", "/projects/night-signal/scenes/1/jobs", { data: { action: "run_all" } });
  await moveJobs(request, "start");
  await openScene(page);
  const strip = page.getByRole("navigation", { name: "Steps" });
  const voice = strip.getByRole("listitem").filter({ hasText: "Voice" });
  const make = voice.getByRole("button", { name: "Make voice" });
  const effects = strip.getByRole("listitem").filter({ hasText: "Sound effects" });
  await expect(jobsBar(page)).toContainText("Voice · Scene 1, Shot 1");
  await expect(shots(page).nth(1).getByRole("link", { name: "Voice: Making…" })).toBeVisible();
  await expect(shots(page).nth(2).getByRole("link", { name: "Voice: Queued" })).toBeVisible();
  await expect(effects).toContainText("Queued");
  // The run has both voices, so there's none to make.
  await expect(make).toHaveCount(0);

  await jobsBar(page).getByRole("button", { name: "Stop" }).click();
  await expect(jobsBar(page).getByRole("button", { name: "Stopping once these finish…" })).toBeDisabled();
  // It finishes the voice it's making and starts nothing more, so the other can be queued again.
  await expect(shots(page).nth(1).getByRole("link", { name: "Voice: Making…" })).toBeVisible();
  await expect(shots(page).nth(2).getByRole("link", { name: "Voice: Not made yet" })).toBeVisible();
  // The sound effect waits for the voice, with no job to go on to it.
  await expect(effects).toContainText("Waiting");
  await expect(make).toHaveAttribute("title", "Make the one voice that can be made now, about $0.01");
  await make.click();
  await agreeToMake(page, "voice");
  // The click returns before the page queues the job, so the jobs are only moved on once the page shows it.
  await expect(jobsBar(page)).toContainText("Voice · Scene 1, Shot 1 · 1 more queued");
  await expect(shots(page).nth(2).getByRole("link", { name: "Voice: Queued" })).toBeVisible();
  // The new job can be stopped too, though the run was asked to already.
  await expect(jobsBar(page).getByRole("button", { name: "Stop" })).toBeEnabled();

  // The run ends having made the one voice, and the new job makes the other.
  await moveJobs(request, "finish");
  await expect(jobsBar(page)).toContainText("Voice · Scene 1, Shot 2 · waiting for a worker to start it");
  await expect(voice).toContainText("1/2");
  await moveJobs(request, "finish");
  await expect(jobsBar(page)).toBeHidden();
  await expect(voice).toContainText("2/2");
  // The new job is of the one voice the button counted, not of the step, which would take in the run's voice too.
  const jobs = (await apiState(request)).jobs.slice(-2);
  expect(
    jobs.map((job: RunJob) => [job.kind, job.step, shotsOf(job), job.status, job.progress.length]),
  ).toEqual([["run_all", null, null, "cancelled", 1], ["run", "voice", ["shot_02"], "succeeded", 1]]);
});

test("a job that failed before the page was loaded again still says why", async ({ page, request }) => {
  await project(request, { scripted: true });
  // No check gets through, so only the page itself can say that the job is gone.
  await page.route("**/live/**", (route) => route.abort());
  await openScene(page);
  await page.getByRole("navigation", { name: "Steps" }).getByRole("button", { name: "Make voice" }).click();
  await agreeToMake(page, "voice");
  await expect(jobsBar(page)).toContainText("Voice ×2 · Scene 1");
  await moveJobs(request, "fail", "The speech model is down");

  // Opening a take loads the page again, now without the job.
  await shots(page).nth(1).getByRole("link", { name: /^Keyframe/ }).click();
  await expect(drawer(page)).toBeVisible();
  await expect(jobsBar(page)).toBeHidden();
  await page.unroute("**/live/**");
  const alert = jobsBar(page).getByRole("alert");
  await expect(alert).toHaveCount(1);
  await expect(alert).toContainText("failed at Shot 1: The speech model is down");

  // The bar can't be used behind the panel.
  await page.keyboard.press("Escape");
  await expect(drawer(page)).toHaveCount(0);
  await expect(alert).toHaveCount(1);
  await jobsBar(page).getByRole("button", { name: "Dismiss" }).click();
  await expect(jobsBar(page)).toBeHidden();
  await page.reload();
  await expect(shots(page).nth(1).getByRole("link", { name: /^Voice: Failed/ })).toBeVisible();
  await expect(jobsBar(page)).toBeHidden();
});

test("a change refused before the page is loaded again says why", async ({ page, request }) => {
  const call = await project(request, { scripted: true });
  await produceScene(call, request);
  await openScene(page);
  await shots(page).nth(2).getByRole("link", { name: "Keyframe: Done, take 1" }).click();
  const words = drawer(page).getByLabel(/Change take 1/);
  await words.fill("Remove the water drops");

  // The job has failed before the browser hears that it was queued.
  const refusal = "The image model's limit for the day is used up";
  await page.route((url) => url.pathname.endsWith("/scenes/1"), async (route) => {
    if (route.request().method() !== "POST") return route.fallback();
    const response = await route.fetch();
    await moveJobs(request, "fail", refusal);
    await route.fulfill({ response });
  });
  await drawer(page).getByRole("button", { name: "Change take 1" }).click();

  const alert = jobsBar(page).getByRole("alert");
  await expect(alert).toHaveCount(1);
  await expect(failedLine(page)).toHaveText(`Change of keyframe take 1 · Scene 1, Shot 2 failed: ${refusal}`);
  // The output is as it was, so nothing else says it; the change was queued, so its words are gone.
  await expect(drawer(page)).not.toContainText(refusal);
  await expect(words).toHaveValue("");
  const job = (await apiState(request)).jobs.at(-1);
  expect([job.kind, job.status, job.change]).toEqual(["change_take", "failed", "Remove the water drops"]);
  // The API's sentence names the take and the keyframe again, which the bar leaves to its own words.
  expect(job.error).toBe(`Changing take 1 of the keyframe for scene 1, Shot 2 failed: ${refusal}`);
});

test("the take in use is kept when making another fails", async ({ page, request }) => {
  const call = await project(request, { scripted: true });
  await call("POST", "/projects/night-signal/scenes/1/jobs", { data: { step: "voice" } });
  await moveJobs(request, "finish");
  await call("POST", "/projects/night-signal/scenes/1/jobs", { data: { action: "redo", step: "voice", shot: "shot_01" } });
  await moveJobs(request, "fail", "The speech model is down");
  await openScene(page);

  await shots(page).nth(1).getByRole("link", { name: "Voice: Failed, take 1" }).click();
  await expect(drawer(page)).toContainText("The speech model is down");
  const keep = drawer(page).getByRole("button", { name: "Keep as it is" });
  await expect(keep).toHaveAttribute("title", "Keep the take in use instead of making another, even if what it was made from changed");
  const { length } = (await apiState(request)).jobs;
  await keep.click();

  await expect(keep).toHaveCount(0);
  await expect(drawer(page)).not.toContainText("The speech model is down");
  await page.keyboard.press("Escape");
  await expect(shots(page).nth(1).getByRole("link", { name: "Voice: Done, take 1" })).toBeVisible();
  expect((await apiState(request)).jobs).toHaveLength(length);
});

test("a running job holds back deleting the scene it makes in, not other edits, and a scene can be deleted after", async ({ page, request }) => {
  await project(request, { scripted: true });
  const call = await asAlice(request);
  await call("POST", "/projects/night-signal/scenes/1/jobs", { data: { step: "voice" } });
  await moveJobs(request, "start");
  await openScene(page);
  const remove = page.getByRole("button", { name: "Delete" });
  await expect(remove).toBeDisabled();
  await expect(remove).toHaveAttribute("title", "Wait until what's being made in it is done");
  // The direction isn't what it's making, so it can be changed meanwhile.
  await page.getByRole("button", { name: "Change direction" }).click();
  await expect(page.getByRole("button", { name: "Save direction" })).toBeEnabled();
  await page.getByRole("button", { name: "Cancel" }).click();

  await moveJobs(request, "finish");
  await expect(remove).toBeEnabled();
  await remove.click();
  await page.getByRole("dialog", { name: "Delete scene 1?" }).getByRole("button", { name: "Delete" }).click();
  await expect(page).toHaveURL("/projects/night-signal");
  await expect(page.getByRole("link", { name: /Scene 01/ })).toHaveCount(0);
});

test("writing a script holds back every edit until it's done", async ({ page, request }) => {
  const call = await project(request);
  await call("POST", "/projects/night-signal/scenes", { data: { direction: "Mara hears the signal" } });
  await call("POST", "/projects/night-signal/scenes/1/jobs", { data: { step: "script" } });
  await moveJobs(request, "start");
  await openScene(page);
  await page.getByRole("button", { name: "Change direction" }).click();
  const save = page.getByRole("button", { name: "Save direction" });
  await expect(save).toBeDisabled();
  await expect(save).toHaveAttribute("title", "Wait until the script being written is done");

  await moveJobs(request, "finish");
  await expect(save).toBeEnabled();
});

test("scenes and shots are numbered by their places, whatever was deleted or written again", async ({ page, request }) => {
  const call = await project(request, { scripted: true });
  await call("POST", "/projects/night-signal/scenes", { data: { direction: "The ship answers" } });
  await call("POST", "/projects/night-signal/scenes/2/jobs", { data: { step: "script" } });
  await moveJobs(request, "finish");
  // Written again, the script's shots get new IDs (shot_03 and shot_04).
  await call("POST", "/projects/night-signal/scenes/2/jobs", { data: { action: "redo", step: "script" } });
  await moveJobs(request, "finish");
  await call("DELETE", "/projects/night-signal/scenes/1");
  const [scene] = await call("GET", "/projects/night-signal/numbering");
  expect(scene.shots.map((shot: { id: string }) => shot.id)).toEqual(["shot_03", "shot_04"]);

  await logIn(page, "alice", ALICE_PASSWORD);
  await expect(page).toHaveURL("/");
  await page.goto("/projects/night-signal");
  await expect(page.getByRole("link", { name: /Scene 01/ })).toHaveAttribute("href", "/projects/night-signal/scenes/2");
  await expect(page.getByText("Scene 02")).toBeVisible();
  await page.goto("/projects/night-signal/scenes/2");
  await expect(page.getByText("Scene 01", { exact: true })).toBeVisible();
  await expect(shots(page).getByRole("rowheader")).toHaveText([/^Shot 1/, /^Shot 2/]);
});

test("a scene's address with no scene behind it isn't found, whatever its number", async ({ page, request }) => {
  await project(request, { scripted: true });
  await openScene(page);
  await expect(page.getByRole("heading", { name: "Mara hears the signal", level: 1 })).toBeVisible();
  // 99: a number the project has no scene for (404). 2147483648: one past the largest a scene can have, which the API
  // refuses rather than looks for (422).
  for (const number of ["99", "2147483648"]) {
    for (const path of [`/projects/night-signal/scenes/${number}`, `/projects/night-signal/scenes/${number}/script`]) {
      const answer = await page.goto(path);
      expect(answer?.status(), path).toBe(404);
      await expect(page.getByText("This page could not be found.")).toBeVisible();
    }
  }
  // The script editor of the scene that is there still opens.
  await page.goto("/projects/night-signal/scenes/1/script");
  await expect(page.getByRole("group", { name: "Shot 1", exact: true })).toBeVisible();
});

// The take panel.

const drawer = (page: Page) => page.getByRole("dialog");

test("a shot's output opens its takes, to make another and choose between them", async ({ page, request }) => {
  await project(request, { scripted: true });
  const call = await asAlice(request);
  await call("POST", "/projects/night-signal/scenes/1/jobs", { data: { step: "voice" } });
  await moveJobs(request, "finish");
  await openScene(page);

  await shots(page).nth(1).getByRole("link", { name: "Voice: Done, take 1" }).click();
  await expect(page).toHaveURL("/projects/night-signal/scenes/1?output=voice/shot_01");
  await expect(drawer(page).getByRole("heading", { name: "Shot 1" })).toBeVisible();
  await expect(drawer(page).getByRole("button", { name: /Take 1/ })).toContainText("In use");

  await drawer(page).getByRole("button", { name: "Make another take" }).click();
  await expect(drawer(page).getByRole("button", { name: "Queued…" })).toBeDisabled();
  await moveJobs(request, "finish");
  await expect(drawer(page).getByRole("button", { name: /Take 2/ })).toContainText("In use");

  await drawer(page).getByRole("button", { name: /Take 1/ }).click();
  await drawer(page).getByRole("button", { name: "Use take 1" }).click();
  await expect(drawer(page).getByRole("button", { name: /Take 1/ })).toContainText("In use");

  await page.keyboard.press("Escape");
  await expect(page).toHaveURL("/projects/night-signal/scenes/1");
  await expect(shots(page).nth(1).getByRole("link", { name: "Voice: Done, take 1" })).toBeVisible();
});

test("a take says what the model used and what it left out, each opening its takes", async ({ page, request }) => {
  await project(request, { scripted: true });
  await produceScene(await asAlice(request), request);
  await openScene(page);

  await shots(page).nth(1).getByRole("link", { name: "Video: Done, take 1" }).click();
  const used = drawer(page).getByRole("region", { name: "What the model used" });
  // The fake API's video model starts from the keyframe and takes no reference images.
  await expect(used.getByRole("link", { name: "Keyframe take 1" })).toBeVisible();
  await expect(used).toContainText("The model takes no reference images, so it left out:");
  await expect(used.getByRole("link", { name: "Lighthouse · Main image" })).toBeVisible();

  await used.getByRole("link", { name: "Keyframe take 1" }).click();
  await expect(page).toHaveURL("/projects/night-signal/scenes/1?output=keyframe/shot_01");
  await expect(drawer(page).getByText("Keyframe", { exact: true })).toBeVisible();
  // A keyframe's model took nothing else, here.
  await expect(drawer(page).getByRole("region", { name: "What the model used" })).toHaveCount(0);
});

test.describe("in another time zone than the server's", () => {
  test.use({ timezoneId: "Asia/Tokyo" });

  test("a take says when it was made by the viewer's clock, and its panel opens and closes", async ({ page, request }) => {
    const problems: string[] = [];
    page.on("pageerror", (problem) => problems.push(problem.message));
    await project(request, { scripted: true });
    await produceScene(await asAlice(request), request);
    await openScene(page);

    // Opened by its address, so the panel is part of the page the server sends, which knows no time zone but its own.
    await page.goto("/projects/night-signal/scenes/1?output=voice/shot_01");
    // The fake API's first take is made just after midnight, UTC.
    await expect(drawer(page).getByRole("button", { name: /Take 1/ })).toContainText("Oct 2, 2026, 9:00 AM");
    await drawer(page).getByRole("button", { name: "Close" }).click();
    await expect(page).toHaveURL("/projects/night-signal/scenes/1");
    await shots(page).nth(1).getByRole("link", { name: "Voice: Done, take 1" }).click();
    await expect(drawer(page).getByRole("heading", { name: "Shot 1" })).toBeVisible();
    expect(problems).toEqual([]);
  });
});

test("a keyframe take is changed by describing the change, saying first what that puts out of date", async ({
  page,
  request,
}) => {
  const call = await project(request, { scripted: true });
  await produceScene(call, request);
  await openScene(page);

  await shots(page).nth(2).getByRole("link", { name: "Keyframe: Done, take 1" }).click();
  const warning = drawer(page).getByTestId("change-dependents");
  await expect(warning).toContainText("puts out of date: Video, Lip sync and Scene, in scene 1");
  // Lip sync finds the speaker on the new keyframe by itself: only a marked face has to be marked again.
  await expect(warning).not.toContainText("has to be marked again");
  await call("PUT", "/projects/night-signal/scenes/1/slots/lipsync/settings?shot=shot_02", {
    data: { speaker: { x: 0.5, y: 0.4, keyframe: 1 } },
  });
  await page.reload();
  await expect(warning).toContainText("The speaker's face has to be marked again on the new keyframe.");
  await drawer(page).getByLabel(/Change take 1/).fill("Remove the water drops");
  await drawer(page).getByRole("button", { name: "Change take 1" }).click();
  await expect(jobsBar(page)).toContainText("Change of keyframe take 1 · Scene 1, Shot 2");
  await expect(drawer(page).getByRole("button", { name: "Change take 1" })).toBeDisabled();
  const queued = (await apiState(request)).jobs.at(-1);
  expect([queued.kind, queued.step, queued.shot, queued.take, queued.change]).toEqual([
    "change_take", "keyframe", "shot_02", 1, "Remove the water drops",
  ]);

  await moveJobs(request, "finish");
  const changed = drawer(page).getByRole("button", { name: /Take 2/ });
  await expect(changed).toContainText("In use");
  await expect(changed).toContainText("Changed from take 1");
  // The take it came from is one click away, to follow a chain of changes back.
  await drawer(page).getByRole("region", { name: "What the model used" }).getByRole("button", { name: "This output take 1" }).click();
  await expect(drawer(page).getByRole("button", { name: /Take 1/ })).toHaveAttribute("aria-pressed", "true");
  await expect(drawer(page).getByRole("button", { name: "Use take 1" })).toBeVisible();

  await page.keyboard.press("Escape");
  await expect(shots(page).nth(2).getByRole("link", { name: /Video: Out of date/ })).toBeVisible();
});

test("a keyframe's takes say what another take puts out of date, but not the take its video was made from", async ({
  page,
  request,
}) => {
  const call = await project(request, { scripted: true });
  await produceScene(call, request);
  await openScene(page);

  await shots(page).nth(2).getByRole("link", { name: "Keyframe: Done, take 1" }).click();
  const notices = drawer(page).getByTestId("take-dependents");
  const outOfDate =
    "can put out of date: Video, Lip sync and Scene, in scene 1. Making them again calls their models, at a cost.";
  // Said before anything is pressed.
  await expect(drawer(page).getByRole("button", { name: "Make another take" })).toBeEnabled();
  await expect(notices).toHaveText([`Making or uploading another take ${outOfDate}`]);

  // A second keyframe take, in use: the video is still the one made from take 1.
  await call("POST", "/projects/night-signal/scenes/1/slots/keyframe/takes?shot=shot_02");
  await page.reload();
  await expect(drawer(page).getByRole("button", { name: /Take 2/ })).toContainText("In use");
  await drawer(page).getByRole("button", { name: /Take 1/ }).click();
  await expect(drawer(page).getByRole("button", { name: "Use take 1" })).toBeVisible();
  // Going back to take 1 puts nothing out of date, so only another take is warned about.
  await expect(notices).toHaveText([`Making or uploading another take ${outOfDate}`]);

  await drawer(page).getByRole("button", { name: "Use take 1" }).click();
  await expect(drawer(page).getByRole("button", { name: /Take 1/ })).toContainText("In use");
  // Take 2 isn't what the video was made from.
  await drawer(page).getByRole("button", { name: /Take 2/ }).click();
  await expect(notices).toHaveText([`Using take 2, or making or uploading another, ${outOfDate}`]);

  // Only the scene is made from the shot's lip sync, and putting it together again calls no model.
  await page.keyboard.press("Escape");
  await shots(page).nth(2).getByRole("link", { name: "Lip sync: Done, take 1" }).click();
  await expect(notices).toHaveText(["Making or uploading another take can put out of date: Scene, in scene 1."]);
  // Nothing is made from the scene, so nothing is said.
  await page.goto("/projects/night-signal/scenes/1?output=assembly");
  await expect(drawer(page).getByRole("button", { name: "Make another take" })).toBeVisible();
  await expect(notices).toHaveCount(0);
});

// Comparing takes: a dialog over the panel, so drawer(page) means both while it's open.
const comparing = (page: Page) => page.getByRole("dialog", { name: "Compare takes" });
const compared = (page: Page, take: number) => comparing(page).getByRole("region", { name: `Take ${take}`, exact: true });

/** Adds takes to an output of scene 1, uploaded, the last one in use. */
async function uploadTakes(call: Awaited<ReturnType<typeof asAlice>>, output: string, count: number) {
  for (let made = 0; made < count; made++) await call("POST", `/projects/night-signal/scenes/1/slots/${output}`);
}

test("a keyframe's takes are compared side by side, and one is used from there", async ({ page, request }) => {
  const call = await project(request, { scripted: true });
  await produceScene(call, request);
  await openScene(page);
  await shots(page).nth(2).getByRole("link", { name: "Keyframe: Done, take 1" }).click();
  // One take has nothing to be compared with.
  await expect(drawer(page).getByRole("button", { name: "Make another take" })).toBeVisible();
  await expect(drawer(page).getByRole("button", { name: "Compare takes" })).toHaveCount(0);

  // A second one, in use: the video is still the one made from take 1.
  await uploadTakes(call, "keyframe/takes?shot=shot_02", 1);
  await page.reload();
  await drawer(page).getByRole("button", { name: "Compare takes" }).click();
  const pictures = [1, 2].map((take) => compared(page, take).getByRole("img", { name: `Take ${take}` }));
  await expect(pictures[0]).toHaveAttribute("src", /[?&]take=1$/);
  await expect(pictures[1]).toHaveAttribute("src", /[?&]take=2$/);
  const [first, second] = await Promise.all(pictures.map((picture) => picture.boundingBox()));
  expect([second!.y, second!.width]).toEqual([first!.y, first!.width]);
  expect(second!.x).toBeGreaterThan(first!.x + first!.width);

  // Each says how it was made, as the panel's list does.
  await expect(compared(page, 1)).toContainText("Made by the model · fake/fake-image");
  await expect(compared(page, 1)).toContainText("$0.04");
  await expect(compared(page, 2)).toContainText("Uploaded");
  await expect(compared(page, 2)).toContainText("In use");
  await expect(compared(page, 2).getByRole("button")).toHaveCount(0);
  // Going back to the take the video was made from puts nothing out of date.
  await expect(comparing(page).getByTestId("take-dependents")).toHaveCount(0);

  await compared(page, 1).getByRole("button", { name: "Use take 1" }).click();
  // Back in the panel, on the take now in use, where the comparison was opened from.
  await expect(comparing(page)).toHaveCount(0);
  const used = drawer(page).getByRole("button", { name: /^Take 1/ });
  await expect(used).toContainText("In use");
  await expect(used).toHaveAttribute("aria-pressed", "true");
  await expect(drawer(page).getByRole("button", { name: "Compare takes" })).toBeFocused();
});

test("comparing takes says what using one puts out of date, and closing it leaves the panel open", async ({
  page,
  request,
}) => {
  const call = await project(request, { scripted: true });
  await produceScene(call, request);
  await uploadTakes(call, "keyframe/takes?shot=shot_02", 1);
  await call("PUT", "/projects/night-signal/scenes/1/slots/keyframe/selected?shot=shot_02", { data: { take: 1 } });
  await openScene(page);
  await shots(page).nth(2).getByRole("link", { name: "Keyframe: Done, take 1" }).click();
  const compare = drawer(page).getByRole("button", { name: "Compare takes" });
  await compare.click();
  await expect(compared(page, 2).getByTestId("take-dependents")).toHaveText(
    "Using take 2 can put out of date: Video, Lip sync and Scene, in scene 1. Making them again calls their models, at a cost.",
  );
  await expect(compared(page, 1).getByTestId("take-dependents")).toHaveCount(0);

  // However it's closed, the panel stays, with the output still in the address.
  const closings = {
    Escape: () => page.keyboard.press("Escape"),
    "its button": () => comparing(page).getByRole("button", { name: "Close" }).click(),
    "a click beside it": () => page.mouse.click(4, 4),
  };
  for (const [how, close] of Object.entries(closings)) {
    await test.step(`closed by ${how}`, async () => {
      await close();
      await expect(comparing(page)).toHaveCount(0);
      await expect(compare).toBeFocused();
      await expect(page).toHaveURL("/projects/night-signal/scenes/1?output=keyframe/shot_02");
      await compare.click();
      await expect(compared(page, 2)).toBeVisible();
    });
  }
  // Closing them one after the other ends at the page.
  await page.keyboard.press("Escape");
  await expect(comparing(page)).toHaveCount(0);
  await page.keyboard.press("Escape");
  await expect(page).toHaveURL("/projects/night-signal/scenes/1");
});

test("of more takes than fit, the one in use and the newest are compared first, and others in their place", async ({
  page,
  request,
}) => {
  const call = await project(request, { scripted: true });
  await produceScene(call, request);
  await uploadTakes(call, "keyframe/takes?shot=shot_02", 5);
  await call("PUT", "/projects/night-signal/scenes/1/slots/keyframe/selected?shot=shot_02", { data: { take: 1 } });
  await openScene(page);
  await shots(page).nth(2).getByRole("link", { name: "Keyframe: Done, take 1" }).click();
  await drawer(page).getByRole("button", { name: "Compare takes" }).click();
  const names = comparing(page).getByRole("region").getByRole("heading");
  await expect(names).toHaveText(["Take 1", "Take 4", "Take 5", "Take 6"]);

  const shown = comparing(page).getByRole("group", { name: "Takes shown" });
  const toggle = (take: number) => shown.getByRole("button", { name: `Take ${take}` });
  await expect(toggle(2)).toBeDisabled();
  await toggle(4).click();
  await toggle(2).click();
  await expect(names).toHaveText(["Take 1", "Take 2", "Take 5", "Take 6"]);
  await expect(toggle(4)).toBeDisabled();

  // The last one shown stays.
  for (const take of [1, 5, 6]) await toggle(take).click();
  await expect(names).toHaveText(["Take 2"]);
  await expect(toggle(2)).toBeDisabled();
});

test("a take that can't be used from the comparison says why under it, on a phone too", async ({ page, request }) => {
  const call = await project(request, { scripted: true });
  await produceScene(call, request);
  await uploadTakes(call, "keyframe/takes?shot=shot_02", 3);
  await call("PUT", "/projects/night-signal/scenes/1/slots/keyframe/selected?shot=shot_02", { data: { take: 1 } });
  await page.setViewportSize({ width: 390, height: 844 });
  await openScene(page);
  await page.goto("/projects/night-signal/scenes/1?output=keyframe/shot_02");
  await drawer(page).getByRole("button", { name: "Compare takes" }).click();
  await expect(compared(page, 4)).toBeVisible();

  // The script starts being written again elsewhere, which the page, with no job to follow, doesn't know yet.
  await call("POST", "/projects/night-signal/scenes/1/jobs", { data: { action: "redo", step: "script" } });
  await moveJobs(request, "start");
  await compared(page, 4).getByRole("button", { name: "Use take 4" }).click();
  const told = compared(page, 4).getByRole("alert");
  await expect(told).toContainText("nothing else can be changed until it's done");
  await expect(told).toBeInViewport();
  await expect(comparing(page).getByRole("group", { name: "Takes shown" }).getByRole("button", { name: "Take 1" })).toContainText("In use");
  // The page knows of the job now, and the comparison why no take can be used meanwhile.
  await expect(comparing(page).getByRole("status")).toHaveText("Wait until the script being written is done.");
  await expect(compared(page, 2).getByRole("button", { name: "Use take 2" })).toBeDisabled();

  // Closed, the panel tells it too.
  await comparing(page).getByRole("button", { name: "Close" }).click();
  await expect(drawer(page).getByRole("alert")).toContainText("nothing else can be changed until it's done");
});

test("of the sounds compared, one plays at a time", async ({ page, request }) => {
  const call = await project(request, { scripted: true });
  await produceScene(call, request);
  await uploadTakes(call, "voice/takes?shot=shot_01", 1);
  await openScene(page);
  await shots(page).nth(1).getByRole("link", { name: "Voice: Done, take 2" }).click();

  // They'd stop by themselves at their end: they go on until they're paused.
  const play = (player: HTMLMediaElement) => {
    player.loop = true;
    return player.play();
  };
  const paused = (player: HTMLMediaElement) => player.paused;
  // What the panel was playing would go on under the comparison.
  const inPanel = page.locator("audio").first();
  await expect(inPanel).toHaveAccessibleName("Take 2");
  await inPanel.evaluate(play);
  await drawer(page).getByRole("button", { name: "Compare takes" }).click();
  await expect(compared(page, 2)).toBeVisible();
  await expect.poll(() => inPanel.evaluate(paused)).toBe(true);

  const players = [1, 2].map((take) => compared(page, take).getByLabel(`Take ${take}`, { exact: true }));
  await players[0].evaluate(play);
  expect(await players[0].evaluate(paused)).toBe(false);
  await players[1].evaluate(play);
  await expect.poll(() => players[0].evaluate(paused)).toBe(true);
  expect(await players[1].evaluate(paused)).toBe(false);

  // On a phone the comparison is as high as the screen: a tap under the takes isn't one beside it.
  await page.setViewportSize({ width: 390, height: 844 });
  await page.mouse.click(195, 800);
  await expect(comparing(page)).toBeVisible();
});

/** A silent sound (WAV) of a length: a <video> plays it, and any Chromium can, which clips as they're made it can't. */
function silence(seconds: number): Buffer {
  const rate = 8000;
  const samples = Buffer.alloc(seconds * rate, 128);
  const header = Buffer.alloc(44);
  header.write("RIFF", 0);
  header.writeUInt32LE(36 + samples.length, 4);
  header.write("WAVEfmt ", 8);
  header.writeUInt32LE(16, 16);
  header.writeUInt16LE(1, 20); // PCM
  header.writeUInt16LE(1, 22); // one channel
  header.writeUInt32LE(rate, 24);
  header.writeUInt32LE(rate, 28);
  header.writeUInt16LE(1, 32);
  header.writeUInt16LE(8, 34); // 8 bits a sample
  header.write("data", 36);
  header.writeUInt32LE(samples.length, 40);
  return Buffer.concat([header, samples]);
}

test("the clips compared play and stop together, with the sound of one of them", async ({ page, request }) => {
  const call = await project(request, { scripted: true });
  await produceScene(call, request);
  await uploadTakes(call, "video/takes?shot=shot_01", 2);
  // The fake API's videos can't be played: take 1 is the longest, by far, so it's still playing when it's paused.
  await page.route("**/slots/video/file?*", (route) => {
    const sound = silence(new URL(route.request().url()).searchParams.get("take") === "1" ? 60 : 50);
    const from = Number(/bytes=(\d+)/.exec(route.request().headers().range ?? "")?.[1] ?? 0);
    return route.fulfill({
      status: 206,
      contentType: "audio/wav",
      headers: { "Accept-Ranges": "bytes", "Content-Range": `bytes ${from}-${sound.length - 1}/${sound.length}` },
      body: sound.subarray(from),
    });
  });
  await openScene(page);
  await page.goto("/projects/night-signal/scenes/1?output=video/shot_01");
  await drawer(page).getByRole("button", { name: "Compare takes" }).click();
  const clips = comparing(page).locator("video");
  await expect(clips).toHaveCount(3);
  const paused = () => clips.evaluateAll((all: HTMLVideoElement[]) => all.map((clip) => clip.paused));
  const muted = () => clips.evaluateAll((all: HTMLVideoElement[]) => all.map((clip) => clip.muted));
  const times = () => clips.evaluateAll((all: HTMLVideoElement[]) => all.map((clip) => clip.currentTime));
  // One player for them all, rather than one each.
  await expect(comparing(page).locator("video[controls]")).toHaveCount(0);
  const slider = comparing(page).getByRole("slider", { name: "Time" });
  await expect(slider).toHaveAttribute("max", "60");

  // The take in use is heard until another is chosen.
  const hear = (take: number) => compared(page, take).getByRole("button", { name: `Hear take ${take}` });
  await expect(hear(3)).toHaveAttribute("aria-pressed", "true");
  expect(await muted()).toEqual([true, true, false]);
  await hear(1).click();
  expect(await muted()).toEqual([false, true, true]);
  await expect(hear(3)).toHaveAttribute("aria-pressed", "false");

  await comparing(page).getByRole("button", { name: "Play" }).click();
  await expect.poll(paused).toEqual([false, false, false]);
  await expect.poll(async () => Math.min(...(await times()))).toBeGreaterThan(0.2);
  await comparing(page).getByRole("button", { name: "Pause" }).click();
  expect(await paused()).toEqual([true, true, true]);
  const [stopped, ...others] = await times();
  expect(others).toEqual([stopped, stopped]);

  // A click on a clip plays them all too, and the slider goes along; another pauses them.
  await clips.first().click();
  await expect.poll(paused).toEqual([false, false, false]);
  await expect.poll(async () => Number(await slider.inputValue())).toBeGreaterThan(stopped + 0.2);
  await clips.first().click();
  await expect.poll(paused).toEqual([true, true, true]);
  // As a media key does, the browser plays the one that's heard: the others go with it.
  await clips.first().evaluate((clip: HTMLVideoElement) => clip.play());
  await expect.poll(paused).toEqual([false, false, false]);
  // In the background, the browser would stop the silent ones and play the heard one on alone.
  await page.evaluate(() => {
    Object.defineProperty(document, "hidden", { configurable: true, value: true });
    document.dispatchEvent(new Event("visibilitychange"));
    Reflect.deleteProperty(document, "hidden");
  });
  await expect(comparing(page).getByRole("button", { name: "Play" })).toBeVisible();
  expect(await paused()).toEqual([true, true, true]);
  expect(new Set(await times()).size).toBe(1);

  // Played to the end, they stop, and start over; so they do from a frame before it.
  await slider.fill("59.88");
  await comparing(page).getByRole("button", { name: "Play" }).click();
  await expect(comparing(page)).toContainText("1:00.0 / 1:00.0");
  await comparing(page).getByRole("button", { name: "Play" }).click();
  await expect.poll(async () => Number(await slider.inputValue())).toBeLessThan(5);
  await expect.poll(paused).toEqual([false, false, false]);

  // Held, the slider stops them; let go, they go on from there.
  const box = (await slider.boundingBox())!;
  await page.mouse.move(box.x + box.width / 4, box.y + box.height / 2);
  await page.mouse.down();
  await expect.poll(paused).toEqual([true, true, true]);
  await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
  expect(await paused()).toEqual([true, true, true]);
  await page.mouse.up();
  await expect.poll(paused).toEqual([false, false, false]);
  expect(Math.min(...(await times()))).toBeGreaterThan(25);
  await comparing(page).getByRole("button", { name: "Pause" }).click();

  // Nobody is heard once the one that was is pressed again.
  await hear(1).click();
  expect(await muted()).toEqual([true, true, true]);
  await hear(1).click();

  await slider.fill("30");
  expect(await times()).toEqual([30, 30, 30]);
  await expect(comparing(page)).toContainText("0:30.0 / 1:00.0");

  // A take that's shown again joins the others where they stand; one that's taken away isn't heard any more.
  const toggle = (take: number) =>
    comparing(page).getByRole("group", { name: "Takes shown" }).getByRole("button", { name: `Take ${take}` });
  await toggle(1).click();
  await expect(clips).toHaveCount(2);
  await expect(slider).toHaveAttribute("max", "50");
  await expect(hear(2)).toHaveAttribute("aria-pressed", "true");
  await toggle(1).click();
  await expect.poll(times).toEqual([30, 30, 30]);
});

test("a video take is changed with reference images: those it was made from first, others from a menu", async ({
  page,
  request,
}) => {
  const call = await project(request, { scripted: true });
  await produceScene(call, request);
  await openScene(page);

  await shots(page).nth(2).getByRole("link", { name: "Video: Done, take 1" }).click();
  await expect(drawer(page).getByTestId("change-dependents")).toContainText("puts out of date: Lip sync and Scene, in scene 1");
  // The clip was made from its keyframe, which is suggested first.
  const chosen = drawer(page).getByTestId("change-references");
  await expect(chosen.getByText("Keyframe")).toBeVisible();

  await drawer(page).getByText("Add an image").click();
  const menu = drawer(page).getByRole("group").filter({ hasText: "Add an image" });
  await expect(menu.getByRole("button", { name: /Keyframe take 1/ })).toHaveAttribute("aria-pressed", "true");
  await menu.getByRole("button", { name: /Keyframe of Shot 1/ }).click();
  // The fake video model takes two images with a change, so the rest wait for one to be removed.
  await expect(menu.getByRole("button", { name: /Lighthouse/ }).first()).toBeDisabled();
  await chosen.getByRole("button", { name: "Don't send Keyframe", exact: true }).click();
  await expect(menu.getByRole("button", { name: /Lighthouse/ }).first()).toBeEnabled();

  await drawer(page).getByLabel(/Change take 1/).fill("Make her turn toward the window");
  await drawer(page).getByRole("button", { name: "Change take 1" }).click();
  await expect(jobsBar(page)).toContainText("Change of video take 1 · Scene 1, Shot 2");
  await expect(drawer(page).getByRole("button", { name: "Change take 1" })).toBeDisabled();
  const queued = (await apiState(request)).jobs.at(-1);
  expect([queued.kind, queued.step, queued.shot, queued.change, queued.references]).toEqual([
    "change_take", "video", "shot_02", "Make her turn toward the window", [{ output: "keyframe/shot_01", take: 1 }],
  ]);

  await moveJobs(request, "finish");
  await expect(drawer(page).getByRole("button", { name: /Take 2/ })).toContainText("Changed from take 1");
  const used = drawer(page).getByRole("region", { name: "What the model used" });
  await expect(used.getByRole("link", { name: "Keyframe of Shot 1 take 1" })).toBeVisible();
});

test("an out-of-date script can be kept as it is", async ({ page, request }) => {
  await project(request, { scripted: true });
  await openScene(page);
  await page.getByRole("button", { name: "Change direction" }).click();
  await page.getByLabel(/What happens in this scene/).fill("Mara hears the signal again");
  await page.getByRole("button", { name: "Save direction" }).click();
  await expect(page.getByRole("heading", { name: "Mara hears the signal again", level: 1 })).toBeVisible();

  await page.getByRole("link", { name: /Out of date/ }).click();
  await expect(drawer(page)).toContainText("What it was made from changed");
  await drawer(page).getByRole("button", { name: "Keep as it is" }).click();
  await expect(drawer(page).getByText("Done", { exact: true })).toBeVisible();
});

// A PNG of 4 by 4 pixels, as a file to upload.
const SMALL_PNG = {
  name: "frame.png",
  mimeType: "image/png",
  buffer: Buffer.from(
    "iVBORw0KGgoAAAANSUhEUgAAAAQAAAAECAIAAAAmkwkpAAAAEUlEQVR4nGM4sSoPjhiI4wAAEgEeATuJ/TIAAAAASUVORK5CYII=",
    "base64",
  ),
};

test("a take can be uploaded, and a seed pinned for models that take one", async ({ page, request }) => {
  const call = await project(request, { scripted: true });
  await call("PUT", "/projects/night-signal/seeds/image", { data: { seed: 7 } });
  await openScene(page);
  await shots(page).nth(1).getByRole("link", { name: /^Keyframe/ }).click();

  // The chooser offers what the API takes for the output's kind.
  await expect(drawer(page).getByLabel(/Upload a take/)).toHaveAttribute("accept", ".png,.jpg,.jpeg,.webp");
  await expect(drawer(page).getByText("The file can be up to 150 MB.")).toBeVisible();
  await drawer(page).getByLabel(/Upload a take/).setInputFiles(SMALL_PNG);
  await drawer(page).getByRole("button", { name: "Upload", exact: true }).click();
  await expect(drawer(page).getByRole("button", { name: /Take 1/ })).toContainText("Uploaded");
  await expect(drawer(page).getByRole("img", { name: "Take 1" })).toBeVisible();

  // fake-image takes a seed: the project's, until one is pinned, which makes the take out of date.
  await expect(drawer(page).getByText("7, the project's image seed")).toBeVisible();
  await drawer(page).getByLabel(/^Seed/).fill("42");
  await drawer(page).getByRole("button", { name: "Pin" }).click();
  await expect(drawer(page).getByText("Out of date")).toBeVisible();
  await expect(drawer(page).getByText("pinned: 42")).toBeVisible();
  await drawer(page).getByRole("button", { name: "Unpin" }).click();
  await expect(drawer(page).getByText("7, the project's image seed")).toBeVisible();
});

const MB = 1024 * 1024;

test("a file larger than the API takes is refused as soon as it's chosen, and isn't sent", async ({ page, request }) => {
  // The API says how large an upload can be: 1 MB here, so the test's files stay small. A shot's voice is sent as it
  // is, so the fake API sees the very file the panel let through.
  await resetApi(request, { rules: { max_upload_bytes: MB } });
  await project(request, { scripted: true });
  await openScene(page);
  await shots(page).nth(1).getByRole("link", { name: /^Voice/ }).click();

  // The panel says the limits before a file is chosen.
  await expect(drawer(page).getByText("The file can be up to 1 MB and hold up to 60 minutes of sound.")).toBeVisible();
  const file = drawer(page).getByLabel(/Upload a take/);
  const line = { name: "line.mp3", mimeType: "audio/mpeg", buffer: Buffer.from("ID3") };
  await file.setInputFiles({ name: "huge.mp3", mimeType: "audio/mpeg", buffer: Buffer.alloc(MB + 1) });
  await expect(drawer(page).getByRole("alert")).toHaveText("huge.mp3 is larger than 1 MB");
  // It isn't kept.
  await expect(file).toHaveValue("");

  // A file the API takes clears the message.
  await file.setInputFiles(line);
  await expect(drawer(page).getByRole("alert")).toHaveCount(0);

  // A browser can put a file back in the field without the field hearing of a change: it's refused when it's sent.
  await file.evaluate((input: HTMLInputElement, size) => {
    const held = new DataTransfer();
    held.items.add(new File([new Uint8Array(size)], "put-back.mp3", { type: "audio/mpeg" }));
    input.files = held.files;
  }, MB + 1);
  await drawer(page).getByRole("button", { name: "Upload", exact: true }).click();
  await expect(drawer(page).getByRole("alert")).toHaveText("put-back.mp3 is larger than 1 MB");
  await expect(file).toHaveValue("");

  // Of all these, only the file the API takes was sent.
  await file.setInputFiles(line);
  await expect(drawer(page).getByRole("alert")).toHaveCount(0);
  await drawer(page).getByRole("button", { name: "Upload", exact: true }).click();
  await expect(drawer(page).getByRole("button", { name: /Take 1/ })).toContainText("Uploaded");
  expect((await apiState(request)).uploads).toEqual([{ output: "voice/shot_01", name: "line.mp3", bytes: 3 }]);
});

test("captions are held to their own limit", async ({ page, request }) => {
  await resetApi(request, { rules: { max_upload_bytes: MB, max_caption_bytes: 1024 } });
  await project(request, { scripted: true });
  await openScene(page);
  await page.getByRole("link", { name: /^Subtitles/ }).click();

  await expect(drawer(page).getByText("The file can be up to 1 KB.")).toBeVisible();
  const file = drawer(page).getByLabel(/Upload a take/);
  const captions = (bytes: number) => ({ name: "subs.vtt", mimeType: "text/vtt", buffer: Buffer.alloc(bytes) });
  await file.setInputFiles(captions(1025));
  await expect(drawer(page).getByRole("alert")).toHaveText("subs.vtt is larger than 1 KB");
  await expect(file).toHaveValue("");
  // One exactly as large as the limit is kept.
  await file.setInputFiles(captions(1024));
  await expect(drawer(page).getByRole("alert")).toHaveCount(0);
  await expect(file).not.toHaveValue("");

  // Another output's panel starts without the message, and says its own limit.
  await file.setInputFiles(captions(1025));
  await expect(drawer(page).getByRole("alert")).toHaveText("subs.vtt is larger than 1 KB");
  await page.keyboard.press("Escape");
  await shots(page).nth(1).getByRole("link", { name: /^Keyframe/ }).click();
  await expect(drawer(page).getByText("The file can be up to 1 MB.")).toBeVisible();
  await expect(drawer(page).getByRole("alert")).toHaveCount(0);
});

test("a step's model is changed for the whole project from an output's takes", async ({ page, request }) => {
  const call = await project(request, { scripted: true });
  await openScene(page);
  await shots(page).nth(1).getByRole("link", { name: /^Keyframe/ }).click();

  const model = drawer(page).getByLabel(/^Keyframe model/);
  await expect(model).toHaveValue("fake/fake-image");
  await expect(drawer(page).getByLabel(/^Seed/)).toBeVisible();
  await model.selectOption("fake/fake-image-wide");

  // The other image model takes no seed, so there's none to pin.
  await expect(drawer(page).getByLabel(/^Seed/)).toHaveCount(0);
  await expect(model).toHaveValue("fake/fake-image-wide");
  // Only this step's model changed: the reference images keep theirs.
  const saved = await call("GET", "/projects/night-signal");
  expect(saved.model_choices.keyframe).toEqual({ platform: "fake", model_id: "fake-image-wide" });
  expect(saved.model_choices.reference_image).toEqual({ platform: "fake", model_id: "fake-image" });
});

// The ↻ beside a step, which makes again what another model made, and the question it asks.
const stripStep = (page: Page, label: string) =>
  page.getByRole("navigation", { name: "Steps" }).getByRole("listitem").filter({ hasText: label });
const remakeOf = (page: Page, label: string) => page.getByRole("button", { name: `${label} made by another model`, exact: true });
const remaking = (page: Page) => page.getByRole("dialog", { name: "Make these again with keyed/keyed-video?" });
const KEYED = { platform: "keyed", model_id: "keyed-video" };

/** Scene 1 made whole, with another video model that can run, and chosen since unless said otherwise. */
async function producedThenSwitched(request: APIRequestContext, { switched = true } = {}) {
  const call = await project(request, { scripted: true });
  await produceScene(call, request);
  await call("PUT", "/settings/keys/keyed", { data: { key: "good-key-1234" } });
  if (switched) await call("PUT", "/projects/night-signal/models/video", { data: KEYED });
  return call;
}

/** Each of scene 1's videos: its take in use, and how many it has. */
async function videoTakes(request: APIRequestContext) {
  const { slots } = (await apiState(request)).scenes["night-signal"][1];
  return ["shot_01", "shot_02"].map((shot) => [slots[`video/${shot}`].selected, slots[`video/${shot}`].takes.length]);
}

const remakeJobs = async (request: APIRequestContext) =>
  (await apiState(request)).jobs.filter((job: { kind: string }) => job.kind === "redo");

test("the videos another model made are listed with their price, and only those ticked are made again", async ({ page, request }) => {
  await producedThenSwitched(request, { switched: false });
  await openScene(page);
  await expect(stripStep(page, "Video")).toContainText("2/2");
  await expect(remakeOf(page, "Video")).toHaveCount(0);

  // The model is chosen where a video's takes are, which says where the others are made again.
  await shots(page).nth(2).getByRole("link", { name: "Video: Done, take 1" }).click();
  await drawer(page).getByLabel(/^Video model/).selectOption("keyed/keyed-video");
  await expect(drawer(page)).toContainText("To make a scene's again with the new model, use ↻ by the step");
  await expect(remakeOf(page, "Video")).toHaveCount(1);
  await page.keyboard.press("Escape");

  await expect(remakeOf(page, "Video")).toHaveAttribute(
    "title", "2 made by another model: choose which to make again with keyed/keyed-video",
  );
  await expect(remakeOf(page, "Keyframe")).toHaveCount(0);
  await remakeOf(page, "Video").click();
  const question = remaking(page);
  await expect(question.getByRole("checkbox")).toHaveCount(2);
  await expect(question.getByRole("group", { name: "Video made by fake/fake-video" })).toBeVisible();
  await expect(question.getByRole("checkbox", { name: "Shot 1 about $0.80" })).toBeChecked();
  await expect(question).toContainText("That's about $1.60, at one take of each.");
  await expect(question).toContainText(
    "The new takes can put out of date: Lip sync and Scene, in scene 1. Making them again calls their models, at a cost.",
  );

  await question.getByRole("checkbox", { name: /^Shot 1/ }).uncheck();
  await expect(question).toContainText("That's about $0.80, at one take of each.");
  await question.getByRole("button", { name: "Make 1 again" }).click();
  await expect(jobsBar(page)).toContainText("1 new take of video · Scene 1");
  // Only the one ticked is on its way.
  await expect(shots(page).nth(1).getByRole("link", { name: "Video: Done, take 1" })).toBeVisible();
  await expect(shots(page).nth(2).getByRole("link", { name: /^Video: Queued/ })).toBeVisible();
  const [job] = await remakeJobs(request);
  expect([job.step, job.shot, job.remake]).toEqual([
    "video", null, { model: "keyed/keyed-video", outputs: [{ shot: "shot_02", effect: null, take: 1 }] },
  ]);

  await moveJobs(request, "finish");
  await expect(shots(page).nth(2).getByRole("link", { name: "Video: Done, take 2" })).toBeVisible();
  expect(await videoTakes(request)).toEqual([[1, 1], [2, 2]]);
  // The other one still is another model's.
  await expect(remakeOf(page, "Video")).toHaveAttribute("title", /^1 made by another model/);
});

test("nothing is made again without a tick, or by \"Not now\"", async ({ page, request }) => {
  await producedThenSwitched(request);
  await openScene(page);
  await remakeOf(page, "Video").click();
  const ticks = remaking(page).getByRole("checkbox");
  await ticks.first().uncheck();
  await ticks.last().uncheck();
  await expect(remaking(page).getByRole("button", { name: "Make again" })).toBeDisabled();
  await expect(remaking(page)).not.toContainText("at one take of each");
  await remaking(page).getByRole("button", { name: "Not now" }).click();
  await expect(remaking(page)).toHaveCount(0);

  // Asked again, it starts with everything ticked.
  await remakeOf(page, "Video").click();
  await expect(remaking(page).getByRole("button", { name: "Make 2 again" })).toBeEnabled();
  await page.keyboard.press("Escape");
  await expect(remaking(page)).toHaveCount(0);
  expect(await remakeJobs(request)).toEqual([]);
});

test("a video uploaded while it's asked what to make again is left in use", async ({ page, request }) => {
  const call = await producedThenSwitched(request);
  await openScene(page);
  await remakeOf(page, "Video").click();
  await expect(remaking(page).getByRole("checkbox")).toHaveCount(2);
  // From another tab.
  await uploadTakes(call, "video/takes?shot=shot_01", 1);

  await remaking(page).getByRole("button", { name: "Make 2 again" }).click();
  await expect(jobsBar(page)).toContainText("2 new takes of video · Scene 1");
  await moveJobs(request, "finish");

  await expect(shots(page).nth(2).getByRole("link", { name: "Video: Done, take 2" })).toBeVisible();
  // Two takes each: the upload, still in use, and the one made for the other shot.
  expect(await videoTakes(request)).toEqual([[2, 2], [2, 2]]);
  const { slots } = (await apiState(request)).scenes["night-signal"][1];
  expect(slots["video/shot_01"].takes.map((take: { source: string }) => take.source)).toEqual(["generated", "uploaded"]);
});

test("a question that's open keeps what it asked while the page loads again, and another model since makes nothing", async ({
  page,
  request,
}) => {
  const call = await producedThenSwitched(request);
  await call("POST", "/projects/night-signal/scenes/1/jobs", { data: { action: "redo", step: "music" } });
  await openScene(page);
  await expect(jobsBar(page)).toContainText("music");
  await remakeOf(page, "Video").click();
  await remaking(page).getByRole("checkbox", { name: /^Shot 2/ }).uncheck();

  // The model that made them is chosen again elsewhere, so nothing is offered once the page has loaded again.
  await call("PUT", "/projects/night-signal/models/video", { data: { platform: "fake", model_id: "fake-video" } });
  await moveJobs(request, "finish");
  await expect(jobsBar(page)).toHaveCount(0);
  await expect(remaking(page).getByRole("checkbox", { name: /^Shot 2/ })).not.toBeChecked();
  await remaking(page).getByRole("button", { name: "Make 1 again" }).click();

  await expect(jobsBar(page)).toContainText("1 new take of video · Scene 1");
  await moveJobs(request, "finish");
  await expect(failedLine(page)).toHaveText(
    "1 new take of video · Scene 1 failed: Video is made with fake/fake-video now, so nothing more was made again with keyed/keyed-video (0 of 1 made)",
  );
  expect(await videoTakes(request)).toEqual([[1, 1], [1, 1]]);
  await expect(remakeOf(page, "Video")).toHaveCount(0);
});

test("what another model made waits for a run of the scene, which would go on from the new takes", async ({ page, request }) => {
  const call = await producedThenSwitched(request);
  await openScene(page);
  await expect(remakeOf(page, "Video")).toBeEnabled();
  await remakeOf(page, "Video").click();
  await expect(remaking(page).getByRole("button", { name: "Make 2 again" })).toBeEnabled();
  await page.keyboard.press("Escape");

  await call("POST", "/projects/night-signal/scenes/1/jobs", { data: { action: "run_all" } });
  await page.reload();
  await expect(remakeOf(page, "Video")).toBeDisabled();
  await expect(remakeOf(page, "Video")).toHaveAttribute("title", /^Wait until the run of the scene is done/);
  await moveJobs(request, "finish");
  await expect(remakeOf(page, "Video")).toBeEnabled();

  // One that starts elsewhere while the question is open holds it up too, once the page has heard of it.
  await call("POST", "/projects/night-signal/scenes/1/jobs", { data: { action: "redo", step: "music" } });
  await page.reload();
  await remakeOf(page, "Video").click();
  await expect(remaking(page).getByRole("button", { name: "Make 2 again" })).toBeEnabled();
  await call("POST", "/projects/night-signal/scenes/1/jobs", { data: { action: "run_all" } });
  await moveJobs(request, "finish");
  await expect(remaking(page).getByRole("button", { name: "Make 2 again" })).toBeDisabled();
  await expect(remaking(page)).toContainText("Wait until the run of the scene is done");
  expect((await remakeJobs(request)).filter((job: { remake: unknown }) => job.remake)).toEqual([]);
});

test("what another model made isn't made again beside a run of the scene the page hasn't heard of", async ({ page, request }) => {
  const call = await producedThenSwitched(request);
  await openScene(page);
  await remakeOf(page, "Video").click();
  // From another tab: with no job of its own to follow, this page doesn't know.
  await call("POST", "/projects/night-signal/scenes/1/jobs", { data: { action: "run_all" } });
  await remaking(page).getByRole("button", { name: "Make 2 again" }).click();

  await expect(stripStep(page, "Video").getByRole("alert")).toHaveText(
    "Wait until the run of the scene is done: it would make, and pay for, what the new takes put out of date",
  );
  expect(await remakeJobs(request)).toEqual([]);
  await expect(remakeOf(page, "Video")).toBeDisabled();

  // It's read whole on a phone, which the page stays as wide as.
  await page.setViewportSize({ width: 390, height: 800 });
  const said = await stripStep(page, "Video").getByRole("alert").boundingBox();
  expect(said!.x + said!.width).toBeLessThanOrEqual(390);
});

test("a video whose keyframe is to be made again isn't offered until that's settled", async ({ page, request }) => {
  const call = await producedThenSwitched(request);
  await call("PUT", "/projects/night-signal/models/keyframe", { data: { platform: "fake", model_id: "fake-image-wide" } });
  await openScene(page);
  const first = "Some of what these are made from was made by another model too (Keyframe).";
  await remakeOf(page, "Video").click();
  await expect(remaking(page)).toContainText(first);
  await page.keyboard.press("Escape");

  await remakeOf(page, "Keyframe").click();
  const keyframes = page.getByRole("dialog", { name: "Make these again with fake/fake-image-wide?" });
  await keyframes.getByRole("checkbox", { name: /^Shot 1/ }).uncheck();
  await keyframes.getByRole("button", { name: "Make 1 again" }).click();
  await expect(jobsBar(page)).toContainText("1 new take of keyframe · Scene 1");

  await expect(remakeOf(page, "Video")).toHaveAttribute("title", /^1 made by another model/);
  await remakeOf(page, "Video").click();
  await expect(remaking(page).getByRole("checkbox")).toHaveCount(1);
  await expect(remaking(page).getByRole("checkbox", { name: /^Shot 1/ })).toBeChecked();
  await expect(remaking(page)).toContainText("1 more made by another model can be made again once what it waits for is done.");
  await page.keyboard.press("Escape");

  await moveJobs(request, "fail", "The provider refused it");
  await expect(failedLine(page)).toHaveText(
    "1 new take of keyframe · Scene 1 failed at Shot 2: The provider refused it (0 of 1 made)",
  );
  // Failed, it's still to be made. Kept as it is, it's what the video was made from. (Made again, it would have put the
  // video out of date, for ▶ to make.)
  await expect(remakeOf(page, "Video")).toHaveAttribute("title", /^1 made by another model/);
  await shots(page).nth(2).getByRole("link", { name: /^Keyframe: Failed/ }).click();
  await drawer(page).getByRole("button", { name: /^Keep/ }).click();
  await page.keyboard.press("Escape");
  await expect(remakeOf(page, "Video")).toHaveAttribute("title", /^2 made by another model/);
});

test("more than a few outputs can be ticked or unticked together", async ({ page, request }) => {
  const call = await project(request, { scripted: true });
  const script = await call("GET", "/projects/night-signal/scenes/1/script");
  for (let added = 0; added < 3; added++) script.shots.push({ ...script.shots[0], id: undefined, sounds: [] });
  await call("PUT", "/projects/night-signal/scenes/1/script", { data: script });
  await produceScene(call, request);
  await call("PUT", "/settings/keys/keyed", { data: { key: "good-key-1234" } });
  await call("PUT", "/projects/night-signal/models/video", { data: KEYED });
  await openScene(page);

  await remakeOf(page, "Video").click();
  await remaking(page).getByRole("button", { name: "Untick all" }).click();
  await expect(remaking(page).getByRole("checkbox", { checked: true })).toHaveCount(0);
  await expect(remaking(page).getByRole("button", { name: "Make again" })).toBeDisabled();
  await remaking(page).getByRole("checkbox", { name: /^Shot 4/ }).check();
  await expect(remaking(page).getByRole("button", { name: "Make 1 again" })).toBeEnabled();
  await remaking(page).getByRole("button", { name: "Untick all" }).click();
  await remaking(page).getByRole("button", { name: "Tick all" }).click();
  await expect(remaking(page).getByRole("button", { name: "Make 5 again" })).toBeEnabled();
});

test("the hint on making takes again calls a series' scene a clip", async ({ page, request }) => {
  const call = await producedThenSwitched(request);
  await call("PUT", "/projects/night-signal/workflow", { data: { workflow: "clip" } });
  await openScene(page);
  await shots(page).nth(2).getByRole("link", { name: /^Video/ }).click();
  await expect(drawer(page)).toContainText(
    "To make a clip's again with the new model, use ↻ by the step, over the clip's shots.",
  );
});

test("a video is still changed by a default model its client dropped, which can't be chosen again", async ({ page, request }) => {
  const call = await project(request, { scripted: true });
  await produceScene(call, request);
  const dropped = { platform: "gone", model_id: "old-video" };
  await call("PUT", "/settings/default-models/video", { data: dropped });
  await call("PUT", "/projects/night-signal/models/video", { data: dropped });
  await openScene(page);
  await shots(page).nth(2).getByRole("link", { name: "Video: Done, take 1" }).click();

  const model = drawer(page).getByLabel(/^Video model/);
  await expect(model.locator("option:checked")).toHaveText("old-video (gone), not offered any more");
  await expect(model.locator("option:checked")).toHaveAttribute("disabled", "");
  await expect(drawer(page).getByLabel(/Change take 1/)).toBeVisible();
});

test("a step's model changed meanwhile shows on Back, not the one chosen before", async ({ page, request }) => {
  const call = await project(request, { scripted: true });
  await openScene(page);
  await shots(page).nth(1).getByRole("link", { name: /^Keyframe/ }).click();
  const model = drawer(page).getByLabel(/^Keyframe model/);
  await model.selectOption("fake/fake-image-wide");
  // Saved, and the panel shows it.
  await expect(drawer(page).getByLabel(/^Seed/)).toHaveCount(0);
  await expect(model).toHaveValue("fake/fake-image-wide");

  await leaveAndComeBack(page, model, () =>
    call("PUT", "/projects/night-signal/models/keyframe", { data: { platform: "fake", model_id: "fake-image" } }),
  );
  await expect(drawer(page).getByLabel(/^Seed/)).toBeVisible();
  await expect(model).toHaveValue("fake/fake-image");
});

test("lip sync turned back on meanwhile shows on Back, not turned off as before", async ({ page, request }) => {
  const call = await project(request, { scripted: true });
  await produceScene(call, request);
  await openScene(page);
  await shots(page).nth(2).getByRole("link", { name: "Lip sync: Done, take 1" }).click();
  const needed = drawer(page).getByRole("checkbox", { name: "Needs lip sync" });
  await needed.uncheck();
  // Saved, and the panel shows it.
  await expect(drawer(page).getByRole("button", { name: "Mark the speaker's face" })).toHaveCount(0);

  await leaveAndComeBack(page, needed, () =>
    call("PUT", "/projects/night-signal/scenes/1/slots/lipsync/settings?shot=shot_02", { data: { needed: true } }),
  );
  await expect(drawer(page)).toContainText("Turn it off for a shot that doesn't need it");
  await expect(needed).toBeChecked();
});

test("a reference image is made from the project's page", async ({ page, request }) => {
  await project(request);
  await logIn(page, "alice", ALICE_PASSWORD);
  await expect(page).toHaveURL("/");
  await page.goto("/projects/night-signal");
  await page.getByRole("link", { name: /Main/ }).last().click();
  await expect(drawer(page).getByRole("heading", { name: "Lighthouse · Main image" })).toBeVisible();

  await drawer(page).getByRole("button", { name: "Make it" }).click();
  await expect(drawer(page).getByRole("button", { name: "Queued…" })).toBeDisabled();
  await moveJobs(request, "finish");
  await expect(drawer(page).getByRole("img", { name: "Take 1" })).toBeVisible();
  const [job] = (await apiState(request)).jobs;
  expect([job.kind, job.asset_kind, job.asset_id]).toEqual(["generate_asset", "location", "lighthouse"]);
});

// The script editor.

test("the script is edited shot by shot, and what changed goes out of date", async ({ page, request }) => {
  await project(request, { scripted: true });
  const call = await asAlice(request);
  await call("POST", "/projects/night-signal/scenes/1/jobs", { data: { step: "voice" } });
  await moveJobs(request, "finish");
  await openScene(page);
  await page.getByRole("link", { name: "Edit script" }).click();
  await expect(page).toHaveURL("/projects/night-signal/scenes/1/script");

  const first = page.getByRole("group", { name: "Shot 1" });
  await expect(first.getByLabel("What happens")).toHaveValue("The lighthouse at dusk");
  await first.getByLabel(/^Words/).fill("Nobody had lit it since the wreck.");
  await first.getByLabel(/^First frame/).fill("The lighthouse, its lamp dark");
  await first.getByRole("button", { name: "Add sound effect" }).click();
  const effect = first.getByRole("group", { name: "Shot 1, sound effect 2" });
  await effect.getByLabel("What it is").fill("Thunder");
  await effect.getByLabel("Starts at (s)").fill("1.5");

  await page.getByRole("button", { name: "Add shot" }).click();
  const third = page.getByRole("group", { name: "Shot 3" });
  await third.getByLabel("Line").selectOption({ label: "Said by Mara" });
  await page.getByRole("button", { name: "Save script" }).click();
  await expect(page.getByRole("alert").filter({ hasText: "Shot 3" })).toHaveText("Shot 3: describe what happens in it");
  await third.getByLabel("What happens").fill("Mara runs down the stairs");
  await page.getByRole("button", { name: "Save script" }).click();
  await expect(page.getByRole("alert").filter({ hasText: "Shot 3" })).toHaveText("Shot 3: write the line, or make it narration");
  await third.getByLabel(/^Words/).fill("It's them.");
  await third.getByLabel(/^How it’s said/).fill("under her breath");
  await page.getByRole("button", { name: "Move Shot 3 up" }).click();
  await expect(page.getByRole("group", { name: "Shot 2" }).getByLabel("What happens")).toHaveValue("Mara runs down the stairs");
  await page.getByRole("button", { name: "Save script" }).click();

  await expect(page).toHaveURL("/projects/night-signal/scenes/1");
  await expect(shots(page)).toHaveCount(4);
  await expect(shots(page).nth(1).getByRole("link", { name: "Voice: Out of date, take 1" })).toBeVisible();
  await expect(shots(page).nth(3).getByRole("link", { name: "Voice: Done, take 1" })).toBeVisible();
  const script = (await apiState(request)).scenes["night-signal"]["1"].slots.script.takes[1].content;
  expect(script.shots.map((shot: { id: string }) => shot.id)).toEqual(["shot_01", "shot_03", "shot_02"]);
  expect(script.shots[0].first_frame).toBe("The lighthouse, its lamp dark");
  expect(script.shots[0].sounds.map((sound: { description: string }) => sound.description)).toEqual(["A gull cries", "Thunder"]);
  expect(script.shots[1]).toMatchObject({ line_kind: "dialogue", speaker: "mara", line: "It's them.", delivery: "under her breath" });
});

test("the script editor starts from the saved script on Back, not from what was typed", async ({ page, request }) => {
  await project(request, { scripted: true });
  await openScene(page);
  await page.goto("/projects/night-signal/scenes/1/script");
  const first = page.getByRole("group", { name: "Shot 1", exact: true });
  const frame = first.getByLabel(/^First frame/);
  const line = first.getByLabel("Line");
  await expect(line).toHaveValue("");
  await first.getByLabel("What happens").fill("The lighthouse at dawn");
  await frame.fill("The lighthouse, its lamp dark");
  await line.selectOption({ label: "Said by Mara" });

  // The shots' reference images never get their answer, which would draw every field again from the form's state.
  await page.route("**/scenes/1/script", (route) => (route.request().method() === "POST" ? undefined : route.continue()));
  await leaveAndComeBack(page, frame);
  await expect(first.getByLabel("What happens")).toHaveValue("The lighthouse at dusk");
  await expect(frame).toHaveValue("");
  await expect(line).toHaveValue("");
});

/** Opens the script editor, and waits until it says how many reference images the shots have, which it asks the API. */
async function openScript(page: Page) {
  await page.goto("/projects/night-signal/scenes/1/script");
  const first = page.getByRole("group", { name: "Shot 1", exact: true });
  await expect(first).toContainText("1 reference image for this shot");
  return first;
}

const leaving = (page: Page) => page.getByRole("dialog", { name: "Leave without saving?" });

test("the script editor doesn't ask before leaving as it opened", async ({ page, request }) => {
  await project(request, { scripted: true });
  await openScene(page);
  await openScript(page);
  expect(await asksBeforeLeaving(page)).toBe(false);
});

test("the script editor asks before leaving with a change", async ({ page, request }) => {
  await project(request, { scripted: true });
  await openScene(page);
  const first = await openScript(page);
  await first.getByLabel("What happens").fill("The lighthouse at dawn");
  expect(await asksBeforeLeaving(page)).toBe(true);
});

test("the script editor's cancel and its link back ask first, and leaving saves nothing", async ({ page, request }) => {
  await project(request, { scripted: true });
  await openScene(page);
  const first = await openScript(page);
  await first.getByLabel("What happens").fill("The lighthouse at dawn");

  for (const name of ["Cancel", /^← Night Signal/]) {
    await page.getByRole("link", { name }).click();
    await expect(leaving(page)).toContainText("Your changes aren't saved: leaving loses what's filled in here.");
    await leaving(page).getByRole("button", { name: "Keep editing" }).click();
    await expect(leaving(page)).toBeHidden();
    await expect(first.getByLabel("What happens")).toHaveValue("The lighthouse at dawn");
  }
  await page.getByRole("link", { name: /^← Night Signal/ }).click();
  await leaving(page).getByRole("button", { name: "Leave" }).click();
  await expect(page).toHaveURL("/projects/night-signal/scenes/1");
  expect((await apiState(request)).scenes["night-signal"]["1"].slots.script.takes).toHaveLength(1);
});

test("the app bar's links ask before leaving the script editor with a change, and not without", async ({ page, request }) => {
  await project(request, { scripted: true });
  await openScene(page);
  const first = await openScript(page);
  const bar = page.getByRole("banner");
  await first.getByLabel("What happens").fill("The lighthouse at dawn");
  for (const name of ["Mythra", "Settings"]) {
    await bar.getByRole("link", { name }).click();
    await expect(leaving(page)).toContainText("Your changes aren't saved: leaving loses what's filled in here.");
    await leaving(page).getByRole("button", { name: "Keep editing" }).click();
    await expect(first.getByLabel("What happens")).toHaveValue("The lighthouse at dawn");
  }
  await bar.getByRole("link", { name: "Settings" }).click();
  await leaving(page).getByRole("button", { name: "Leave" }).click();
  await expect(page).toHaveURL("/settings");
  expect((await apiState(request)).scenes["night-signal"]["1"].slots.script.takes).toHaveLength(1);

  await openScript(page);
  await bar.getByRole("link", { name: "Mythra" }).click();
  await expect(page).toHaveURL("/");
});

test("the script editor's cancel goes at once when what was typed is taken back", async ({ page, request }) => {
  await project(request, { scripted: true });
  await openScene(page);
  const first = await openScript(page);
  await first.getByLabel("What happens").fill("The lighthouse at dawn");
  await first.getByLabel("What happens").fill("The lighthouse at dusk");
  await page.getByRole("link", { name: "Cancel" }).click();
  await expect(page).toHaveURL("/projects/night-signal/scenes/1");
});

test("what's unticked and ticked again in a shot goes back to its place, and a new character last", async ({ page, request }) => {
  const call = await project(request, { scripted: true });
  for (const name of ["Jonah", "Kane"]) {
    await call("POST", "/projects/night-signal/characters", { data: { name, description: "A sailor" } });
  }
  await call("POST", "/projects/night-signal/assets/character/jonah/images", { data: { label: "Side" } });
  const script = await call("GET", "/projects/night-signal/scenes/1/script");
  Object.assign(script.shots[1], { characters: ["jonah", "mara"], images: { jonah: ["side", "main"] } });
  await call("PUT", "/projects/night-signal/scenes/1/script", { data: script });
  await openScene(page);
  await openScript(page);
  const second = page.getByRole("group", { name: "Shot 2", exact: true });
  const [jonah, side] = ["Jonah", "Side"].map((name) => second.getByRole("checkbox", { name }));

  // The images to show go away with Jonah, and come back with him.
  await side.uncheck();
  await jonah.uncheck();
  await expect(side).toHaveCount(0);
  await jonah.check();
  await side.check();
  await page.getByRole("link", { name: "Cancel" }).click();
  await expect(page).toHaveURL("/projects/night-signal/scenes/1");

  await openScript(page);
  await jonah.uncheck();
  await second.getByRole("checkbox", { name: "Kane" }).check();
  await jonah.check();
  await page.getByRole("link", { name: "Cancel" }).click();
  await leaving(page).getByRole("button", { name: "Keep editing" }).click();
  await page.getByRole("button", { name: "Save script" }).click();
  await expect(page).toHaveURL("/projects/night-signal/scenes/1");
  const saved = (await call("GET", "/projects/night-signal/scenes/1/script")).shots[1];
  expect([saved.characters, saved.images]).toEqual([["jonah", "mara", "kane"], { jonah: ["side", "main"] }]);
});

test("the script editor asks about shots in another order, which are saved so", async ({ page, request }) => {
  const call = await project(request, { scripted: true });
  await openScene(page);
  await openScript(page);
  await page.getByRole("button", { name: "Move Shot 2 up" }).click();
  await page.getByRole("link", { name: "Cancel" }).click();
  await leaving(page).getByRole("button", { name: "Keep editing" }).click();
  await page.getByRole("button", { name: "Save script" }).click();
  await expect(page).toHaveURL("/projects/night-signal/scenes/1");
  const saved = await call("GET", "/projects/night-signal/scenes/1/script");
  expect(saved.shots.map((shot: { id: string }) => shot.id)).toEqual(["shot_02", "shot_01"]);
});

test("the script editor's cancel says a script still being saved is, rather than lost", async ({ page, request }) => {
  await project(request, { scripted: true });
  await openScene(page);
  const first = await openScript(page);
  await first.getByLabel("What happens").fill("The lighthouse at dawn");
  await page.route("**/scenes/1/script", (route) => (route.request().method() === "POST" ? undefined : route.continue()));
  await page.getByRole("button", { name: "Save script" }).click();
  await expect(page.getByRole("button", { name: "Saving…" })).toBeVisible();
  await page.getByRole("link", { name: "Cancel" }).click();
  await expect(leaving(page)).toContainText(
    "Your changes are still being saved. Leaving doesn't stop that, but you won't be told if it fails.",
  );
});

test("the script editor asks after a refused save, and not once the script is saved", async ({ page, request }) => {
  const call = await project(request, { scripted: true });
  await openScene(page);
  const first = await openScript(page);
  await first.getByLabel("What happens").fill("The lighthouse at dawn");
  await call("POST", "/projects/night-signal/scenes/1/jobs", { data: { action: "redo", step: "script" } });
  await moveJobs(request, "start");
  await page.getByRole("button", { name: "Save script" }).click();
  await expect(formError(page)).toContainText("nothing else can be changed until it's done");
  await page.getByRole("link", { name: "Cancel" }).click();
  await expect(leaving(page)).toContainText("Your changes aren't saved");
  await leaving(page).getByRole("button", { name: "Keep editing" }).click();
  await expect(first.getByLabel("What happens")).toHaveValue("The lighthouse at dawn");

  await moveJobs(request, "finish");
  await page.getByRole("button", { name: "Save script" }).click();
  await expect(page).toHaveURL("/projects/night-signal/scenes/1");
  await expect(shots(page).nth(1)).toContainText("The lighthouse at dawn");
  expect(await asksBeforeLeaving(page)).toBe(false);
});

// While the script editor is open, a script is written: the jobs are queued through the API, as by another tab.

const saveScript = (page: Page) => page.getByRole("button", { name: "Save script" });
const openNewScript = (page: Page) => page.getByRole("button", { name: "Open the new script" });
const shotCard = (page: Page, number: number) => page.getByRole("group", { name: `Shot ${number}`, exact: true });

test("saving a script waits for another scene's to be written, then goes on with what was typed", async ({ page, request }) => {
  const call = await project(request, { scripted: true });
  await call("POST", "/projects/night-signal/scenes", { data: { direction: "The ship answers" } });
  await call("POST", "/projects/night-signal/scenes/2/jobs", { data: { step: "script" } });
  await moveJobs(request, "start");
  await openScene(page);
  const first = await openScript(page);
  await first.getByLabel("What happens").fill("The lighthouse at dawn");
  await expect(saveScript(page)).toBeDisabled();
  await expect(page.getByText("wait until the script being written is done to save")).toBeVisible();

  await moveJobs(request, "finish");
  await expect(saveScript(page)).toBeEnabled();
  await expect(first.getByLabel("What happens")).toHaveValue("The lighthouse at dawn");
  await expect(openNewScript(page)).toHaveCount(0);
  await saveScript(page).click();
  await expect(page).toHaveURL("/projects/night-signal/scenes/1");
  const { takes } = (await apiState(request)).scenes["night-signal"]["1"].slots.script;
  expect(takes).toHaveLength(2);
  expect(takes[1].content.shots[0].visual).toBe("The lighthouse at dawn");
});

/**
 * Opens the script editor while the scene's script is being written again, to a new direction, changes its first shot,
 * then has the job finish. Returns the first shot's card.
 */
async function editWhileWrittenAgain(page: Page, request: APIRequestContext) {
  const call = await project(request, { scripted: true });
  await call("PUT", "/projects/night-signal/scenes/1/direction", { data: { direction: "The signal stops" } });
  await call("POST", "/projects/night-signal/scenes/1/jobs", { data: { action: "redo", step: "script" } });
  await moveJobs(request, "start");
  await openScene(page);
  const first = await openScript(page);
  await first.getByLabel("What happens").fill("The lighthouse at dawn");
  await expect(saveScript(page)).toBeDisabled();
  await moveJobs(request, "finish");
  await expect(page.getByRole("status").filter({ hasText: "The scene's script has changed since this was opened" })).toBeVisible();
  return first;
}

test("a script edited while it's written again is kept, and saved over the new one knowingly", async ({ page, request }) => {
  const first = await editWhileWrittenAgain(page, request);
  await expect(saveScript(page)).toBeEnabled();
  await expect(first.getByLabel("What happens")).toHaveValue("The lighthouse at dawn");
  // Its shots are still called what they were in the script it started from.
  await expect(first).not.toContainText("was ");
  await page.getByRole("button", { name: "Move Shot 2 up" }).click();
  await expect(shotCard(page, 1)).toContainText("was Shot 2");
  await page.getByRole("button", { name: "Move Shot 1 down" }).click();

  await saveScript(page).click();
  await expect(page).toHaveURL("/projects/night-signal/scenes/1");
  const { takes, selected } = (await apiState(request)).scenes["night-signal"]["1"].slots.script;
  expect([takes.length, selected]).toEqual([3, 3]);
  expect(takes[1].content.summary).toBe("The signal stops.");
  expect(takes[2].content.shots.map(({ id, visual }: { id: string; visual: string }) => [id, visual])).toEqual([
    ["shot_01", "The lighthouse at dawn"],
    ["shot_02", "Mara looks up"],
  ]);
});

test("a script written again while it's edited can be opened instead, asking first", async ({ page, request }) => {
  const first = await editWhileWrittenAgain(page, request);
  const asked = page.getByRole("dialog", { name: "Open the new script?" });
  await openNewScript(page).click();
  await expect(asked).toContainText("Your changes aren't saved: opening it loses what's filled in here.");
  await asked.getByRole("button", { name: "Keep editing" }).click();
  await expect(asked).toBeHidden();
  await expect(first.getByLabel("What happens")).toHaveValue("The lighthouse at dawn");

  await openNewScript(page).click();
  await asked.getByRole("button", { name: "Open it" }).click();
  await expect(page.getByRole("textbox", { name: "Summary" })).toHaveValue("The signal stops.");
  await expect(first.getByLabel("What happens")).toHaveValue("The lighthouse at dusk");
  await expect(openNewScript(page)).toHaveCount(0);
  await expect(first).not.toContainText("was ");

  // What's changed is told from the new script now.
  const mara = shotCard(page, 2).getByRole("checkbox", { name: "Mara" });
  await mara.uncheck();
  await mara.check();
  await page.getByRole("link", { name: "Cancel" }).click();
  await expect(page).toHaveURL("/projects/night-signal/scenes/1");
});

test("opening the new script takes away why the last save was refused", async ({ page, request }) => {
  const call = await project(request, { scripted: true });
  await call("POST", "/projects/night-signal/scenes/1/jobs", { data: { action: "redo", step: "script" } });
  await openScene(page);
  const first = await openScript(page);
  // Saved before the editor hears that the script's job has started.
  await page.route("**/live/**", (route) => route.abort());
  await first.getByLabel("What happens").fill("The lighthouse at dawn");
  await moveJobs(request, "start");
  await saveScript(page).click();
  await expect(formError(page)).toContainText("nothing else can be changed until it's done");
  await page.unroute("**/live/**");

  await moveJobs(request, "finish");
  await openNewScript(page).click();
  await page.getByRole("dialog", { name: "Open the new script?" }).getByRole("button", { name: "Open it" }).click();
  await expect(first.getByLabel("What happens")).toHaveValue("The lighthouse at dusk");
  await expect(formError(page)).toHaveCount(0);
});

test("the shots of a script that's opened in place of another start afresh", async ({ page, request }) => {
  const call = await project(request, { scripted: true });
  await call("POST", "/projects/night-signal/characters", { data: { name: "Kane", description: "A captain" } });
  const { content } = (await apiState(request)).scenes["night-signal"]["1"].slots.script.takes[0];
  content.shots[1].characters = ["kane", "mara"];
  await call("PUT", "/projects/night-signal/scenes/1/script", { data: content });
  await call("POST", "/projects/night-signal/scenes/1/jobs", { data: { action: "redo", step: "script" } });
  await openScene(page);
  const first = await openScript(page);
  await first.getByLabel("What happens").fill("The lighthouse at dawn");
  await moveJobs(request, "finish");
  await openNewScript(page).click();
  await page.getByRole("dialog", { name: "Open the new script?" }).getByRole("button", { name: "Open it" }).click();

  // Kane was first in the old script's shot, and is new to this one's, so he goes last.
  await expect(shotCard(page, 2).getByRole("checkbox", { name: "Kane" })).not.toBeChecked();
  await shotCard(page, 2).getByRole("checkbox", { name: "Kane" }).check();
  await saveScript(page).click();
  await expect(page).toHaveURL("/projects/night-signal/scenes/1");
  const { takes } = (await apiState(request)).scenes["night-signal"]["1"].slots.script;
  expect(takes.at(-1).content.shots[1].characters).toEqual(["mara", "kane"]);
});

test("a script written again is opened without asking once what was typed is taken back", async ({ page, request }) => {
  const first = await editWhileWrittenAgain(page, request);
  await first.getByLabel("What happens").fill("The lighthouse at dusk");
  await expect(page.getByRole("textbox", { name: "Summary" })).toHaveValue("Mara hears the signal.");
  await openNewScript(page).click();
  await expect(page.getByRole("textbox", { name: "Summary" })).toHaveValue("The signal stops.");
  await expect(openNewScript(page)).toHaveCount(0);
});

test("an untouched script editor goes on from the script written meanwhile", async ({ page, request }) => {
  const call = await project(request);
  await call("POST", "/projects/night-signal/scenes", { data: { direction: "Mara hears the signal" } });
  await call("POST", "/projects/night-signal/scenes/1/jobs", { data: { step: "script" } });
  await moveJobs(request, "start");
  await openScene(page);
  await page.goto("/projects/night-signal/scenes/1/script");
  await expect(page.getByRole("heading", { name: "Write the script", level: 1 })).toBeVisible();
  await expect(saveScript(page)).toBeDisabled();

  await moveJobs(request, "finish");
  await expect(page.getByRole("heading", { name: "Edit the script", level: 1 })).toBeVisible();
  await expect(page.getByRole("textbox", { name: "Summary" })).toHaveValue("Mara hears the signal.");
  await expect(shotCard(page, 1).getByLabel("What happens")).toHaveValue("The lighthouse at dusk");
  await expect(shotCard(page, 2).getByLabel("What happens")).toHaveValue("Mara looks up");
  await expect(saveScript(page)).toBeEnabled();
  await expect(openNewScript(page)).toHaveCount(0);
});

test("the script editor follows jobs queued before it opened, one of which fails", async ({ page, request }) => {
  const call = await project(request, { scripted: true });
  await call("POST", "/projects/night-signal/scenes", { data: { direction: "The ship answers" } });
  await call("POST", "/projects/night-signal/scenes/1/jobs", { data: { action: "redo", step: "script" } });
  await call("POST", "/projects/night-signal/scenes/2/jobs", { data: { step: "script" } });
  await openScene(page);
  const first = await openScript(page);
  await first.getByLabel("What happens").fill("The lighthouse at dawn");
  await expect(saveScript(page)).toBeEnabled();

  await moveJobs(request, "start");
  await expect(saveScript(page)).toBeDisabled();
  await moveJobs(request, "fail", "The text model is overloaded");
  await expect(saveScript(page)).toBeEnabled();
  await expect(openNewScript(page)).toHaveCount(0);
  await moveJobs(request, "start");
  await expect(saveScript(page)).toBeDisabled();
  await moveJobs(request, "finish");
  await expect(saveScript(page)).toBeEnabled();
  await expect(openNewScript(page)).toHaveCount(0);
  await expect(first.getByLabel("What happens")).toHaveValue("The lighthouse at dawn");
});

// Why writing the script failed, above "Save script".
const scriptFailed = (page: Page) => page.getByTestId("script-failed");

test("the script editor says why writing the script again failed, as it happens and when it's opened after", async ({ page, request }) => {
  const call = await project(request, { scripted: true });
  const again = () => call("POST", "/projects/night-signal/scenes/1/jobs", { data: { action: "redo", step: "script" } });
  await again();
  await openScene(page);
  await openScript(page);
  await expect(scriptFailed(page)).toHaveCount(0);

  await moveJobs(request, "start");
  await expect(saveScript(page)).toBeDisabled();
  await moveJobs(request, "fail", "The text model is overloaded");
  await expect(saveScript(page)).toBeEnabled();
  // It came while the editor was open, where it's why saving is offered again: an alert.
  await expect(scriptFailed(page)).toHaveText("Writing another take of the script failed: The text model is overloaded");
  await expect(scriptFailed(page)).toHaveRole("alert");
  await expect(openNewScript(page)).toHaveCount(0);

  // Opened after it, the editor says it as part of the page, with the way to the script's takes, which say it too.
  await page.reload();
  await expect(scriptFailed(page)).toHaveText("Writing another take of the script failed: The text model is overloaded");
  await expect(scriptFailed(page)).not.toHaveRole("alert");
  await page.getByRole("link", { name: "See its takes" }).click();
  await expect(page).toHaveURL("/projects/night-signal/scenes/1?output=script");
  await expect(drawer(page)).toContainText("The text model is overloaded");

  // While it's written again the last failure isn't said, and failing again is news, in the same words too: it's a
  // second failure.
  await again();
  await openScript(page);
  await expect(scriptFailed(page)).not.toHaveRole("alert");
  await moveJobs(request, "start");
  await expect(saveScript(page)).toBeDisabled();
  await expect(scriptFailed(page)).toHaveCount(0);
  await moveJobs(request, "fail", "The text model is overloaded");
  await expect(scriptFailed(page)).toHaveText("Writing another take of the script failed: The text model is overloaded");
  await expect(scriptFailed(page)).toHaveRole("alert");

  // And in other words.
  await again();
  await page.reload();
  await expect(scriptFailed(page)).not.toHaveRole("alert");
  await moveJobs(request, "start");
  await expect(saveScript(page)).toBeDisabled();
  await expect(scriptFailed(page)).toHaveCount(0);
  await moveJobs(request, "fail", "The text model's limit for the day is used up");
  await expect(scriptFailed(page)).toHaveText("Writing another take of the script failed: The text model's limit for the day is used up");
  await expect(scriptFailed(page)).toHaveRole("alert");

  // Saved by hand, the script has a take that nothing failed at.
  await shotCard(page, 1).getByLabel("What happens").fill("The lighthouse at dawn");
  await saveScript(page).click();
  await expect(page).toHaveURL("/projects/night-signal/scenes/1");
  await openScript(page);
  await expect(shotCard(page, 1).getByLabel("What happens")).toHaveValue("The lighthouse at dawn");
  await expect(scriptFailed(page)).toHaveCount(0);
  const { takes, error } = (await apiState(request)).scenes["night-signal"]["1"].slots.script;
  expect([takes.length, error]).toEqual([2, null]);
});

test("a change of the script that fails brings back why writing it failed, without announcing it again", async ({ page, request }) => {
  const call = await project(request, { scripted: true });
  await call("POST", "/projects/night-signal/scenes/1/jobs", { data: { action: "redo", step: "script" } });
  await moveJobs(request, "fail", "The text model is overloaded");
  // A change of the script's take, as its takes queue one.
  await call("POST", "/projects/night-signal/scenes/1/slots/script/changes", { data: { take: 1, change: "Set it at night" } });
  await openScene(page);
  await openScript(page);
  await expect(scriptFailed(page)).toHaveText("Writing another take of the script failed: The text model is overloaded");
  await expect(scriptFailed(page)).not.toHaveRole("alert");

  // The change rewrites the script, so the last failure isn't said meanwhile.
  await moveJobs(request, "start");
  await expect(saveScript(page)).toBeDisabled();
  await expect(scriptFailed(page)).toHaveCount(0);
  // Why the change failed isn't the script's to keep: the reason it had is back, as it was, and is no news.
  await moveJobs(request, "fail", "The text model's limit for the day is used up");
  await expect(saveScript(page)).toBeEnabled();
  await expect(scriptFailed(page)).toHaveText("Writing another take of the script failed: The text model is overloaded");
  await expect(scriptFailed(page)).not.toHaveRole("alert");
  const { jobs, scenes } = await apiState(request);
  expect([jobs.at(-1).kind, jobs.at(-1).status]).toEqual(["change_take", "failed"]);
  expect(scenes["night-signal"]["1"].slots.script.error).toBe("The text model is overloaded");
});

test("a script the model failed to write says why in the editor, until it's written by hand", async ({ page, request }) => {
  const call = await project(request);
  await call("POST", "/projects/night-signal/scenes", { data: { direction: "Mara hears the signal" } });
  await call("POST", "/projects/night-signal/scenes/1/jobs", { data: { step: "script" } });
  await moveJobs(request, "fail", "The text model is overloaded");
  await openScene(page);
  await page.getByRole("link", { name: "Write it yourself" }).click();
  await expect(page.getByRole("heading", { name: "Write the script", level: 1 })).toBeVisible();
  // Come to from the scene's page, which says it too: part of the page, not news.
  await expect(scriptFailed(page)).toHaveText("Writing the script failed: The text model is overloaded");
  await expect(scriptFailed(page)).not.toHaveRole("alert");

  await page.getByRole("textbox", { name: "Summary" }).fill("The lamp lights itself.");
  await page.getByRole("group", { name: "Shot 1" }).getByLabel("What happens").fill("The lamp flickers on");
  await saveScript(page).click();
  await expect(page).toHaveURL("/projects/night-signal/scenes/1");
  await expect(page.getByRole("region", { name: "Script" })).not.toContainText("The text model is overloaded");
  expect((await apiState(request)).scenes["night-signal"]["1"].slots.script.error).toBeNull();
});

test("the script editor keeps what was typed when the session ends, says so, and saves once it's logged in again", async ({
  page,
  context,
  request,
}) => {
  const call = await project(request, { scripted: true });
  // Writing the script again failed earlier, which the editor says above its buttons too.
  await call("POST", "/projects/night-signal/scenes/1/jobs", { data: { action: "redo", step: "script" } });
  await moveJobs(request, "fail", "The text model is overloaded");
  await call("POST", "/projects/night-signal/scenes", { data: { direction: "The ship answers" } });
  await call("POST", "/projects/night-signal/scenes/2/jobs", { data: { step: "script" } });
  await openScene(page);
  const first = await openScript(page);
  await first.getByLabel("What happens").fill("The lighthouse at dawn");
  await expect(saveScript(page)).toBeEnabled();

  // Saving now would go to the login page without the script, so it's held back.
  await endSession(context, request);
  const refused = page.getByTestId("session-refused");
  await expect(refused).toContainText("Your session has ended");
  await expect(refused).toHaveRole("alert");
  await expect(saveScript(page)).toBeDisabled();
  await expect(scriptFailed(page)).toHaveText("Writing another take of the script failed: The text model is overloaded");
  await expect(page).toHaveURL("/projects/night-signal/scenes/1/script");
  await expect(first.getByLabel("What happens")).toHaveValue("The lighthouse at dawn");
  // In another tab: this one has the script.
  const again = page.getByRole("link", { name: "Log in again" });
  await expect(again).toHaveAttribute("target", "_blank");
  const [other] = await Promise.all([context.waitForEvent("page"), again.click()]);
  await logIn(other, "alice", ALICE_PASSWORD);
  await expect(other).toHaveURL("/");

  // Back in the editor's tab, the check that brings fails for another reason, once. It's made again by itself, hears
  // that the session is taken again, and goes on following the jobs: saving waits for the other scene's script as
  // before.
  await failNextCheck(page);
  const unanswered = jobsChecked(page);
  await comeBackTo(page);
  expect((await unanswered).status()).toBe(500);
  await expect(refused).toHaveCount(0);
  await expect(saveScript(page)).toBeEnabled();
  await moveJobs(request, "start");
  await expect(saveScript(page)).toBeDisabled();
  await moveJobs(request, "finish");
  await expect(saveScript(page)).toBeEnabled();
  await expect(first.getByLabel("What happens")).toHaveValue("The lighthouse at dawn");
  await saveScript(page).click();
  await expect(page).toHaveURL("/projects/night-signal/scenes/1");
  const { takes } = (await apiState(request)).scenes["night-signal"]["1"].slots.script;
  expect(takes).toHaveLength(2);
  expect(takes[1].content.shots[0].visual).toBe("The lighthouse at dawn");
});

test("what writing a script, and changing a take, costs is said beside the button that starts it", async ({ page, request }) => {
  const call = await project(request);
  await call("POST", "/projects/night-signal/scenes", { data: { direction: "Mara hears the signal" } });
  await openScene(page);
  const card = page.getByRole("region", { name: "Script" });
  await expect(card).toContainText("Writing it costs about $0.05.");
  await card.getByRole("button", { name: "Write script" }).click();
  await expect(card.getByRole("button", { name: "Writing…" })).toBeVisible();
  await moveJobs(request, "finish");
  await card.getByRole("button", { name: "Write another take" }).click();
  const question = page.getByRole("dialog", { name: "Write another take of the script?" });
  await expect(question).toContainText("Writing it costs");
  await question.getByRole("button", { name: "Not now" }).click();

  await page.goto("/projects/night-signal/scenes/1?output=script");
  await expect(page.getByTestId("script-change")).toContainText("A change costs at least $0.05.");
});

test("the script editor keeps what was typed when a save gets no answer, or meets a session that's just ended", async ({
  page,
  context,
  request,
}) => {
  await project(request, { scripted: true });
  await openScene(page);
  const first = await openScript(page);
  const typed = first.getByLabel("What happens");
  await typed.fill("The lighthouse at dawn");

  await page.context().setOffline(true);
  await saveScript(page).click();
  await expect(page.getByRole("alert").filter({ hasText: "Mythra didn't answer, so this may or may not be saved." })).toBeVisible();
  await page.context().setOffline(false);

  // A page from before Mythra was updated, whose actions the server doesn't know: trying again never helps.
  const unknown = { status: 404, headers: { "x-nextjs-action-not-found": "1" }, contentType: "text/plain", body: "Server action not found." };
  await page.route("**/scenes/1/script", (route) => (route.request().method() === "POST" ? route.fulfill(unknown) : route.fallback()));
  await saveScript(page).click();
  await expect(page.getByRole("alert").filter({ hasText: "Mythra has been updated since this page was opened" })).toBeVisible();
  await expect(typed).toHaveValue("The lighthouse at dawn");
  await page.unroute("**/scenes/1/script");

  // No job is followed, so nothing finds out before the save.
  await endSession(context, request);
  await saveScript(page).click();
  const refused = page.getByTestId("session-refused");
  await expect(refused).toContainText("Your session has ended");
  await expect(typed).toHaveValue("The lighthouse at dawn");
  const [other] = await Promise.all([context.waitForEvent("page"), page.getByRole("link", { name: "Log in again" }).click()]);
  await logIn(other, "alice", ALICE_PASSWORD);
  await expect(other).toHaveURL("/");
  await comeBackTo(page);
  await expect(refused).toHaveCount(0);
  await saveScript(page).click();
  await expect(page).toHaveURL("/projects/night-signal/scenes/1");
  const { takes } = (await apiState(request)).scenes["night-signal"]["1"].slots.script;
  expect(takes.at(-1)!.content.shots[0].visual).toBe("The lighthouse at dawn");
});

test("a shot gets an end frame and matches an earlier shot in the script editor", async ({ page, request }) => {
  await project(request, { scripted: true });
  await openScene(page);
  await page.getByRole("link", { name: "Edit script" }).click();

  const second = page.getByRole("group", { name: "Shot 2", exact: true });
  await second.getByRole("checkbox", { name: "Ends on an end frame" }).check();
  await page.getByRole("button", { name: "Save script" }).click();
  await expect(page.getByRole("alert").filter({ hasText: "Shot 2" })).toHaveText(
    "Shot 2: describe the last frame it ends on, or take its end frame off",
  );
  await second.getByLabel(/^Last frame/).fill("Mara at the lamp, looking out to sea");
  await second.getByLabel("Matches").selectOption({ label: "Shot 1" });
  await page.getByRole("button", { name: "Save script" }).click();

  await expect(page).toHaveURL("/projects/night-signal/scenes/1");
  const script = (await apiState(request)).scenes["night-signal"]["1"].slots.script.takes[1].content;
  expect(script.shots[1]).toMatchObject({ last_frame: "Mara at the lamp, looking out to sea", match_shot: "shot_01", keyframe: true });
  // Only the shot that ends on one has an end frame.
  await expect(page.getByRole("columnheader", { name: "End frame" })).toBeVisible();
  await expect(shots(page).nth(1)).toContainText("Not used");
  await expect(shots(page).nth(2).getByRole("link", { name: /^End frame: / })).toBeVisible();
});

test("a shot cropped out of an earlier shot's keyframe shows where it's cut, which can be moved", async ({ page, request }) => {
  const call = await project(request, { scripted: true });
  await openScene(page);
  await page.getByRole("link", { name: "Edit script" }).click();
  const second = page.getByRole("group", { name: "Shot 2", exact: true });
  await second.getByLabel("Matches").selectOption({ label: "Shot 1" });
  await second.getByRole("checkbox", { name: "Cropped out of that shot's keyframe" }).check();
  await page.getByRole("button", { name: "Save script" }).click();
  await expect(page).toHaveURL("/projects/night-signal/scenes/1");
  const script = (await apiState(request)).scenes["night-signal"]["1"].slots.script.takes[1].content;
  expect(script.shots[1]).toMatchObject({ match_shot: "shot_01", crop: true });
  await produceScene(call, request);
  await page.reload();

  await shots(page).nth(2).getByRole("link", { name: "Keyframe: Done, take 1" }).click();
  await expect(page).toHaveURL("/projects/night-signal/scenes/1?output=keyframe/shot_02");
  await expect(drawer(page).getByRole("heading", { name: "Cropped out of Shot 1's keyframe" })).toBeVisible();
  await expect(drawer(page).getByRole("button", { name: /Take 1/ })).toContainText("Cropped from take 1 of Shot 1's keyframe");
  await expect(drawer(page)).toContainText("Placed around the shot's characters");

  const box = drawer(page).getByTestId("crop-box");
  await box.focus();
  await page.keyboard.press("ArrowRight");
  await expect(drawer(page)).toContainText("Crop to cut the keyframe here.");
  await drawer(page).getByRole("button", { name: "Crop", exact: true }).click();
  await expect(jobsBar(page)).toBeVisible();
  const slot = () => apiState(request).then((state) => state.scenes["night-signal"]["1"].slots["keyframe/shot_02"]);
  await expect.poll(async () => (await slot()).settings.crop).toEqual({ x: 0.26, y: 0.1, width: 0.5 });
  await moveJobs(request, "finish");
  await expect(drawer(page).getByRole("button", { name: /Take 2/ })).toContainText("In use");

  // Cleared, it's placed around the shot's characters again.
  await drawer(page).getByRole("button", { name: "Let Mythra place it" }).click();
  await expect(drawer(page)).toContainText("Placed around the shot's characters");
  expect((await slot()).settings.crop).toBeNull();
});

test("a keyframe's take is cropped into a new take in use, without a model", async ({ page, request }) => {
  const call = await project(request, { scripted: true });
  await produceScene(call, request);
  await openScene(page);

  await shots(page).nth(1).getByRole("link", { name: "Keyframe: Done, take 1" }).click();
  await expect(page).toHaveURL("/projects/night-signal/scenes/1?output=keyframe/shot_01");
  await drawer(page).getByRole("button", { name: "Crop take 1" }).click();
  await expect(drawer(page).getByRole("heading", { name: "Crop take 1" })).toBeVisible();
  await expect(drawer(page).getByTestId("crop-dependents")).toContainText("puts out of date");

  const box = drawer(page).getByTestId("crop-box");
  await box.focus();
  await page.keyboard.press("ArrowRight");
  await page.keyboard.press("-");
  await drawer(page).getByRole("button", { name: "Crop", exact: true }).click();

  // Made at once, without a job.
  await expect(drawer(page).getByRole("button", { name: /Take 2/ })).toContainText("In use");
  await expect(drawer(page).getByRole("button", { name: /Take 2/ })).toContainText("Cropped from take 1");
  await expect(drawer(page).getByRole("button", { name: /Take 2/ })).not.toContainText("keyframe");
  await expect(jobsBar(page)).toBeHidden();
  const slot = (await apiState(request)).scenes["night-signal"]["1"].slots["keyframe/shot_01"];
  expect(slot.takes[1]).toMatchObject({ source: "cropped", inputs: [{ output: "keyframe/shot_01", take: 1 }] });
  // The form closes on the new take, which can be cropped in turn.
  await expect(drawer(page).getByRole("button", { name: "Crop take 2" })).toBeVisible();
});

test("the script editor says how many reference images each shot has, and what a model leaves out", async ({ page, request }) => {
  const call = await project(request, { scripted: true });
  await call("POST", "/projects/night-signal/assets/character/mara/images", { data: { label: "Side" } });
  await openScene(page);
  await page.getByRole("link", { name: "Edit script" }).click();

  // The fake API's video model takes one reference image, its keyframe model four.
  const first = page.getByRole("group", { name: "Shot 1", exact: true });
  await expect(first).toContainText("1 reference image for this shot: the keyframe takes up to 4 and the video takes up to 1.");
  await expect(first).not.toContainText("leaves out");
  const second = page.getByRole("group", { name: "Shot 2", exact: true });
  await expect(second).toContainText("The video takes only 1, so it leaves out Lighthouse.");
  await second.getByRole("checkbox", { name: "Main" }).check();
  await second.getByRole("checkbox", { name: "Side" }).check();
  await expect(second).toContainText("3 reference images for this shot");
  await expect(second).toContainText("The video takes only 1, so it leaves out Mara (Side) and Lighthouse.");
});

test("a scene's first script can be written by hand", async ({ page, request }) => {
  await project(request);
  const call = await asAlice(request);
  await call("POST", "/projects/night-signal/scenes", { data: {} });
  await openScene(page);
  await page.getByRole("link", { name: "Write it yourself" }).click();
  await expect(page.getByRole("heading", { name: "Write the script", level: 1 })).toBeVisible();

  await page.getByRole("button", { name: "Save script" }).click();
  await expect(formError(page)).toHaveText("Give the script a summary: later scenes are written from it");
  await page.getByRole("textbox", { name: "Summary" }).fill("The lamp lights itself.");
  await page.getByRole("combobox", { name: /^Music/ }).selectOption({ label: "New music" });
  await page.getByLabel("What it sounds like").fill("A music box");
  await page.getByLabel("In the captions").fill("Music box playing");
  const shot = page.getByRole("group", { name: "Shot 1" });
  await shot.getByLabel("What happens").fill("The lamp flickers on");
  await shot.getByLabel("Location").selectOption({ label: "Lighthouse" });
  await shot.getByRole("checkbox", { name: "Mara" }).check();
  await expect(shot.getByLabel("Starts at (s)")).toBeHidden();
  await shot.getByLabel("Words").fill("It lit itself.");
  await shot.getByLabel("Starts at (s)").fill("late");
  await page.getByRole("button", { name: "Save script" }).click();
  await expect(formError(page)).toHaveText("Shot 1: start its line at 0 seconds or later");
  await shot.getByLabel("Starts at (s)").fill("1.5");
  await page.getByRole("button", { name: "Save script" }).click();

  await expect(page).toHaveURL("/projects/night-signal/scenes/1");
  await expect(page.getByText("The lamp lights itself.")).toBeVisible();
  await expect(shots(page)).toHaveCount(2);
  await expect(page.getByRole("region", { name: "Who and what is in it" })).toContainText("Mara");
});
