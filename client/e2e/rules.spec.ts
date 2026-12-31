import { expect, test, type Page } from "@playwright/test";

import { ALICE_PASSWORD, apiState, jobsBar, leaveAndComeBack, logIn, moveJobs, openScene, project, resetApi } from "./helpers";

test.beforeEach(async ({ request }) => {
  await resetApi(request);
});

const SEATING = "At the table, Mara sits at the head and the keeper on her left.";
const drawer = (page: Page) => page.getByRole("dialog");
const scriptCard = (page: Page) => page.getByRole("region", { name: "Script" });

test("a project's rules are written in its form and saved with it", async ({ page, request }) => {
  await project(request);
  await logIn(page, "alice", ALICE_PASSWORD);
  await expect(page).toHaveURL("/");
  await page.goto("/projects/night-signal/edit");

  await page.getByRole("button", { name: "Add rule" }).click();
  await page.getByRole("textbox", { name: "Rule 1" }).fill(`  ${SEATING}`);
  await page.getByRole("button", { name: "Add rule" }).click();
  await page.getByRole("textbox", { name: "Rule 2" }).fill("Nobody smiles.");
  await page.getByRole("group", { name: "Rule 2" }).getByRole("button", { name: "Remove rule" }).click();
  await page.getByRole("button", { name: "Save changes" }).click();
  await expect(page).toHaveURL("/projects/night-signal");
  expect((await apiState(request)).projects[0].rules).toEqual([SEATING]);

  await page.goto("/projects/night-signal/edit");
  await expect(page.getByRole("textbox", { name: "Rule 1" })).toHaveValue(SEATING);
});

test("a script written before a rule says so, and the text model applies it to every shot", async ({ page, request }) => {
  const call = await project(request, { scripted: true });
  await call("PUT", "/projects/night-signal/rules", { data: { rules: [SEATING] } });
  await openScene(page);

  const note = scriptCard(page).getByTestId("script-rules");
  await expect(note).toContainText(`Written before a rule: “${SEATING}”.`);
  await note.getByRole("link", { name: "Apply it" }).click();
  await expect(drawer(page).getByTestId("rules-not-kept")).toContainText(SEATING);
  await drawer(page).getByRole("button", { name: "Apply the rules" }).click();
  await expect(jobsBar(page)).toContainText("Change of script take 1 · Scene 1");
  const queued = (await apiState(request)).jobs.at(-1);
  expect([queued.kind, queued.step, queued.take, queued.change, queued.shots, queued.keep_as_rule]).toEqual([
    "change_take", "script", 1, "", null, false,
  ]);

  await moveJobs(request, "finish");
  await expect(drawer(page).getByRole("button", { name: /Take 2/ })).toContainText("Changed from take 1");
  await expect(drawer(page).getByTestId("rules-not-kept")).toHaveCount(0);
  await page.keyboard.press("Escape");
  await expect(scriptCard(page).getByTestId("script-rules")).toHaveCount(0);
});

test("a change of the shots chosen can be kept as a rule for every script after", async ({ page, request }) => {
  await project(request, { scripted: true });
  await openScene(page);

  await scriptCard(page).getByRole("link", { name: "Ask for a change" }).click();
  const form = drawer(page).getByTestId("script-change");
  // Without rules there's nothing to apply, so it needs words.
  await expect(form.getByRole("button", { name: "Apply the rules" })).toBeDisabled();
  await form.getByLabel(/Change take 1/).fill(SEATING);
  await form.getByLabel("Only the shots chosen").check();
  await expect(form.getByRole("button", { name: "Change the script" })).toBeDisabled();
  await form.getByRole("checkbox", { name: /Shot 2/ }).check();
  await form.getByLabel(/Keep it as a rule/).check();
  await form.getByRole("button", { name: "Change the script" }).click();
  await expect(jobsBar(page)).toContainText("Change of script take 1 · Scene 1");
  const queued = (await apiState(request)).jobs.at(-1);
  expect([queued.take, queued.change, queued.shots, queued.keep_as_rule]).toEqual([1, SEATING, ["shot_02"], true]);

  await moveJobs(request, "finish");
  const take = drawer(page).getByRole("button", { name: /Take 2/ });
  await expect(take).toContainText("Changed from take 1");
  const shots = drawer(page).getByRole("listitem").filter({ hasText: /^Shot \d/ });
  await expect(shots.nth(0)).not.toContainText(SEATING);
  await expect(shots.nth(1)).toContainText(SEATING);
  expect((await apiState(request)).projects[0].rules).toEqual([SEATING]);
  // Only shot 2 was checked against the rule, so the script still says it was written before it.
  await expect(drawer(page).getByTestId("rules-not-kept")).toContainText(SEATING);
});

test("a change of the script starts afresh on Back, showing only what it would send", async ({ page, request }) => {
  await project(request, { scripted: true });
  await openScene(page);
  await scriptCard(page).getByRole("link", { name: "Ask for a change" }).click();
  await expect(page).toHaveURL("/projects/night-signal/scenes/1?output=script");
  const form = drawer(page).getByTestId("script-change");
  const words = form.getByLabel(/Change take 1/);
  await words.fill(SEATING);
  await form.getByLabel("Only the shots chosen").check();
  await form.getByRole("checkbox", { name: /Shot 1/ }).check();
  await form.getByLabel(/Keep it as a rule/).check();

  await leaveAndComeBack(page, words);
  await expect(words).toHaveValue("");
  await expect(form.getByLabel("Every shot")).toBeChecked();
  await expect(form.getByLabel(/Keep it as a rule/)).not.toBeChecked();
});

test("rules are applied to every script written before them, and again to one that failed", async ({ page, request }) => {
  const call = await project(request, { scripted: true });
  for (const scene of [2, 3]) {
    await call("POST", "/projects/night-signal/scenes", { data: { direction: "The signal again" } });
    await call("POST", `/projects/night-signal/scenes/${scene}/jobs`, { data: { step: "script" } });
    await moveJobs(request, "finish");
  }
  await call("PUT", "/projects/night-signal/rules", { data: { rules: [SEATING] } });
  // Scene 3's script is out of date, so it's to be written again rather than changed.
  await call("PUT", "/projects/night-signal/scenes/3/direction", { data: { direction: "The signal stops" } });
  await logIn(page, "alice", ALICE_PASSWORD);
  await expect(page).toHaveURL("/");
  await page.goto("/projects/night-signal");

  const note = page.getByRole("complementary", { name: "Scripts written without a rule" });
  await expect(note).toContainText("The scripts of scenes 1 and 2 were written without one of the project's rules:");
  await expect(note.getByRole("listitem")).toHaveText([SEATING]);
  await expect(note).toContainText("The script of scene 3 isn't up to date. Written again, it keeps to every rule");
  await note.getByRole("button", { name: "Apply to these 2 scenes" }).click();
  const asks = page.getByRole("dialog", { name: "Apply the rules to 2 scenes?" });
  await expect(asks).toContainText("about $0.10 in all");
  await asks.getByRole("button", { name: "Apply the rules" }).click();
  await expect(jobsBar(page)).toContainText("Change of script take 1 · Scene 1");
  // What's left is the one that's out of date, which the button doesn't touch.
  await expect(note.getByRole("button")).toHaveCount(0);
  await expect(note).toContainText("The script of scene 3 isn't up to date");
  const queued = (await apiState(request)).jobs.slice(-2);
  expect(
    queued.map((job: Record<string, unknown>) => [job.kind, job.step, job.scene, job.take, job.change, job.shots]),
  ).toEqual([
    ["change_take", "script", 1, 1, "", null],
    ["change_take", "script", 2, 1, "", null],
  ]);

  await moveJobs(request, "finish");
  await moveJobs(request, "fail", "The model's script isn't JSON");
  await expect(jobsBar(page)).toContainText("Change of script take 1 · Scene 2 failed: The model's script isn't JSON");
  // Only the one that failed is left to apply them to.
  await expect(note).toContainText("The script of scene 2 was written without one of the project's rules");
  await note.getByRole("button", { name: "Apply to scene 2" }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Apply the rules" }).click();
  await expect(jobsBar(page)).toContainText("Change of script take 1 · Scene 2");

  // Edited by hand before its turn, it stays as it was left.
  const script = await call("GET", "/projects/night-signal/scenes/2/script");
  await call("PUT", "/projects/night-signal/scenes/2/script", { data: { ...script, summary: "Mara answers." } });
  await moveJobs(request, "finish");
  await expect(jobsBar(page)).toContainText("Change of script take 1 · Scene 2 failed: take 2 is in use now");
  expect((await call("GET", "/projects/night-signal/scenes/2/script")).summary).toBe("Mara answers.");
});

test("a shot's row asks for a change of that shot alone", async ({ page, request }) => {
  await project(request, { scripted: true });
  await openScene(page);
  await page.getByRole("link", { name: "Ask for a change of Shot 2" }).click();
  await expect(page).toHaveURL("/projects/night-signal/scenes/1?output=script&shot=shot_02");
  const form = drawer(page).getByTestId("script-change");
  await expect(form.getByLabel(/Change take 1/)).toBeFocused();
  await expect(form.getByLabel(/Change take 1/)).toBeInViewport();
  await expect(form.getByLabel("Only the shots chosen")).toBeChecked();
  await expect(form.getByRole("checkbox", { name: /Shot 2/ })).toBeChecked();
  await expect(form.getByRole("checkbox", { name: /Shot 1/ })).not.toBeChecked();
  await page.keyboard.type("She sits down");
  await form.getByRole("button", { name: "Change the script" }).click();
  await expect(jobsBar(page)).toContainText("Change of script take 1 · Scene 1");
  const queued = (await apiState(request)).jobs.at(-1);
  expect([queued.kind, queued.step, queued.take, queued.change, queued.shots]).toEqual([
    "change_take", "script", 1, "She sits down", ["shot_02"],
  ]);

  // The new take's form has the same shot, for another go.
  await moveJobs(request, "finish");
  await expect(form.getByLabel(/Change take 2/)).toHaveValue("");
  await expect(form.getByLabel("Only the shots chosen")).toBeChecked();
  await expect(form.getByRole("checkbox", { name: /Shot 2/ })).toBeChecked();
  // The script's own link asks about every shot, as before.
  await page.keyboard.press("Escape");
  await expect(page).toHaveURL("/projects/night-signal/scenes/1");
  await scriptCard(page).getByRole("link", { name: "Ask for a change" }).click();
  await expect(form.getByLabel("Every shot")).toBeChecked();
});

test("words typed for the next shot stay as the change before is made", async ({ page, request }) => {
  await project(request, { scripted: true });
  await openScene(page);
  await page.getByRole("link", { name: "Ask for a change of Shot 1" }).click();
  const form = drawer(page).getByTestId("script-change");
  await form.getByLabel("Change take 1: Shot 1").fill("At dusk");
  await form.getByLabel(/Keep it as a rule/).check();
  await form.getByRole("button", { name: "Change the script" }).click();
  await expect(jobsBar(page)).toContainText("Change of script take 1 · Scene 1");
  // The next words aren't a rule because the last ones were.
  await form.getByLabel("Change take 1: Shot 1").fill("Rain");
  await expect(form.getByLabel(/Keep it as a rule/)).not.toBeChecked();
  await page.keyboard.press("Escape");
  await page.getByRole("link", { name: "Ask for a change of Shot 2" }).click();
  await form.getByLabel("Change take 1: Shot 2").fill("She sits");
  await moveJobs(request, "finish");

  await expect(form.getByLabel("Change take 2: Shot 2")).toHaveValue("She sits");
  await page.keyboard.type(" down");
  await expect(form.getByLabel("Change take 2: Shot 2")).toHaveValue("She sits down");
  await form.getByRole("button", { name: "Change the script" }).click();
  await expect.poll(async () => (await apiState(request)).jobs.at(-1)).toMatchObject({ take: 2, change: "She sits down", shots: ["shot_02"] });
});

test("a change names every shot chosen, and keeps its words when it failed", async ({ page, request }) => {
  const call = await project(request, { scripted: true });
  await call("POST", "/projects/night-signal/scenes/1/slots/script/changes", { data: { take: 1, change: "At dusk", shots: ["shot_01"] } });
  await moveJobs(request, "finish");
  await openScene(page);
  await page.getByRole("link", { name: "Ask for a change of Shot 2" }).click();
  const form = drawer(page).getByTestId("script-change");
  await form.getByRole("checkbox", { name: /Shot 1/ }).check();
  await form.getByLabel("Change take 2: Shots 1 and 2").fill("Everyone sits");
  await form.getByLabel(/Keep it as a rule/).check();
  await form.getByRole("button", { name: "Change the script" }).click();
  await expect(jobsBar(page)).toContainText("Change of script take 2 · Scene 1");
  await moveJobs(request, "fail", "The model's script isn't JSON");
  await expect(jobsBar(page)).toContainText("failed: The model's script isn't JSON");

  // Another take is looked at and left again: nothing was made of the words, so they're there to send again.
  await drawer(page).getByRole("button", { name: /^Take 1/ }).click();
  await drawer(page).getByRole("button", { name: /^Take 2/ }).click();
  await expect(form.getByLabel("Change take 2: Shots 1 and 2")).toHaveValue("Everyone sits");
  // Amended, they're for the same shots, and still to be kept as a rule.
  await form.getByLabel(/Change take 2/).fill("Everyone sits down");
  await expect(form.getByLabel("Change take 2: Shots 1 and 2")).toBeVisible();
  await expect(form.getByLabel(/Keep it as a rule/)).toBeChecked();
  // Typed while that's being made, the next words are for the shot the panel was opened for.
  await form.getByRole("button", { name: "Change the script" }).click();
  await expect(jobsBar(page)).toContainText("Change of script take 2 · Scene 1");
  await form.getByLabel(/Change take 2/).fill("Rain");
  await expect(form.getByLabel("Change take 2: Shot 2")).toBeVisible();
  await expect(form.getByLabel(/Keep it as a rule/)).not.toBeChecked();
});

test("a change of an earlier take says that its other shots come back with it", async ({ page, request }) => {
  const call = await project(request, { scripted: true });
  await call("POST", "/projects/night-signal/scenes/1/slots/script/changes", { data: { take: 1, change: "At dusk", shots: ["shot_01"] } });
  await moveJobs(request, "finish");
  await openScene(page);
  await page.getByRole("link", { name: "Ask for a change of Shot 2" }).click();
  const form = drawer(page).getByTestId("script-change");
  await expect(form.getByLabel("Change take 2: Shot 2")).toBeFocused();
  await expect(form).toContainText("Only what's made from a shot whose words change goes out of date.");

  await drawer(page).getByRole("button", { name: /^Take 1/ }).click();
  await expect(form.getByLabel("Change take 1: Shot 2")).toBeVisible();
  await expect(form).toContainText("Take 1 isn't the one in use. The new script has its other shots too");
  await expect(form).not.toContainText("Only what's made from a shot whose words change");
});

test("a change asked for a shot the script doesn't have leaves the shots to be chosen", async ({ page, request }) => {
  await project(request, { scripted: true });
  await openScene(page);
  await page.goto("/projects/night-signal/scenes/1?output=script&shot=shot_09");
  const form = drawer(page).getByTestId("script-change");
  await form.getByLabel(/Change take 1/).fill("She sits down");
  await expect(form.getByLabel("Only the shots chosen")).toBeChecked();
  await expect(form.getByRole("button", { name: "Change the script" })).toBeDisabled();
});

test("a change of one shot says how to apply a rule to every shot", async ({ page, request }) => {
  const call = await project(request, { scripted: true });
  await call("PUT", "/projects/night-signal/rules", { data: { rules: [SEATING] } });
  await openScene(page);
  await page.getByRole("link", { name: "Ask for a change of Shot 1" }).click();
  const notKept = drawer(page).getByTestId("rules-not-kept");
  await expect(notKept).toContainText("Choose every shot and leave the change empty");
  await drawer(page).getByLabel("Every shot").check();
  await expect(notKept).toContainText("Leave the change empty");
});
