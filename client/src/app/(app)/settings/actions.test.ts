import { beforeEach, expect, it, vi } from "vitest";

import { ApiError, deleteApiKey, setApiKey, setDefaultModel, testApiKey } from "@/lib/api";
import { SESSION_COOKIE } from "@/lib/session-cookie";
import { jar, redirectOf } from "@/test/next";

import { checkApiKey, chooseDefaultModel, removeApiKey, saveApiKey } from "./actions";

vi.mock("next/headers", async () => (await import("@/test/next")).headersMock);
vi.mock("next/navigation", async () => (await import("@/test/next")).navigationMock);
vi.mock("@/lib/api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/api")>()),
  setDefaultModel: vi.fn(),
  setApiKey: vi.fn(),
  deleteApiKey: vi.fn(),
  testApiKey: vi.fn(),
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

it("saves a key, then asks its provider whether it takes it", async () => {
  vi.mocked(testApiKey).mockResolvedValue({ works: false, message: "Kling refused the key." });

  expect(await saveApiKey("kling", "typo-key", true)).toEqual({ test: { works: false, message: "Kling refused the key." } });
  expect(setApiKey).toHaveBeenCalledWith("t1", "kling", "typo-key");
  expect(testApiKey).toHaveBeenCalledWith("t1", "kling");
});

it("saves a key it can't test without testing it, and says why one can't be saved", async () => {
  expect(await saveApiKey("kling", "a-key", false)).toBeUndefined();
  expect(testApiKey).not.toHaveBeenCalled();

  vi.mocked(setApiKey).mockRejectedValue(new ApiError(400, "The key has a space or a line break in it"));
  expect(await saveApiKey("kling", "two words", true)).toEqual({ error: "The key has a space or a line break in it" });
  expect(testApiKey).not.toHaveBeenCalled();
});

it("tests the saved key, and removes it", async () => {
  vi.mocked(testApiKey).mockResolvedValue({ works: true, message: "Kling took the key." });
  expect(await checkApiKey("kling")).toEqual({ test: { works: true, message: "Kling took the key." } });
  expect(testApiKey).toHaveBeenCalledWith("t1", "kling");

  expect(await removeApiKey("kling")).toBeUndefined();
  expect(deleteApiKey).toHaveBeenCalledWith("t1", "kling");
});
