/**
 * Drift test: the hand-written readers in `result.ts` must describe exactly what
 * `docs/schemas/result.schema.json` (exported from `changetwin/schema.py`) allows.
 *
 * If the Python model changes and the schema is re-exported, this test fails until the TypeScript
 * types and readers are updated to match.
 */
import { describe, expect, it } from "vitest";

import { repoText } from "../test/repoFiles";
import type { Description } from "./reader";
import { resultReader } from "./result";

type JsonSchema = Record<string, unknown>;

const ROOT = JSON.parse(repoText("docs/schemas/result.schema.json")) as JsonSchema;
const DEFS = ROOT.$defs as Record<string, JsonSchema>;

function definition(ref: string): [string, JsonSchema] {
  const name = ref.replace("#/$defs/", "");
  const def = DEFS[name];
  if (def === undefined) throw new Error(`unknown $ref ${ref}`);
  return [name, def];
}

function objectDescription(name: string, node: JsonSchema): Description {
  const properties = node.properties as Record<string, JsonSchema>;
  const required = new Set(node.required as string[]);
  // The readers reject extra fields, and every listed key must be a property.
  expect(node.additionalProperties, `${name}.additionalProperties`).toBe(false);
  expect(
    [...required].every((key) => key in properties),
    `${name}.required`,
  ).toBe(true);
  const fields: Record<string, Description> = {};
  for (const [key, value] of Object.entries(properties)) {
    const inner = toDescription(value);
    if (required.has(key)) {
      fields[key] = inner;
    } else {
      // A property left out of `required` may be absent (Phase 2 fields); its default is null.
      expect(value.default, `${name}.${key}.default`).toBeNull();
      fields[key] = { type: "optional", inner };
    }
  }
  return { type: "object", name, fields };
}

/** Turn a JSON Schema node into the same `Description` shape the readers produce. */
function toDescription(node: JsonSchema): Description {
  if (typeof node.$ref === "string") {
    const [name, def] = definition(node.$ref);
    if (Array.isArray(def.enum)) return { type: "enum", name, values: def.enum as string[] };
    return objectDescription(name, def);
  }
  if (Array.isArray(node.anyOf)) {
    const options = node.anyOf as JsonSchema[];
    const nonNull = options.filter((option) => option.type !== "null");
    const [inner] = nonNull;
    expect(options).toHaveLength(2);
    expect(nonNull).toHaveLength(1);
    if (inner === undefined) throw new Error("anyOf without a non-null option");
    return { type: "nullable", inner: toDescription(inner) };
  }
  switch (node.type) {
    case "string": {
      const out: Record<string, unknown> = { type: "string" };
      for (const key of ["pattern", "maxLength", "format"]) {
        if (node[key] !== undefined) out[key] = node[key];
      }
      return out as Description;
    }
    case "integer":
      return { type: "integer", minimum: node.minimum as number, maximum: node.maximum as number };
    case "number":
      return { type: "number", minimum: node.minimum as number, maximum: node.maximum as number };
    case "boolean":
      return { type: "boolean" };
    case "array": {
      const out: Record<string, unknown> = {
        type: "array",
        items: toDescription(node.items as JsonSchema),
        maxItems: node.maxItems,
      };
      if (node.minItems !== undefined) out.minItems = node.minItems;
      return out as Description;
    }
    default:
      throw new Error(`schema node type not handled by the readers: ${JSON.stringify(node)}`);
  }
}

describe("result readers against docs/schemas/result.schema.json", () => {
  it("describe exactly the exported schema: fields, enums, patterns, limits, nullability", () => {
    expect(resultReader.description).toEqual(objectDescription("Result", ROOT));
  });

  it("cover every enum and object definition in the schema", () => {
    const used = new Set<string>();
    const walk = (description: Description): void => {
      if (description.type === "enum") used.add(description.name);
      if (description.type === "object") {
        used.add(description.name);
        Object.values(description.fields).forEach(walk);
      }
      if (description.type === "array") walk(description.items);
      if (description.type === "nullable" || description.type === "optional") {
        walk(description.inner);
      }
    };
    walk(resultReader.description);
    expect([...used].sort()).toEqual([...Object.keys(DEFS), "Result"].sort());
  });
});
