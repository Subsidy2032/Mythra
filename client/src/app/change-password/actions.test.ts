import { beforeEach, expect, it, vi } from "vitest";

import { ApiError, changePassword } from "@/lib/api";
import { SESSION_COOKIE } from "@/lib/session-cookie";
import { formData, jar, redirectOf } from "@/test/next";

import { changeOwnPassword } from "./actions";

vi.mock("next/headers", async () => (await import("@/test/next")).headersMock);
vi.mock("next/navigation", async () => (await import("@/test/next")).navigationMock);
vi.mock("@/lib/api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/api")>()),
  changePassword: vi.fn(),
}));

const FIELDS = { current: "generated", new: "a new password", confirm: "a new password" };

beforeEach(() => {
  jar.clear();
  jar.set(SESSION_COOKIE, "t1");
  vi.mocked(changePassword).mockReset();
});

it("changes the password with the session's token, then goes home", async () => {
  vi.mocked(changePassword).mockResolvedValue({ id: 1, username: "mythra", must_change_password: false, expires_at: null });
  expect(await redirectOf(changeOwnPassword(undefined, formData(FIELDS)))).toBe("/");
  expect(changePassword).toHaveBeenCalledWith("t1", "generated", "a new password");
});

it("refuses new passwords that don't match, without asking the API", async () => {
  const result = await changeOwnPassword(undefined, formData({ ...FIELDS, confirm: "a typo" }));
  expect(result).toEqual({ error: "The new passwords don't match" });
  expect(changePassword).not.toHaveBeenCalled();
});

it.each([
  [400, "The new password must be at least 12 characters"],
  [401, "The current password is wrong"],
])("shows the API's message for a %i", async (status, message) => {
  vi.mocked(changePassword).mockRejectedValue(new ApiError(status, message));
  expect(await changeOwnPassword(undefined, formData(FIELDS))).toEqual({ error: message });
});

it("sends visitors without a session to the login page", async () => {
  jar.clear();
  expect(await redirectOf(changeOwnPassword(undefined, formData(FIELDS)))).toBe("/login");
  expect(changePassword).not.toHaveBeenCalled();
});

it("lets other API errors through to the error page", async () => {
  vi.mocked(changePassword).mockRejectedValue(new ApiError(500, "Internal Server Error"));
  await expect(changeOwnPassword(undefined, formData(FIELDS))).rejects.toThrow("Internal Server Error");
});
