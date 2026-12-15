import { beforeEach, describe, expect, it, vi } from "vitest";

import { ApiError, me } from "@/lib/api";
import { getCurrentUser, requireUser, setSessionToken } from "@/lib/session";
import { SESSION_COOKIE } from "@/lib/session-cookie";
import { jar, redirectOf } from "@/test/next";

vi.mock("next/headers", async () => (await import("@/test/next")).headersMock);
vi.mock("next/navigation", async () => (await import("@/test/next")).navigationMock);
vi.mock("@/lib/api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/api")>()),
  me: vi.fn(),
}));

const USER = { id: 1, username: "alice", must_change_password: false, expires_at: null };

beforeEach(() => {
  jar.clear();
  vi.mocked(me).mockReset();
});

describe("getCurrentUser", () => {
  it("is null without a session cookie, without asking the API", async () => {
    expect(await getCurrentUser()).toBeNull();
    expect(me).not.toHaveBeenCalled();
  });

  it("asks the API who the cookie's session belongs to", async () => {
    jar.set(SESSION_COOKIE, "t1");
    vi.mocked(me).mockResolvedValue(USER);
    expect(await getCurrentUser()).toEqual(USER);
    expect(me).toHaveBeenCalledWith("t1");
  });

  it("is null when the session is unknown or expired", async () => {
    jar.set(SESSION_COOKIE, "stale");
    vi.mocked(me).mockRejectedValue(new ApiError(401, "Not logged in, or the session expired"));
    expect(await getCurrentUser()).toBeNull();
  });

  it("lets other API errors through, so an outage isn't mistaken for being logged out", async () => {
    jar.set(SESSION_COOKIE, "t1");
    vi.mocked(me).mockRejectedValue(new ApiError(500, "Internal Server Error"));
    await expect(getCurrentUser()).rejects.toThrow("Internal Server Error");
  });
});

describe("requireUser", () => {
  it("sends visitors who aren't logged in to the login page", async () => {
    expect(await redirectOf(requireUser())).toBe("/login");
  });

  it("sends users with a generated password to change it", async () => {
    jar.set(SESSION_COOKIE, "t1");
    vi.mocked(me).mockResolvedValue({ ...USER, must_change_password: true });
    expect(await redirectOf(requireUser())).toBe("/change-password");
  });

  it("returns users who chose their own password", async () => {
    jar.set(SESSION_COOKIE, "t1");
    vi.mocked(me).mockResolvedValue(USER);
    expect(await requireUser()).toEqual(USER);
  });
});

it("keeps the session token in a cookie scripts can't read", async () => {
  await setSessionToken("t1");
  expect(jar.get(SESSION_COOKIE)).toEqual({
    name: SESSION_COOKIE,
    value: "t1",
    httpOnly: true,
    secure: true,
    sameSite: "lax",
    path: "/",
    maxAge: 14 * 24 * 60 * 60,
  });
});
