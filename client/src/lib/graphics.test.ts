import { describe, expect, it } from "vitest";

import { graphicName, isColor } from "./graphics";

describe("graphicName", () => {
  it("is the file's name without its extension, with - and _ as spaces", () => {
    expect(graphicName("fizz-logo_white.png", [])).toBe("fizz logo white");
    expect(graphicName("End card.final.webp", [])).toBe("End card.final");
  });

  it("gets a number when another graphic has the name", () => {
    expect(graphicName("logo.png", ["Logo"])).toBe("logo 2");
    expect(graphicName("Logo.png", ["logo", "logo 2"])).toBe("Logo 3");
  });

  it("can be in any script", () => {
    expect(graphicName("לוגו-לבן.png", [])).toBe("לוגו לבן");
    expect(graphicName("לוגו.png", ["לוגו"])).toBe("לוגו 2");
  });

  it("is Graphic when the file's name has no letters or digits", () => {
    expect(graphicName("--.png", [])).toBe("Graphic");
    expect(graphicName("__.png", ["Graphic"])).toBe("Graphic 2");
  });
});

describe("isColor", () => {
  it("takes #rrggbb in lowercase, as colour fields give it", () => {
    expect(isColor("#1a2b3c")).toBe(true);
    expect(isColor("#1A2B3C")).toBe(false);
    expect(isColor("white")).toBe(false);
  });
});
