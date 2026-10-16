import { beforeEach, expect, it, vi } from "vitest";

import { ApiError, login } from "@/lib/api";
import { SESSION_COOKIE } from "@/lib/session-cookie";
import { formData, jar, redirectOf } from "@/test/next";

import { logIn } from "./actions";

vi.mock("next/headers", async () => (await import("@/test/next")).headersMock);
vi.mock("next/navigation", async () => (await import("@/test/next")).navigationMock);
vi.mock("@/lib/api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/api")>()),
  login: vi.fn(),
}));

const CREDENTIALS = { username: "mythra", password: "secret" };

beforeEach(() => {
  jar.clear();
  vi.mocked(login).mockReset();
});

function loginReturns(mustChangePassword: boolean) {
  vi.mocked(login).mockResolvedValue({
    token: "t1",
    user: { id: 1, username: "mythra", must_change_password: mustChangePassword },
  });
}

it("keeps the session and sends a generated password to be changed", async () => {
  loginReturns(true);
  expect(await redirectOf(logIn(undefined, formData(CREDENTIALS)))).toBe("/change-password");
  expect(login).toHaveBeenCalledWith("mythra", "secret");
  expect(jar.get(SESSION_COOKIE)?.value).toBe("t1");
});

it("sends users with their own password home", async () => {
  loginReturns(false);
  expect(await redirectOf(logIn(undefined, formData(CREDENTIALS)))).toBe("/");
});

it("shows the API's message for wrong credentials, keeping the username", async () => {
  vi.mocked(login).mockRejectedValue(new ApiError(401, "Wrong username or password"));
  expect(await logIn(undefined, formData(CREDENTIALS))).toEqual({
    error: "Wrong username or password",
    username: "mythra",
  });
  expect(jar.has(SESSION_COOKIE)).toBe(false);
});

it("asks for both fields when the API rejects the request's shape", async () => {
  vi.mocked(login).mockRejectedValue(new ApiError(422, "Unprocessable Content"));
  expect(await logIn(undefined, formData({ username: "mythra" }))).toEqual({
    error: "Enter a username and password",
    username: "mythra",
  });
  expect(login).toHaveBeenCalledWith("mythra", "");
});

it("lets other API errors through to the error page", async () => {
  vi.mocked(login).mockRejectedValue(new ApiError(500, "Internal Server Error"));
  await expect(logIn(undefined, formData(CREDENTIALS))).rejects.toThrow("Internal Server Error");
});
