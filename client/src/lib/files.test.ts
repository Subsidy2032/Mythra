import { expect, it } from "vitest";

import { viewVersion } from "@/lib/files";

it("gives a view of each place an address of its own, though both have their first takes in use", () => {
  expect(viewVersion("bar", 1, 1)).not.toBe(viewVersion("street", 1, 1));
  expect(viewVersion("bar", 1, 1)).not.toBe(viewVersion("bar", 2, 1));
  expect(viewVersion("bar", 1, 1)).not.toBe(viewVersion("bar", 1, 2));
  expect(viewVersion("bar", null, 1)).toBe("bar-1");
});
