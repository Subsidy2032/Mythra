import { expect, test, type Page } from "@playwright/test";

import { agreeToMake, apiState, jobsBar, makeQuestion, moveJobs, openScene, project, resetApi } from "./helpers";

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
  await expect(page.getByRole("columnheader", { name: "Plate" })).toBeVisible();

  // A shot's view opens its plate's takes, which show the view it's drawn from.
  await staging(page).getByRole("link", { name: "Shot 2" }).click();
  await expect(page).toHaveURL("/projects/night-signal/scenes/1?output=plate/shot_02");
  await expect(drawer(page).getByRole("heading", { name: "In the staging" })).toBeVisible();
  await drawer(page).getByRole("link", { name: /open the staging/ }).click();

  // The staging's takes show its pictures, and it's changed by describing the change, with words alone.
  await expect(page).toHaveURL("/projects/night-signal/scenes/1?output=staging");
  await expect(drawer(page).getByRole("list", { name: "Pictures of it" }).getByRole("listitem")).toHaveCount(3);
  await expect(drawer(page).getByRole("heading", { name: /Reference images/ })).toHaveCount(0);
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
