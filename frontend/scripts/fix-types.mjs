// The Python schema leaves normalized_value open (a number, a string or a date), but json-schema-to-typescript
// turns an empty schema into an object type. Real reports hold plain values, so make it `unknown`.
import { readFileSync, writeFileSync } from "node:fs";

const file = new URL("../src/types/report.ts", import.meta.url);
const fixed = readFileSync(file, "utf8").replace(
  /export interface (NormalizedValue1?) \{\n  \[k: string\]: unknown;\n\}/g,
  "export type $1 = unknown;",
);
writeFileSync(file, fixed);
