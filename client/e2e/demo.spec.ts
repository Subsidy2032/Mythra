import { expect, test } from "@playwright/test";

import { ALICE_PASSWORD, DEMO, resetApi } from "./helpers";

test.beforeEach(async ({ request }) => {
  await resetApi(request, { demo: DEMO });
});

test("a visitor tries the demo as a guest, without the settings", async ({ page }) => {
  await page.goto("/");
  await expect(page).toHaveURL("/login");
  await expect(page.getByText(/This demo runs only mock models/)).toContainText("deleted 24 hours after you start");
  await expect(page.getByRole("link", { name: "GitHub" })).toHaveAttribute("href", "https://example.com/mythra");

  await page.getByRole("button", { name: "Try the demo" }).click();

  await expect(page).toHaveURL("/");
  await expect(page.getByRole("link", { name: "New project" }).first()).toBeVisible();
  await expect(page.getByText("Demo", { exact: true })).toHaveAttribute("title", /Your projects are deleted in about/);
  await expect(page.getByRole("link", { name: "Settings" })).toHaveCount(0);
  await expect(page.getByRole("link", { name: "Run it yourself" })).toHaveAttribute("href", "https://example.com/mythra");

  const settings = await page.goto("/settings");
  expect(settings?.status()).toBe(404);
});

test("the model selects list the models a demo doesn't run after its own, disabled", async ({ page }) => {
  await page.goto("/login");
  await page.getByRole("button", { name: "Try the demo" }).click();
  await expect(page).toHaveURL("/");
  await page.goto("/projects/new");

  const models = page.getByRole("region", { name: "Models" });
  await expect(models).toContainText("This demo runs only the mock models");
  const video = models.getByLabel(/^Video/);
  await expect(video).toHaveValue("fake/fake-video");
  const options = video.locator("option");
  await expect(options.last()).toHaveText("keyed-video (keyed), not in this demo");
  await expect(options.last()).toHaveAttribute("disabled");
  await expect(options.last()).toHaveAttribute("title", "Not in this demo: only the mock models run here");
});

test("whoever runs the demo can still log in with an account", async ({ page }) => {
  await page.goto("/login");
  await page.getByText("Log in with an account").click();
  await page.getByLabel("Username").fill("alice");
  await page.getByLabel("Password").fill(ALICE_PASSWORD);
  await page.getByRole("button", { name: "Log in" }).click();

  await expect(page).toHaveURL("/");
  await expect(page.getByText("Demo", { exact: true })).toHaveAttribute(
    "title",
    "This is a demo: only the mock models run, and they make placeholders.",
  );
});
