import { globSync, readFileSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

import { expect, it } from "vitest";

const HERE = fileURLToPath(new URL(".", import.meta.url));
const SOURCE = resolve(HERE, "../../../..");
/** Classes that only say what something is: nothing is styled by them. */
const PLAIN = ["stripLabel", "rulerName"];

it("has every class that the project's pages take from a stylesheet in that stylesheet", () => {
  const missing = globSync("**/*.tsx", { cwd: HERE }).flatMap((file) => {
    const code = readFileSync(join(HERE, file), "utf8");
    return [...code.matchAll(/^import (\w+) from "(.+\.module\.css)";$/gm)].flatMap(([, name, from]) => {
      const sheet = from.startsWith("@/") ? join(SOURCE, from.slice(2)) : resolve(HERE, dirname(file), from);
      const classes = new Set(readFileSync(sheet, "utf8").replace(/\/\*[^]*?\*\//g, "").match(/(?<=\.)[a-z][\w-]*/gi));
      const used = [...code.matchAll(new RegExp(`\\b${name}\\.(\\w+)`, "g"))].map(([, each]) => each);
      return used.filter((each) => each !== "module" && !classes.has(each) && !PLAIN.includes(each)).map((each) => `${file}: ${each}`);
    });
  });
  expect(missing).toEqual([]);
});
