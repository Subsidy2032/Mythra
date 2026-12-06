import { describe, expect, it } from "vitest";

import { newEndCard } from "@/lib/timeline";
import { cutLabel, edgeDraft, edgesLabel, endCardLabel, parseSeconds } from "@/lib/transitions";

describe("cutLabel", () => {
  it("names the cut with its length", () => {
    expect(cutLabel(undefined)).toBe("Cut");
    expect(cutLabel({ kind: "cut", seconds: 0.5 })).toBe("Cut");
    expect(cutLabel({ kind: "dissolve", seconds: 0.5 })).toBe("Dissolve · 0.5 s");
    expect(cutLabel({ kind: "fade_black", seconds: 1 })).toBe("Fade through black · 1 s");
  });
});

describe("edgesLabel", () => {
  const none = { fade_seconds: 0, black_seconds: 0 };

  it("says how the scene opens and ends", () => {
    expect(edgesLabel({ opening: none, ending: { fade_seconds: 1, black_seconds: 0 }})).toBe(
      "Cuts in · Fades out over 1 s",
    );
    expect(edgesLabel({ opening: none, ending: none})).toBe("Cuts in · Cuts out");
  });

  it("puts black before and after", () => {
    const opening = { fade_seconds: 0.5, black_seconds: 1 };
    const ending = { fade_seconds: 0, black_seconds: 2 };
    expect(edgesLabel({ opening, ending})).toBe("1 s of black, then fades in over 0.5 s · Cuts out, then 2 s of black");
  });
});

describe("endCardLabel", () => {
  it("says what the scene ends on, and for how long", () => {
    const card = newEndCard("logo");
    expect(endCardLabel(card, "Logo")).toBe("Ends on Logo, held 3 s after");
    expect(endCardLabel({ ...card, over_seconds: 1.5 }, "Logo")).toBe("Ends on Logo, over the last 1.5 s and held 3 s after");
    expect(endCardLabel({ ...card, over_seconds: 2, after_seconds: 0 }, null)).toBe("Ends on a deleted graphic, over the last 2 s");
  });
});

describe("parseSeconds", () => {
  it("reads a length up to the most allowed, empty as none", () => {
    expect(parseSeconds(" 1.5 ", 3)).toBe(1.5);
    expect(parseSeconds("", 3)).toBe(0);
    expect(parseSeconds("3", 3)).toBe(3);
  });

  it("refuses what isn't a length in range", () => {
    for (const text of ["3.5", "-1", "soon", "Infinity"]) expect(parseSeconds(text, 3)).toBeUndefined();
  });
});

it("shows an edge's lengths, leaving none empty", () => {
  expect(edgeDraft({ fade_seconds: 1, black_seconds: 0 })).toEqual({ fade: "1", black: "" });
});
