import { beforeEach, expect, it, vi } from "vitest";

import { ApiError, setDefaultModel } from "@/lib/api";
import { SESSION_COOKIE } from "@/lib/session-cookie";
import { jar, redirectOf } from "@/test/next";

import { chooseDefaultModel } from "./actions";

vi.mock("next/headers", async () => (await import("@/test/next")).headersMock);
vi.mock("next/navigation", async () => (await import("@/test/next")).navigationMock);
vi.mock("@/lib/api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/api")>()),
  setDefaultModel: vi.fn(),
}));

beforeEach(() => {
  vi.clearAllMocks();
  jar.clear();
  jar.set(SESSION_COOKIE, "t1");
});

it("makes a model the default of its type", async () => {
  expect(await chooseDefaultModel("video", { platform: "fake", model_id: "fake-video" })).toBeUndefined();
  expect(setDefaultModel).toHaveBeenCalledWith("t1", "video", { platform: "fake", model_id: "fake-video" });
});

it("says why a model can't be the default", async () => {
  vi.mocked(setDefaultModel).mockRejectedValue(new ApiError(400, "kit/kit-video-old is retired"));
  expect(await chooseDefaultModel("video", { platform: "kit", model_id: "kit-video-old" })).toEqual({
    error: "kit/kit-video-old is retired",
  });
});

it("sends a user whose session ended to log in", async () => {
  jar.clear();
  expect(await redirectOf(chooseDefaultModel("video", { platform: "fake", model_id: "fake-video" }))).toBe("/login");
  expect(setDefaultModel).not.toHaveBeenCalled();
});
