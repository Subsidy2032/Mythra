import { expect, it } from "vitest";

import { afterFailure, unheardOf } from "@/lib/failed-saves";

it("keeps what an edit has added for the next save, whatever fails after it, and says only the last failure", () => {
  const added = ["location/harbour", "character/mara"];
  let state = afterFailure({ error: "Project is busy", added }, null, "No answer");
  expect(state).toEqual({ error: "No answer", refusal: undefined, added });
  state = afterFailure(state, "/login", "No answer");
  expect(state).toEqual({ error: undefined, refusal: "/login", added });
  expect(afterFailure(state, null, "No answer")).toEqual({ error: "No answer", refusal: undefined, added });
  expect(afterFailure<{ error?: string }>(undefined, null, "No answer")).toEqual({ error: "No answer", refusal: undefined });
});

it("says that a chosen file can have changed, only where one was sent", () => {
  const form = new FormData();
  form.set("title", "Night Signal");
  // A file field that's left empty sends an empty file.
  form.set("image", new File([], ""));
  expect(unheardOf(form, "No answer.")).toBe("No answer.");
  expect(unheardOf({ shots: [] }, "No answer.")).toBe("No answer.");
  form.set("image", new File(["x"], "mara.png"));
  expect(unheardOf(form, "No answer.")).toMatch(/^No answer\. A file you chose/);
});
