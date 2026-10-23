import { expect, test, type Page } from "@playwright/test";

import { ALICE_PASSWORD, logIn, resetApi } from "./helpers";

test.beforeEach(async ({ request }) => {
  await resetApi(request);
});

const background = (page: Page) => page.evaluate(() => getComputedStyle(document.body).backgroundColor);
const themeCookie = async (page: Page) =>
  (await page.context().cookies()).find((cookie) => cookie.name === "mythra_theme")?.value;

test("follows the system's theme until one is chosen, then keeps the choice", async ({ page }) => {
  await page.emulateMedia({ colorScheme: "light" });
  await logIn(page, "alice", ALICE_PASSWORD);
  await expect(page).toHaveURL("/");
  const html = page.locator("html");
  const theme = page.getByRole("group", { name: "Theme" });
  await expect(html).not.toHaveAttribute("data-theme");
  await expect(theme.getByRole("button", { name: "System theme" })).toHaveAttribute("aria-pressed", "true");
  const light = await background(page);

  await theme.getByRole("button", { name: "Dark theme" }).click();
  await expect(html).toHaveAttribute("data-theme", "dark");
  await expect(theme.getByRole("button", { name: "Dark theme" })).toHaveAttribute("aria-pressed", "true");
  await expect(theme.getByRole("button", { name: "System theme" })).toHaveAttribute("aria-pressed", "false");
  expect(await background(page)).not.toBe(light);
  expect(await themeCookie(page)).toBe("dark");

  // The server renders the next pages in it, whatever the system's theme, so they never show the other one first.
  expect(await (await page.request.get("/projects/new")).text()).toContain('data-theme="dark"');
  await page.goto("/projects/new");
  await expect(html).toHaveAttribute("data-theme", "dark");
  await expect(theme.getByRole("button", { name: "Dark theme" })).toHaveAttribute("aria-pressed", "true");

  // Back to the system's.
  await theme.getByRole("button", { name: "System theme" }).click();
  await expect(html).not.toHaveAttribute("data-theme");
  expect(await background(page)).toBe(light);
  expect(await themeCookie(page)).toBeUndefined();
  await page.reload();
  await expect(html).not.toHaveAttribute("data-theme");
  await expect(theme.getByRole("button", { name: "System theme" })).toHaveAttribute("aria-pressed", "true");
});

test("a chosen theme overrides the system's either way", async ({ page }) => {
  await page.emulateMedia({ colorScheme: "dark" });
  await logIn(page, "alice", ALICE_PASSWORD);
  await expect(page).toHaveURL("/");
  const dark = await background(page);

  await page.getByRole("button", { name: "Light theme" }).click();
  await expect(page.locator("html")).toHaveAttribute("data-theme", "light");
  expect(await background(page)).not.toBe(dark);
  expect(await themeCookie(page)).toBe("light");
});
