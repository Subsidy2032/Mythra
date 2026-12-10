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

test("a provider's key is saved, tested, shown by its end and removed, and its models can run meanwhile", async ({ page, request }) => {
  await logIn(page, "alice", ALICE_PASSWORD);
  await expect(page).toHaveURL("/");
  await page.goto("/projects/new");
  const video = section(page, "Models").getByLabel(/^Video/);
  // Playwright reads an option's state from its select, so the attribute is checked.
  await expect(video.locator("option", { hasText: "keyed-video" })).toHaveAttribute("disabled", "");
  await expect(video.locator("option", { hasText: "keyed-video" })).toHaveText("keyed-video (keyed), needs an API key");

  await page.goto("/settings");
  const keyed = section(page, "API keys").getByRole("group", { name: "Keyed" });
  await expect(keyed.getByTestId("key-state")).toHaveText("Not set, so its models can't run.");
  await keyed.getByLabel("Key").fill("wrong-key-9999");
  await keyed.getByRole("button", { name: "Save" }).click();
  await expect(keyed.getByRole("status")).toHaveText(
    "Keyed refused the key. Check that it was copied whole and is still active.",
  );
  await expect(keyed.getByTestId("key-state")).toContainText("Set, ending in …9999.");

  await keyed.getByLabel("Another key").fill("good-key-1234");
  await keyed.getByRole("button", { name: "Save" }).click();
  await expect(keyed.getByRole("status")).toHaveText("Keyed took the key.");
  await expect(keyed.getByTestId("key-state")).toContainText("Set, ending in …1234. Saved by alice");
  await expect(keyed.getByLabel("Another key")).toHaveValue("");
  expect((await apiState(request)).apiKeys.keyed.hint).toBe("1234");
  await keyed.getByRole("button", { name: "Test" }).click();
  await expect(keyed.getByRole("status")).toHaveText("Keyed took the key.");

  await page.goto("/projects/new");
  await expect(section(page, "Models").getByLabel(/^Video/).locator("option", { hasText: "keyed-video" })).not.toHaveAttribute(
    "disabled",
  );

  await page.goto("/settings");
  await keyed.getByRole("button", { name: "Remove" }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Remove" }).click();
  await expect(keyed.getByTestId("key-state")).toHaveText("Not set, so its models can't run.");
  expect((await apiState(request)).apiKeys).toEqual({});
});
