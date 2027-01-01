import { notFound, redirect } from "next/navigation";
import { expect, it } from "vitest";

import { whyLeft } from "./kept";

/** What a page throws, by Next's own functions. */
function thrown(by: () => unknown): unknown {
  try {
    by();
  } catch (error) {
    return error;
  }
}

it("tells why a page leads elsewhere, by what Next throws for it", () => {
  expect(whyLeft(thrown(() => notFound()))).toBe("missing");
  expect(whyLeft(thrown(() => redirect("/projects/night-signal?output=set/location/lighthouse")))).toBe("away");
  // The form finds that out itself, and says it in its own words.
  expect(whyLeft(thrown(() => redirect("/login")))).toBe("session");
  expect(whyLeft(thrown(() => redirect("/change-password")))).toBe("session");
  expect(whyLeft(new Error("The API failed"))).toBeNull();
  expect(whyLeft("nothing")).toBeNull();
});
