import { describe, expect, it, vi } from "vitest";

import { ApiError } from "@/lib/api";
import { sceneNumberOf, unlessMissing, unlessNoSuchScene } from "@/lib/not-found";
import { NotFound } from "@/test/next";

vi.mock("next/navigation", async () => (await import("@/test/next")).navigationMock);

/** What a call threw: the error itself, to tell one thrown on as it is from another with the same words. */
function thrownBy(call: () => unknown): unknown {
  try {
    call();
  } catch (error) {
    return error;
  }
  throw new Error("Expected it to throw, but it returned");
}

describe("sceneNumberOf", () => {
  it("reads a whole number from 1", () => {
    expect([sceneNumberOf("1"), sceneNumberOf("12")]).toEqual([1, 12]);
  });

  it("leaves a number past what a scene can have to the API, which knows the largest", () => {
    expect(sceneNumberOf("2147483648")).toBe(2147483648);
  });

  it.each(["0", "-1", "1.5", "abc", "", "Infinity"])("isn't found for '%s'", (n) => {
    expect(thrownBy(() => sceneNumberOf(n))).toBeInstanceOf(NotFound);
  });
});

describe("unlessMissing", () => {
  it("isn't found when the API has no such project or scene", () => {
    expect(thrownBy(() => unlessMissing(new ApiError(404, "No project 'nowhere'")))).toBeInstanceOf(NotFound);
  });

  it.each([409, 422, 500])("throws on any other answer of the API's as it is: %i", (status) => {
    const error = new ApiError(status, "Not that");
    expect(thrownBy(() => unlessMissing(error))).toBe(error);
  });

  it("throws on a failure that isn't the API's answer as it is", () => {
    const error = new TypeError("fetch failed");
    expect(thrownBy(() => unlessMissing(error))).toBe(error);
  });
});

describe("unlessNoSuchScene", () => {
  it.each([404, 422])("isn't found when the API has no such scene, or refuses its number: %i", (status) => {
    expect(thrownBy(() => unlessNoSuchScene(new ApiError(status, "Not that")))).toBeInstanceOf(NotFound);
  });

  it.each([401, 409, 500])("throws on any other answer of the API's as it is: %i", (status) => {
    const error = new ApiError(status, "Not that");
    expect(thrownBy(() => unlessNoSuchScene(error))).toBe(error);
  });

  it("throws on a failure that isn't the API's answer as it is", () => {
    const error = new TypeError("fetch failed");
    expect(thrownBy(() => unlessNoSuchScene(error))).toBe(error);
  });
});
