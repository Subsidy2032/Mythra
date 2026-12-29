import { expect, test, type Page } from "@playwright/test";

import { ALICE_PASSWORD, apiState, asAlice, leaveAndComeBack, logIn, project, resetApi } from "./helpers";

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

  await page.goto("/new-project");
  await expect(section(page, "Models").getByLabel(/^Image/)).toHaveValue("fake/fake-image-wide");
  const existing = await call("GET", "/projects/night-signal");
  expect(existing.model_choices.keyframe).toEqual({ platform: "fake", model_id: "fake-image" });
});

test("a default model changed meanwhile shows on Back, not the one chosen before", async ({ page, request }) => {
  const call = await asAlice(request);
  await logIn(page, "alice", ALICE_PASSWORD);
  await expect(page).toHaveURL("/");
  await page.goto("/settings");
  const image = section(page, "Default models").getByLabel(/^Image/);
  await image.selectOption("fake/fake-image-wide");
  await expect.poll(async () => (await apiState(request)).defaults.image).toBe("fake/fake-image-wide");
  await expect(image).toBeEnabled();
  await expect(image).toHaveValue("fake/fake-image-wide");

  await leaveAndComeBack(page, image, () =>
    call("PUT", "/settings/default-models/image", { data: { platform: "fake", model_id: "fake-image" } }),
  );
  await expect(image).toHaveValue("fake/fake-image");
});

test("a billing chosen but not saved is gone on Back", async ({ page }) => {
  await logIn(page, "alice", ALICE_PASSWORD);
  await expect(page).toHaveURL("/");
  await page.goto("/settings");
  const billing = section(page, "Prices").getByRole("group", { name: "Keyed", exact: true }).getByLabel("Billing");
  await expect(billing).toHaveValue("per_use");
  await billing.selectOption("allowance");

  await leaveAndComeBack(page, billing);
  await expect(billing).toHaveValue("per_use");
});

test("a provider's key is saved, tested, shown by its end and removed, and its models can run meanwhile", async ({ page, request }) => {
  await logIn(page, "alice", ALICE_PASSWORD);
  await expect(page).toHaveURL("/");
  await page.goto("/new-project");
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

  await page.goto("/new-project");
  await expect(section(page, "Models").getByLabel(/^Video/).locator("option", { hasText: "keyed-video" })).not.toHaveAttribute(
    "disabled",
  );

  await page.goto("/settings");
  await keyed.getByRole("button", { name: "Remove" }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Remove" }).click();
  await expect(keyed.getByTestId("key-state")).toHaveText("Not set, so its models can't run.");
  expect((await apiState(request)).apiKeys).toEqual({});
});

test("a negotiated rate and a resource pack are saved over the list's prices, and reset", async ({ page, request }) => {
  await logIn(page, "alice", ALICE_PASSWORD);
  await expect(page).toHaveURL("/");
  await page.goto("/settings");
  const keyed = section(page, "Prices").getByRole("group", { name: "Keyed", exact: true });
  await expect(keyed.getByTestId("plan-source")).toHaveText("The list's");
  await expect(section(page, "Prices")).toContainText("Fake: free, so there's nothing to set.");

  const video = keyed.getByRole("group", { name: "keyed-video" });
  await expect(video.getByRole("cell").nth(1)).toHaveText("0.1");
  await expect(keyed.getByRole("button", { name: "Save rates" })).toHaveCount(0);
  await video.getByLabel("$ per second").fill("0.08");
  await keyed.getByRole("button", { name: "Save rates" }).click();
  await expect(video.getByTestId("rate-in-use")).toHaveText("0.08");
  expect((await apiState(request)).ownRates).toEqual({ "keyed/keyed-video": { per_use: { seconds: 0.08 } } });

  await keyed.getByLabel("Billing").selectOption("allowance");
  await expect(keyed).toContainText("Rates are kept for each billing");
  await keyed.getByLabel(/^Plan price/).fill("32");
  await keyed.getByLabel(/^Allowance/).fill("5000");
  await keyed.getByRole("button", { name: "Save billing" }).click();
  await expect(keyed.getByTestId("plan-source")).toContainText("This deployment's, set by alice");
  expect((await apiState(request)).ownPlatforms.keyed).toEqual({ billing: "allowance", plan_price: 32, allowance: 5000 });
  // By allowance, the per-use rate doesn't count, so the model isn't priced until it has one in the plan's units.
  await expect(video.getByTestId("rate-in-use")).toHaveText("Not priced");
  await expect(video.getByLabel("Plan units per second")).toBeVisible();

  await keyed.getByRole("button", { name: "Use the list's billing" }).click();
  await expect(keyed.getByTestId("plan-source")).toHaveText("The list's");
  await video.getByRole("button", { name: "Use the list's rates" }).click();
  await expect(video.getByTestId("rate-in-use")).toHaveText("0.1");
  const state = await apiState(request);
  expect([state.ownPlatforms, state.ownRates]).toEqual([{}, {}]);
});

test("a group's and a model's limits are saved over the list's, and reset", async ({ page, request }) => {
  await logIn(page, "alice", ALICE_PASSWORD);
  await expect(page).toHaveURL("/");
  await page.goto("/settings");
  const gpu = section(page, "Limits").getByRole("group", { name: "gpu" });
  await expect(gpu).toContainText("Shared by fake/fake-image, fake/fake-video");
  await expect(gpu.getByLabel("At once")).toHaveAttribute("placeholder", "1");
  await expect(gpu.getByRole("button", { name: "Save" })).toHaveCount(0);
  await gpu.getByLabel("At once").fill("3");
  await gpu.getByLabel("Per minute").fill("20");
  await gpu.getByRole("button", { name: "Save" }).click();
  await expect(gpu).toContainText("This deployment's, set by alice");
  expect((await apiState(request)).ownLimits).toEqual({ gpu: { at_once: 3, per_minute: 20 } });

  await gpu.getByLabel("Per minute").fill("2.5");
  await gpu.getByRole("button", { name: "Save" }).click();
  await expect(gpu.getByRole("alert")).toHaveText("A limit is a whole number, 1 or more.");

  await gpu.getByLabel("Per minute").fill("20");
  await gpu.getByRole("button", { name: "Use the list's" }).click();
  await expect(gpu).not.toContainText("This deployment's");
  expect((await apiState(request)).ownLimits).toEqual({});
});

test("a plan billed by allowance shows what its provider reports, when it ends, and what to know", async ({ page, request }) => {
  await logIn(page, "alice", ALICE_PASSWORD);
  await expect(page).toHaveURL("/");
  await page.goto("/settings");
  await expect(section(page, "Plans")).toContainText("No platform is billed by a plan");

  const keyed = section(page, "Prices").getByRole("group", { name: "Keyed", exact: true });
  await keyed.getByLabel("Billing").selectOption("allowance");
  await keyed.getByLabel(/^Plan price/).fill("32");
  await keyed.getByLabel("Last day it can be used").fill("2027-03-07");
  await keyed.getByRole("button", { name: "Save billing" }).click();
  await expect(keyed.getByTestId("plan-source")).toContainText("This deployment's");
  expect((await apiState(request)).ownPlatforms.keyed).toEqual({ billing: "allowance", plan_price: 32, ends_on: "2027-03-07" });

  const plan = section(page, "Plans").getByRole("group", { name: "Keyed's plan" });
  await expect(plan).toContainText("Billed by its plan's allowance, until Mar 7, 2027");
  await expect(plan).toContainText("Keyed reports the starter plan ($32.00): 50 of 1,000 left, renewing on Jan 15, 2027.");
  await expect(plan.getByRole("alert")).toHaveText([
    "The plan ends on 2027-03-07.",
    "Keyed reports 50 of 1,000 left; it renews on 2027-01-15.",
  ]);
  await plan.getByRole("button", { name: "Check again" }).click();
  await expect.poll(async () => (await apiState(request)).planChecks.keyed).toBe(1);
});

test("plans priced by name show which one the account is on, cheapest first", async ({ page, request }) => {
  const call = await asAlice(request);
  await call("PUT", "/settings/prices/platforms/keyed", {
    data: { billing: "allowance", plan_prices: { pro: 99, free: 0, starter: 5 } },
  });
  await logIn(page, "alice", ALICE_PASSWORD);
  await expect(page).toHaveURL("/");
  await page.goto("/settings");

  const keyed = section(page, "Prices").getByRole("group", { name: "Keyed", exact: true });
  await expect(keyed.getByTestId("account-plan")).toHaveText("Keyed reports the account is on the starter plan, priced at $5.00.");
  await expect(keyed.getByTestId("reported-terms")).toHaveText(
    "Keyed reports 1,000 units, renewing on Jan 15, 2027. With nothing entered for it, its units come from the report.",
  );
  await keyed.getByLabel("Allowance (units)").fill("1200");
  await expect(keyed.getByTestId("reported-terms")).toHaveText(
    "Keyed reports 1,000 units, renewing on Jan 15, 2027. The allowance entered here is used instead.",
  );
  await keyed.getByLabel("Allowance (units)").fill("");
  const rows = keyed.getByRole("table", { name: "Plans by name" }).getByRole("row");
  await expect(rows).toHaveCount(4);
  const names = keyed.getByLabel(/^Plan \d's name$/);
  for (const [index, name] of ["free", "starter", "pro"].entries()) await expect(names.nth(index)).toHaveValue(name);
  await expect(rows.nth(2)).toContainText("The account's plan");
  await expect(keyed.getByLabel("Other plans' price (USD)")).toBeVisible();

  await keyed.getByLabel("starter's price").fill("6");
  await keyed.getByRole("button", { name: "Save billing" }).click();
  await expect(keyed.getByTestId("account-plan")).toHaveText("Keyed reports the account is on the starter plan, priced at $6.00.");
  expect((await apiState(request)).ownPlatforms.keyed.plan_prices).toEqual({ free: 0, starter: 6, pro: 99 });
});

test("a new project says when a default can't run, and a saved one doesn't", async ({ page, request }) => {
  const call = await project(request);
  await call("PUT", "/settings/default-models/video", { data: { platform: "keyed", model_id: "keyed-video" } });
  await logIn(page, "alice", ALICE_PASSWORD);
  await expect(page).toHaveURL("/");

  await page.goto("/new-project");
  const models = section(page, "Models");
  await expect(models.getByLabel(/^Video/)).toHaveValue("fake/fake-video");
  await expect(models).toContainText("The default, keyed-video (keyed), can't run here, so another is chosen.");

  await page.goto("/projects/night-signal/edit");
  await expect(models.getByLabel(/^Video/)).toHaveValue("fake/fake-video");
  await expect(models).not.toContainText("so another is chosen");
});

test("a new project says when the default is one no client runs any more, and a saved one doesn't", async ({ page, request }) => {
  const call = await project(request);
  await call("PUT", "/settings/default-models/video", { data: { platform: "gone", model_id: "old-video" } });
  await logIn(page, "alice", ALICE_PASSWORD);
  await expect(page).toHaveURL("/");

  await page.goto("/new-project");
  const models = section(page, "Models");
  const video = models.getByLabel(/^Video/);
  await expect(video).toHaveValue("fake/fake-video");
  await expect(video).toHaveAccessibleDescription(
    "The default, old-video (gone), can't run here, so another is chosen. No client runs gone/old-video any more.",
  );
  // Only the note tells of it: it can't be chosen.
  await expect(video.locator("option", { hasText: "old-video" })).toHaveCount(0);

  await page.goto("/projects/night-signal/edit");
  await expect(video).toHaveValue("fake/fake-video");
  await expect(models).not.toContainText("so another is chosen");
});

test("the settings say why a default can't run, each reason with one full stop", async ({ page, request }) => {
  const call = await asAlice(request);
  await call("PUT", "/settings/default-models/video", { data: { platform: "keyed", model_id: "keyed-video" } });
  await logIn(page, "alice", ALICE_PASSWORD);
  await expect(page).toHaveURL("/");
  await page.goto("/settings");
  const defaults = section(page, "Default models");
  await expect(
    defaults.getByText("Keyed's API key isn't set. Add it in Settings to use its models. Choose another.", { exact: true }),
  ).toBeVisible();

  await call("PUT", "/settings/default-models/video", { data: { platform: "gone", model_id: "old-video" } });
  await page.reload();
  await expect(defaults.getByText("No client runs gone/old-video any more. Choose another.", { exact: true })).toBeVisible();
});
