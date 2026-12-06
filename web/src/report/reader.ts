/**
 * Small, dependency-free runtime readers for untrusted JSON.
 *
 * Each reader checks one value and returns it typed, or throws `InvalidResultError` with the
 * path of the first problem. Each reader also carries a plain `description` of what it accepts;
 * `result.schema.test.ts` compares the descriptions with `docs/schemas/result.schema.json`, so the
 * readers cannot drift from the exported schema without a failing test.
 *
 * No `eval` or `new Function` is used, so the readers work under the strict CSP
 * (`default-src 'self'`) that nginx will send (CLAUDE.md, "Security rules").
 */

/** What a reader accepts, in the same terms as the JSON Schema it mirrors. */
export type Description =
  | {
      readonly type: "string";
      readonly pattern?: string;
      readonly maxLength?: number;
      readonly format?: StringFormat;
    }
  | { readonly type: "integer"; readonly minimum: number; readonly maximum: number }
  | { readonly type: "number"; readonly minimum: number; readonly maximum: number }
  | { readonly type: "boolean" }
  | { readonly type: "enum"; readonly name: string; readonly values: readonly string[] }
  | {
      readonly type: "object";
      readonly name: string;
      readonly fields: Readonly<Record<string, Description>>;
    }
  | {
      readonly type: "array";
      readonly items: Description;
      readonly minItems?: number;
      readonly maxItems: number;
    }
  | { readonly type: "nullable"; readonly inner: Description }
  | { readonly type: "optional"; readonly inner: Description };

/** The JSON Schema `format` values the string reader checks. */
export type StringFormat = "date-time" | "ipv4";

/** A runtime check for one value of type `T`, plus a description of what it accepts. */
export interface Reader<T> {
  readonly description: Description;
  /**
   * Check `value` and return it typed.
   *
   * @param value - The untrusted value.
   * @param path - Where the value sits in the document, e.g. `rules[0].reason`.
   * @throws InvalidResultError if the value does not match.
   */
  read(value: unknown, path: string): T;
}

/**
 * A reader for a field that may be left out of its object (not in the schema's `required`).
 * Only `objectOf` treats it differently: an absent key is skipped instead of rejected.
 */
export interface OptionalReader<T> extends Reader<T> {
  readonly optional: true;
}

/** Thrown when a value does not match its reader. The message names the path, never the value. */
export class InvalidResultError extends Error {
  override readonly name = "InvalidResultError";
}

function fail(path: string, problem: string): never {
  throw new InvalidResultError(`${path}: ${problem}`);
}

/** True for a plain JSON object (not `null`, not an array). */
export function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

/**
 * Number of Unicode code points, which is how JSON Schema's `maxLength` (and Pydantic) counts.
 * Code points, not grapheme clusters, are wanted here, so `Intl.Segmenter` would be wrong.
 */
function codePoints(text: string): number {
  return Array.from(text).length;
}

/** RFC 3339 date-time, as JSON Schema's `format: date-time` and Pydantic's output use. */
const DATE_TIME = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d{1,9})?(Z|[+-]\d{2}:\d{2})$/;

/** Dotted-quad IPv4 address without leading zeros, as JSON Schema's `format: ipv4` and Pydantic. */
const OCTET = String.raw`(25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)`;
const IPV4 = new RegExp(String.raw`^${OCTET}(\.${OCTET}){3}$`);

interface StringOptions {
  readonly pattern?: string;
  readonly maxLength?: number;
  readonly format?: StringFormat;
}

/**
 * A string reader.
 *
 * @param options - Optional `pattern` (a JSON Schema / ECMA-262 regular expression), `maxLength`
 *   in code points and `format`.
 */
export function string(options: StringOptions = {}): Reader<string> {
  const regex = options.pattern === undefined ? null : new RegExp(options.pattern);
  return {
    description: { type: "string", ...options },
    read(value, path) {
      if (typeof value !== "string") fail(path, "must be a string");
      if (options.maxLength !== undefined && codePoints(value) > options.maxLength) {
        fail(path, `must be at most ${String(options.maxLength)} characters`);
      }
      if (regex !== null && !regex.test(value)) fail(path, "has an invalid format");
      if (options.format === "date-time" && (!DATE_TIME.test(value) || isNaN(Date.parse(value)))) {
        fail(path, "must be an RFC 3339 date-time");
      }
      if (options.format === "ipv4" && !IPV4.test(value)) fail(path, "must be an IPv4 address");
      return value;
    },
  };
}

/** An integer reader with inclusive bounds. */
export function integer(minimum: number, maximum: number): Reader<number> {
  return {
    description: { type: "integer", minimum, maximum },
    read(value, path) {
      if (typeof value !== "number" || !Number.isInteger(value)) fail(path, "must be an integer");
      if (value < minimum || value > maximum) {
        fail(path, `must be between ${String(minimum)} and ${String(maximum)}`);
      }
      return value;
    },
  };
}

/** A finite number reader with inclusive bounds (JSON Schema `type: number`). */
export function number(minimum: number, maximum: number): Reader<number> {
  return {
    description: { type: "number", minimum, maximum },
    read(value, path) {
      if (typeof value !== "number" || !Number.isFinite(value)) fail(path, "must be a number");
      if (value < minimum || value > maximum) {
        fail(path, `must be between ${String(minimum)} and ${String(maximum)}`);
      }
      return value;
    },
  };
}

/** A boolean reader. */
export const boolean: Reader<boolean> = {
  description: { type: "boolean" },
  read(value, path) {
    if (typeof value !== "boolean") fail(path, "must be true or false");
    return value;
  },
};

/** A reader for one of a fixed set of strings, named like the schema's `$defs` entry. */
export function enumOf<T extends string>(name: string, values: readonly T[]): Reader<T> {
  const allowed: readonly string[] = values;
  return {
    description: { type: "enum", name, values },
    read(value, path) {
      if (typeof value !== "string" || !allowed.includes(value)) {
        fail(path, `must be one of ${values.join(", ")}`);
      }
      return value as T;
    },
  };
}

/** An array reader with an upper (and optional lower) item limit. */
export function arrayOf<T>(
  items: Reader<T>,
  limits: { readonly minItems?: number; readonly maxItems: number },
): Reader<readonly T[]> {
  return {
    description: { type: "array", items: items.description, ...limits },
    read(value, path) {
      if (!Array.isArray(value)) fail(path, "must be a list");
      const list: readonly unknown[] = value;
      if (limits.minItems !== undefined && list.length < limits.minItems) {
        fail(path, `must have at least ${String(limits.minItems)} items`);
      }
      if (list.length > limits.maxItems) {
        fail(path, `must have at most ${String(limits.maxItems)} items`);
      }
      return list.map((item, index) => items.read(item, `${path}[${String(index)}]`));
    },
  };
}

/** A reader that also accepts `null`. */
export function nullable<T>(inner: Reader<T>): Reader<T | null> {
  return {
    description: { type: "nullable", inner: inner.description },
    read(value, path) {
      return value === null ? null : inner.read(value, path);
    },
  };
}

/**
 * A reader for a field that may be left out of its object. The field is still checked by `inner`
 * whenever it is present (Phase 2 fields that results from before Phase 2 do not have).
 */
export function optional<T>(inner: Reader<T>): OptionalReader<T> {
  return {
    optional: true,
    description: { type: "optional", inner: inner.description },
    read(value, path) {
      return inner.read(value, path);
    },
  };
}

/**
 * One reader per field of `T`, no extra field possible. A required field of `T` needs a plain
 * reader; an optional field (`key?:`) needs an `optional(...)` reader, so the compiler checks that
 * the readers and the interface agree on which fields may be left out.
 */
export type FieldReaders<T> = {
  readonly [K in keyof T]-?: object extends Pick<T, K>
    ? OptionalReader<Exclude<T[K], undefined>>
    : Reader<T[K]>;
};

function isOptional(reader: Reader<unknown>): boolean {
  return "optional" in reader && reader.optional === true;
}

/**
 * An object reader. Every field is required unless its reader is `optional(...)`, and unknown
 * fields are rejected, as in the schema (`required` lists every other property and
 * `additionalProperties` is false).
 *
 * The mapped type `FieldReaders<T>` makes the compiler check that the readers match the
 * TypeScript interface `T` field by field.
 */
export function objectOf<T extends object>(name: string, fields: FieldReaders<T>): Reader<T> {
  const entries = Object.entries<Reader<unknown>>(fields);
  const names = new Set(entries.map(([key]) => key));
  const description: Record<string, Description> = {};
  for (const [key, reader] of entries) description[key] = reader.description;
  return {
    description: { type: "object", name, fields: description },
    read(value, path) {
      if (!isRecord(value)) fail(path, `must be an object (${name})`);
      for (const key of Object.keys(value)) {
        // The key is untrusted: it is shortened and later rendered as plain text only.
        if (!names.has(key)) fail(path, `has an unexpected field "${key.slice(0, 40)}"`);
      }
      const out: Record<string, unknown> = {};
      for (const [key, reader] of entries) {
        if (!Object.hasOwn(value, key)) {
          if (isOptional(reader)) continue;
          fail(path, `is missing the field "${key}"`);
        }
        out[key] = reader.read(value[key], `${path}.${key}`);
      }
      return out as T;
    },
  };
}
