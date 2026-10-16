import type { APIRequestContext, Page } from "@playwright/test";

import { API_URL } from "./servers";

export const GENERATED = "generated-password";
export const ALICE_PASSWORD = "alice's own password";

/** A fresh fake API: "mythra" still has a generated password, "alice" chose her own. */
export async function resetApi(request: APIRequestContext, options: { failUploads?: boolean } = {}) {
  await request.post(`${API_URL}/__reset`, {
    data: {
      users: [
        { username: "mythra", password: GENERATED, must_change_password: true },
        { username: "alice", password: ALICE_PASSWORD, must_change_password: false },
      ],
      ...options,
    },
  });
}

/** What the client created in the fake API. */
export async function apiState(request: APIRequestContext) {
  return (await request.get(`${API_URL}/__state`)).json();
}

// Within the form: Next.js also has an (empty) alert, its route announcer.
export const formError = (page: Page) => page.locator("form").getByRole("alert").last();

export async function logIn(page: Page, username: string, password: string) {
  await page.goto("/login");
  await page.getByLabel("Username").fill(username);
  await page.getByLabel("Password").fill(password);
  await page.getByRole("button", { name: "Log in" }).click();
}
