import { describe, expect, it } from "vitest";

import { asSentence } from "./sentences";

describe("asSentence", () => {
  it("ends words that aren't a sentence with a full stop", () => {
    expect(asSentence("No client runs gone/old-video any more")).toBe("No client runs gone/old-video any more.");
  });

  it("leaves a sentence that has its own end", () => {
    const reason = "Kling's API key isn't set. Add it in Settings to use its models.";
    expect(asSentence(reason)).toBe(reason);
    expect(asSentence("Is Ollama running?")).toBe("Is Ollama running?");
  });
});
