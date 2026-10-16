import { expect, test, type Page } from "@playwright/test";

import { API_URL } from "./servers";

const GENERATED = "generated-password";
const ALICE_PASSWORD = "alice's own password";
const NEW_PASSWORD = "a brand new password";

test.beforeEach(async ({ request }) => {
  await request.post(`${API_URL}/__reset`, {
    data: {
      users: [
        { username: "mythra", password: GENERATED, must_change_password: true },
        { username: "alice", password: ALICE_PASSWORD, must_change_password: false },
      ],
    },
  });
});

// Within the form: Next.js also has an (empty) alert, its route announcer.
const formError = (page: Page) => page.locator("form").getByRole("alert");

async function logIn(page: Page, username: string, password: string) {
  await page.goto("/login");
  await page.getByLabel("Username").fill(username);
  await page.getByLabel("Password").fill(password);
  await page.getByRole("button", { name: "Log in" }).click();
}

async function changePassword(page: Page, current: string, next: string, confirm = next) {
  await page.getByLabel("Current password").fill(current);
  await page.getByLabel("New password", { exact: true }).fill(next);
  await page.getByLabel("Repeat the new password").fill(confirm);
  await page.getByRole("button", { name: "Change password" }).click();
}

test("visitors who aren't logged in are sent to the login page", async ({ page }) => {
  await page.goto("/");
  await expect(page).toHaveURL("/login");
  await expect(page.getByRole("heading", { name: "Mythra" })).toBeVisible();
});

test("a wrong password shows an error and keeps the username", async ({ page }) => {
  await logIn(page, "alice", "not her password");
  await expect(formError(page)).toHaveText("Wrong username or password");
  await expect(page.getByLabel("Username")).toHaveValue("alice");
  await expect(page).toHaveURL("/login");
});

test("a user with their own password goes straight home", async ({ page }) => {
  await logIn(page, "alice", ALICE_PASSWORD);
  await expect(page).toHaveURL("/");
  // Logged in, the login page sends them home too.
  await page.goto("/login");
  await expect(page).toHaveURL("/");
});

test("the first login has to replace the generated password", async ({ page, context }) => {
  await logIn(page, "mythra", GENERATED);
  await expect(page).toHaveURL("/change-password");
  await expect(page.getByText("mythra has a generated password")).toBeVisible();

  // Nothing else is reachable until it's changed.
  await page.goto("/");
  await expect(page).toHaveURL("/change-password");

  await changePassword(page, GENERATED, NEW_PASSWORD, "a different new password");
  await expect(formError(page)).toHaveText("The new passwords don't match");
  await changePassword(page, "not the current one", NEW_PASSWORD);
  await expect(formError(page)).toHaveText("The current password is wrong");

  await changePassword(page, GENERATED, NEW_PASSWORD);
  await expect(page).toHaveURL("/");

  // The generated password no longer works; the new one does.
  await context.clearCookies();
  await logIn(page, "mythra", GENERATED);
  await expect(formError(page)).toHaveText("Wrong username or password");
  await logIn(page, "mythra", NEW_PASSWORD);
  await expect(page).toHaveURL("/");
});

test("the browser checks the new password's length before sending it", async ({ page }) => {
  await logIn(page, "mythra", GENERATED);
  await expect(page).toHaveURL("/change-password");
  await changePassword(page, GENERATED, "short");
  const tooShort = await page.getByLabel("New password", { exact: true }).evaluate(
    (input: HTMLInputElement) => input.validity.tooShort,
  );
  expect(tooShort).toBe(true);
  await expect(page).toHaveURL("/change-password");
});

test("the session cookie can't be read by scripts", async ({ page, context }) => {
  await logIn(page, "alice", ALICE_PASSWORD);
  await expect(page).toHaveURL("/");
  const [cookie] = await context.cookies();
  expect(cookie).toMatchObject({ name: "mythra_session", httpOnly: true, secure: true, sameSite: "Lax" });
  expect(await page.evaluate(() => document.cookie)).toBe("");
});

test("a stale session cookie leads to the login page, not a redirect loop", async ({ page, context, baseURL }) => {
  await context.addCookies([{ name: "mythra_session", value: "expired-token", url: baseURL }]);
  await page.goto("/");
  await expect(page).toHaveURL("/login");
  await expect(page.getByRole("button", { name: "Log in" })).toBeVisible();
});

test.describe("without JavaScript", () => {
  test.use({ javaScriptEnabled: false });

  test("the forms still work", async ({ page }) => {
    await logIn(page, "mythra", GENERATED);
    await expect(page).toHaveURL("/change-password");
    await changePassword(page, GENERATED, NEW_PASSWORD);
    await expect(page).toHaveURL("/");
  });
});
