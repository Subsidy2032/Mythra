import { beforeEach, describe, expect, it, vi } from "vitest";

import { ApiError, createGuest, login } from "@/lib/api";
import { SESSION_COOKIE } from "@/lib/session-cookie";
import { formData, jar, redirectOf, requestHeaders } from "@/test/next";

import { logIn, startDemo } from "./actions";

vi.mock("next/headers", async () => (await import("@/test/next")).headersMock);
vi.mock("next/navigation", async () => (await import("@/test/next")).navigationMock);
vi.mock("@/lib/api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/api")>()),
  login: vi.fn(),
  createGuest: vi.fn(),
}));

const CREDENTIALS = { username: "mythra", password: "secret" };

beforeEach(() => {
  jar.clear();
  requestHeaders.current = new Headers();
  vi.mocked(login).mockReset();
  vi.mocked(createGuest).mockReset();
});

function loginReturns(mustChangePassword: boolean) {
  vi.mocked(login).mockResolvedValue({
    token: "t1",
    user: { id: 1, username: "mythra", must_change_password: mustChangePassword, expires_at: null },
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

describe("starting the demo", () => {
  const GUEST = { id: 2, username: "guest-1a2b", must_change_password: false, expires_at: "2026-12-16T12:00:00Z" };

  it("starts a guest from the address Caddy saw, whose cookie lasts as long as they do", async () => {
    requestHeaders.current = new Headers({ "x-forwarded-for": "203.0.113.7, 10.0.0.2" });
    vi.mocked(createGuest).mockResolvedValue({ token: "g1", user: GUEST });
    expect(await redirectOf(startDemo())).toBe("/");
    expect(createGuest).toHaveBeenCalledWith("203.0.113.7");
    const cookie = jar.get(SESSION_COOKIE);
    expect(cookie?.value).toBe("g1");
    expect(cookie?.expires).toEqual(new Date("2026-12-16T12:00:00Z"));
    expect(cookie?.maxAge).toBeUndefined();
  });

  it("sends no address when there's none to send", async () => {
    vi.mocked(createGuest).mockResolvedValue({ token: "g1", user: GUEST });
    await redirectOf(startDemo());
    expect(createGuest).toHaveBeenCalledWith(null);
  });

  it.each([503, 429])("shows the API's refusal (%i)", async (status) => {
    vi.mocked(createGuest).mockRejectedValue(new ApiError(status, "The demo is full right now. Try again later."));
    expect(await startDemo()).toEqual({ error: "The demo is full right now. Try again later." });
    expect(jar.has(SESSION_COOKIE)).toBe(false);
  });
});
