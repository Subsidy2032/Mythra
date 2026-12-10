import { expect, test, type Page } from "@playwright/test";

import { ALICE_PASSWORD, apiState, logIn, project, resetApi } from "./helpers";

test.beforeEach(async ({ request }) => {
  await resetApi(request);
});

const section = (page: Page, name: string) => page.getByRole("region", { name });

test("the app bar leads to the settings", async ({ page }) => {
  await logIn(page, "alice", ALICE_PASSWORD);
  await page.getByRole("link", { name: "Settings" }).click();

  await expect(page).toHaveURL("/settings");
  await expect(page.getByRole("heading", { name: "Settings", level: 1 })).toBeVisible();
  await expect(page.getByRole("link", { name: "Settings" })).toHaveAttribute("aria-current", "page");
});

test("a new default model is what new projects start with, and projects that exist keep theirs", async ({ page, request }) => {
  const call = await project(request);
  await logIn(page, "alice", ALICE_PASSWORD);
  await expect(page).toHaveURL("/");
  await page.goto("/settings");

  const image = section(page, "Default models").getByLabel(/^Image/);
  await expect(image).toHaveValue("fake/fake-image");
  await image.selectOption("fake/fake-image-wide");
  await expect.poll(async () => (await apiState(request)).defaults.image).toBe("fake/fake-image-wide");
  await page.reload();
  await expect(section(page, "Default models").getByLabel(/^Image/)).toHaveValue("fake/fake-image-wide");

  await page.goto("/projects/new");
  await expect(section(page, "Models").getByLabel(/^Image/)).toHaveValue("fake/fake-image-wide");
  const existing = await call("GET", "/projects/night-signal");
  expect(existing.model_choices.keyframe).toEqual({ platform: "fake", model_id: "fake-image" });
});
