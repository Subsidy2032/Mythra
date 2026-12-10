import { beforeEach, expect, it, vi } from "vitest";

import {
  ApiError,
  checkPlan,
  deleteApiKey,
  resetLimit,
  resetModelRates,
  resetPlatformPrices,
  setApiKey,
  setDefaultModel,
  setLimit,
  setModelRates,
  setPlatformPrices,
  testApiKey,
} from "@/lib/api";
import { SESSION_COOKIE } from "@/lib/session-cookie";
import { jar, redirectOf } from "@/test/next";

import {
  askForPlan,
  checkApiKey,
  chooseDefaultModel,
  forgetSetting,
  removeApiKey,
  saveApiKey,
  saveLimit,
  savePlan,
  saveRates,
} from "./actions";

vi.mock("next/headers", async () => (await import("@/test/next")).headersMock);
vi.mock("next/navigation", async () => (await import("@/test/next")).navigationMock);
vi.mock("@/lib/api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/api")>()),
  setDefaultModel: vi.fn(),
  setApiKey: vi.fn(),
  deleteApiKey: vi.fn(),
  testApiKey: vi.fn(),
  setPlatformPrices: vi.fn(),
  resetPlatformPrices: vi.fn(),
  setModelRates: vi.fn(),
  resetModelRates: vi.fn(),
  setLimit: vi.fn(),
  resetLimit: vi.fn(),
  checkPlan: vi.fn(),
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

it("saves a platform's plan and a model's rates, and says why one can't be saved", async () => {
  const plan = { billing: "allowance" as const, plan_price: 32, allowance: 5_000_000, ends_on: "2027-03-07" };
  expect(await savePlan("byteplus", plan)).toBeUndefined();
  expect(setPlatformPrices).toHaveBeenCalledWith("t1", "byteplus", plan);

  expect(await saveRates("sync", "sync-3", "per_use", { frames: 0.005 })).toBeUndefined();
  expect(setModelRates).toHaveBeenCalledWith("t1", "sync", "sync-3", "per_use", { frames: 0.005 });

  vi.mocked(setPlatformPrices).mockRejectedValue(new ApiError(400, "an allowance needs plan_prices or plan_price"));
  expect(await savePlan("kling", { billing: "allowance" })).toEqual({ error: "an allowance needs plan_prices or plan_price" });
});

it("saves a limit, and with nothing set goes back to the list's", async () => {
  expect(await saveLimit("sync", { at_once: 3 })).toBeUndefined();
  expect(setLimit).toHaveBeenCalledWith("t1", "sync", { at_once: 3 });

  expect(await saveLimit("kling/kling-4.0", {})).toBeUndefined();
  expect(resetLimit).toHaveBeenCalledWith("t1", "kling/kling-4.0");
});

it("forgets a setting that can't be used by its kind", async () => {
  await forgetSetting("limit", "old-group");
  await forgetSetting("platform_price", "kling");
  await forgetSetting("model_price", "sync/sync-3");

  expect(resetLimit).toHaveBeenCalledWith("t1", "old-group");
  expect(resetPlatformPrices).toHaveBeenCalledWith("t1", "kling");
  expect(resetModelRates).toHaveBeenCalledWith("t1", "sync", "sync-3");
});

it("asks a provider for its plan again", async () => {
  expect(await askForPlan("elevenlabs")).toBeUndefined();
  expect(checkPlan).toHaveBeenCalledWith("t1", "elevenlabs");
});
