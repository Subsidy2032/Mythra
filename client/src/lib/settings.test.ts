import { describe, expect, it } from "vitest";

import { perUnit, rateUnit, reportedTerms, sentRate, shownRate } from "./settings";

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

describe("a reported plan's terms", () => {
  const pack = { name: "Trial pack", allowance: 64, used: 10, left: 54, renews_at: null, ends_at: "2027-01-09T09:44:31Z", read_seconds_ago: 0 };

  it("say which come from the report and which were entered", () => {
    expect(reportedTerms("Kling", pack, "", "")).toBe(
      "Kling reports 64 units, until Jan 9, 2027. With nothing entered for them, its units and its last day come from the report.",
    );
    expect(reportedTerms("Kling", pack, "64", "2027-01-09")).toBe(
      "Kling reports 64 units, until Jan 9, 2027. The allowance and the last day entered here are used instead.",
    );
    expect(reportedTerms("Kling", pack, "100", "")).toBe(
      "Kling reports 64 units, until Jan 9, 2027. With nothing entered for it, its last day comes from the report. The allowance entered here is used instead.",
    );
  });

  it("say when a plan renews rather than ends", () => {
    const monthly = { ...pack, name: "starter", allowance: 38846, ends_at: null, renews_at: "2026-12-21T16:03:17Z" };
    expect(reportedTerms("ElevenLabs", monthly, "", "")).toBe(
      "ElevenLabs reports 38,846 units, renewing on Dec 21, 2026. With nothing entered for it, its units come from the report.",
    );
  });
});
