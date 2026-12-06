import { describe, expect, it } from "vitest";

import { graphicName, isColor } from "./graphics";

describe("graphicName", () => {
  it("is the file's name without its extension, with - and _ as spaces", () => {
    expect(graphicName("fizz-logo_white.png", [])).toBe("fizz logo white");
    expect(graphicName("End card.final.webp", [])).toBe("End card.final");
  });

  it("gets a number when its ID is taken", () => {
    expect(graphicName("logo.png", ["logo"])).toBe("logo 2");
    expect(graphicName("Logo.png", ["logo", "logo_2"])).toBe("Logo 3");
  });

  it("is Graphic when the file's name has no letters or digits", () => {
    expect(graphicName("--.png", [])).toBe("Graphic");
    expect(graphicName("__.png", ["graphic"])).toBe("Graphic 2");
  });
});

describe("isColor", () => {
  it("takes #rrggbb in lowercase, as colour fields give it", () => {
    expect(isColor("#1a2b3c")).toBe(true);
    expect(isColor("#1A2B3C")).toBe(false);
    expect(isColor("white")).toBe(false);
  });
});
