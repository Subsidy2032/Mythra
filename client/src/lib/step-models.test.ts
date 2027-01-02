import { describe, expect, it } from "vitest";

import { apiStepModel } from "@/test/models";
import { RULES } from "@/test/rules";

import { modelsThatCantRun } from "./step-models";

const NEEDS_KEY = "Kling's API key isn't set. Add it in Settings to use its models.";
const needsKey = { platform: "kling", unavailable: NEEDS_KEY, unavailable_kind: "api_key" } as const;
const noClient = {
  platform: "closed",
  unavailable: "No client runs closed/closed-music any more",
  unavailable_kind: "no_client",
} as const;

describe("modelsThatCantRun", () => {
  it("says a model once, with every step that uses it", () => {
    const models = [
      apiStepModel({ step: "script", model_id: "fake-text" }),
      apiStepModel({ step: "reference_image", model_id: "kling-image", ...needsKey }),
      apiStepModel({ step: "keyframe", model_id: "kling-image", ...needsKey }),
    ];
    expect(modelsThatCantRun(models, RULES.steps)).toEqual([
      {
        key: "kling/kling-image",
        steps: "Reference images and Keyframe",
        model: "kling-image (kling)",
        reason: NEEDS_KEY,
        kind: "api_key",
      },
    ]);
  });

  it("leaves out the models that can run", () => {
    const models = [
      apiStepModel({ step: "script", model_id: "fake-text" }),
      apiStepModel({ step: "video", model_id: "fake-video" }),
    ];
    expect(modelsThatCantRun(models, RULES.steps)).toEqual([]);
    expect(modelsThatCantRun([], RULES.steps)).toEqual([]);
  });

  it("follows the API's order, and ends each reason as a sentence", () => {
    const models = [
      apiStepModel({ step: "video", model_id: "kling-4.0", ...needsKey }),
      apiStepModel({ step: "lipsync", model_id: "fake-lipsync" }),
      apiStepModel({ step: "music", model_id: "closed-music", ...noClient }),
    ];
    const said = modelsThatCantRun(models, RULES.steps);
    expect(said.map((each) => [each.steps, each.model, each.kind])).toEqual([
      ["Video", "kling-4.0 (kling)", "api_key"],
      ["Music", "closed-music (closed)", "no_client"],
    ]);
    expect(said.map((each) => each.reason)).toEqual([NEEDS_KEY, "No client runs closed/closed-music any more."]);
  });

  it("tells models of one ID apart by their platforms", () => {
    const models = [
      apiStepModel({ step: "video", model_id: "same", ...needsKey }),
      apiStepModel({ step: "music", model_id: "same", ...noClient }),
    ];
    expect(modelsThatCantRun(models, RULES.steps).map((each) => each.key)).toEqual(["kling/same", "closed/same"]);
  });

  it("names a step the client doesn't know by its name", () => {
    const models = [
      apiStepModel({ step: "hologram", model_id: "kling-4.0", ...needsKey }),
      apiStepModel({ step: "video", model_id: "kling-4.0", ...needsKey }),
    ];
    expect(modelsThatCantRun(models, RULES.steps)[0].steps).toBe("hologram and Video");
  });
});
