import { describe, expect, it } from "vitest";

import { perUnit, rateUnit, sentRate, shownRate } from "./settings";

describe("rates", () => {
  it("are shown per the units the API says, without float noise, and sent back per one", () => {
    expect(shownRate(0.000004, 1_000_000)).toBe(4);
    expect(shownRate(0.157, 1)).toBe(0.157);
    expect(sentRate(4, 1_000_000)).toBe(0.000004);
    expect(sentRate(10.7, 1_000_000)).toBe(0.0000107);
  });

  it("say what they're per and counted in", () => {
    expect(perUnit("input tokens", 1_000_000)).toBe("per million input tokens");
    expect(perUnit("characters", 1000)).toBe("per thousand characters");
    expect(perUnit("seconds", 1)).toBe("per second");
    expect(rateUnit("per_use", "USD")).toBe("$");
    expect(rateUnit("allowance", "USD")).toBe("Plan units");
  });
});
