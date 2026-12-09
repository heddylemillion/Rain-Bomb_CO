import { readFileSync } from "node:fs";

import openapiTS, { astToString, COMMENT_HEADER } from "openapi-typescript";
import { expect, it } from "vitest";

// lib/api-schema.d.ts must be exactly what `pnpm gen:api` makes from lib/openapi.json.
it("the generated API types match the OpenAPI snapshot", async () => {
  const spec = new URL("./openapi.json", import.meta.url);
  const expected = `${COMMENT_HEADER}${astToString(await openapiTS(spec, { silent: true }))}`;
  const actual = readFileSync(new URL("./api-schema.d.ts", import.meta.url), "utf8");
  expect(actual, "lib/api-schema.d.ts is out of date: run `pnpm gen:api`").toBe(expected);
});
