/**
 * The `result.json` format (ADR 0004) as TypeScript types, and its runtime check.
 *
 * The types are written by hand to mirror `docs/schemas/result.schema.json`, which is exported from
 * `changetwin/schema.py` (the single source of truth). Two checks keep them in line:
 * - at compile time, `objectOf<T>` needs exactly one reader per field of each interface;
 * - at test time, `result.schema.test.ts` compares every reader's description (fields, enums,
 *   patterns, limits, nullability) with the exported JSON Schema.
 *
 * `parseResult` adds two cross-field checks the web page relies on (rules R1 to R6 in order, and
 * a priority only on a `changetwin` FAIL). The other cross-field rules are enforced by the Pydantic
 * models on the server; the page does not repeat them.
 */
import {
  arrayOf,
  boolean,
  enumOf,
  integer,
  InvalidResultError,
  nullable,
  objectOf,
  string,
  type Reader,
} from "./reader";

export const RULE_IDS = ["R1", "R2", "R3", "R4", "R5", "R6"] as const;
export const VERDICTS = ["PASS", "FAIL", "UNKNOWN"] as const;
export const CHECK_STATUSES = ["pass", "fail", "skipped"] as const;
export const EXPECTS = ["ALLOW", "DENY"] as const;
export const PRIORITIES = ["High", "Medium", "Low"] as const;
export const SNAPSHOTS = ["old", "new"] as const;
export const WORKFLOWS = ["batfish_only", "any_warning", "changetwin"] as const;
export const CHANGE_TYPES = ["ACL", "ROUTE", "MIXED"] as const;
export const DISPOSITIONS = [
  "ACCEPTED",
  "DELIVERED_TO_SUBNET",
  "EXITS_NETWORK",
  "DENIED_IN",
  "DENIED_OUT",
  "NO_ROUTE",
  "NULL_ROUTED",
  "NEIGHBOR_UNREACHABLE",
  "LOOP",
  "INSUFFICIENT_INFO",
] as const;

export type RuleId = (typeof RULE_IDS)[number];
export type Verdict = (typeof VERDICTS)[number];
export type CheckStatus = (typeof CHECK_STATUSES)[number];
export type Expect = (typeof EXPECTS)[number];
export type Priority = (typeof PRIORITIES)[number];
export type Snapshot = (typeof SNAPSHOTS)[number];
export type Workflow = (typeof WORKFLOWS)[number];
export type ChangeType = (typeof CHANGE_TYPES)[number];
export type Disposition = (typeof DISPOSITIONS)[number];

/** Outcome of the coverage-gate checks C1 (device), C2 (link) and C3 (warning). */
export interface Checks {
  readonly C1: CheckStatus;
  readonly C2: CheckStatus;
  readonly C3: CheckStatus;
}

/** A point-to-point link between two device interfaces. */
export interface Link {
  readonly a: string;
  readonly a_if: string;
  readonly b: string;
  readonly b_if: string;
}

/** One Batfish warning mapped to a config block. `text` is untrusted: plain text only. */
export interface ConfigWarning {
  readonly snapshot: Snapshot;
  readonly file: string;
  readonly line: number | null;
  readonly text: string;
  readonly block: string | null;
  readonly device: string | null;
}

/** Batfish facts for one rule. */
export interface BatfishFacts {
  readonly old_ok: boolean;
  readonly new_ok: boolean;
  readonly dispositions: readonly Disposition[];
  readonly diff_flows: number;
  readonly diff_zones: number;
  readonly trace_hops: number;
}

/** The result for one rule. */
export interface RuleResult {
  readonly rule: RuleId;
  readonly name: string;
  readonly expect: Expect;
  readonly rule_priority: number;
  readonly protected: boolean;
  readonly verdict: Verdict;
  readonly reason: string;
  readonly checks: Checks;
  readonly missing_devices: readonly string[];
  readonly missing_links: readonly Link[];
  readonly related_warnings: readonly ConfigWarning[];
  readonly unrelated_warnings: readonly ConfigWarning[];
  readonly batfish: BatfishFacts;
  readonly priority: Priority | null;
}

/** Versions of the analysis tools used for a result. */
export interface ToolVersions {
  readonly batfish_image: string;
  readonly pybatfish: string;
}

/** A full `result.json`. */
export interface Result {
  readonly case_id: string;
  readonly workflow: Workflow;
  readonly change_type: ChangeType;
  readonly tool_versions: ToolVersions;
  readonly rules: readonly RuleResult[];
  readonly git_commit: string;
  readonly created_at: string;
}

const COUNT_MAX = 10_000_000;
const ONE_LINE = String.raw`^[^\x00-\x1f\x7f]+$`;
const ONE_LINE_TAB = String.raw`^[^\x00-\x08\x0a-\x1f\x7f]+$`;
const DEVICE = "^[a-z0-9][a-z0-9-]{0,62}$";
const INTERFACE =
  "^(GigabitEthernet|FastEthernet|TenGigabitEthernet|Ethernet|Loopback|Serial|Tunnel|Vlan|Port-channel)[0-9]+(/[0-9]+){0,2}(\\.[0-9]+)?$";

const checksReader = objectOf<Checks>("Checks", {
  C1: enumOf("CheckStatus", CHECK_STATUSES),
  C2: enumOf("CheckStatus", CHECK_STATUSES),
  C3: enumOf("CheckStatus", CHECK_STATUSES),
});

const linkReader = objectOf<Link>("Link", {
  a: string({ pattern: DEVICE }),
  a_if: string({ pattern: INTERFACE, maxLength: 64 }),
  b: string({ pattern: DEVICE }),
  b_if: string({ pattern: INTERFACE, maxLength: 64 }),
});

const warningReader = objectOf<ConfigWarning>("ConfigWarning", {
  snapshot: enumOf("Snapshot", SNAPSHOTS),
  file: string({ pattern: String.raw`^configs/[A-Za-z0-9][A-Za-z0-9_-]{0,63}\.(cfg|txt)$` }),
  line: nullable(integer(1, COUNT_MAX)),
  text: string({ pattern: ONE_LINE_TAB, maxLength: 1000 }),
  block: nullable(string({ pattern: ONE_LINE_TAB, maxLength: 300 })),
  device: nullable(string({ pattern: DEVICE })),
});

const batfishReader = objectOf<BatfishFacts>("BatfishFacts", {
  old_ok: boolean,
  new_ok: boolean,
  dispositions: arrayOf(enumOf("Disposition", DISPOSITIONS), { maxItems: 10 }),
  diff_flows: integer(0, COUNT_MAX),
  diff_zones: integer(0, COUNT_MAX),
  trace_hops: integer(0, COUNT_MAX),
});

const ruleResultReader = objectOf<RuleResult>("RuleResult", {
  rule: enumOf("RuleId", RULE_IDS),
  name: string({ pattern: ONE_LINE, maxLength: 80 }),
  expect: enumOf("Expect", EXPECTS),
  rule_priority: integer(1, 3),
  protected: boolean,
  verdict: enumOf("Verdict", VERDICTS),
  reason: string({ pattern: ONE_LINE, maxLength: 500 }),
  checks: checksReader,
  missing_devices: arrayOf(string({ pattern: DEVICE }), { maxItems: 64 }),
  missing_links: arrayOf(linkReader, { maxItems: 256 }),
  related_warnings: arrayOf(warningReader, { maxItems: 1000 }),
  unrelated_warnings: arrayOf(warningReader, { maxItems: 1000 }),
  batfish: batfishReader,
  priority: nullable(enumOf("Priority", PRIORITIES)),
});

const toolVersionsReader = objectOf<ToolVersions>("ToolVersions", {
  batfish_image: string({ pattern: "^sha256:[0-9a-f]{64}$" }),
  pybatfish: string({ pattern: String.raw`^[0-9]+(\.[0-9]+){1,3}$`, maxLength: 32 }),
});

/** The reader for a whole `result.json` (structure only; see `parseResult`). */
export const resultReader: Reader<Result> = objectOf<Result>("Result", {
  case_id: string({ pattern: "^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$" }),
  workflow: enumOf("Workflow", WORKFLOWS),
  change_type: enumOf("ChangeType", CHANGE_TYPES),
  tool_versions: toolVersionsReader,
  rules: arrayOf(ruleResultReader, { minItems: 6, maxItems: 6 }),
  git_commit: string({ pattern: "^[0-9a-f]{7,40}$" }),
  created_at: string({ format: "date-time" }),
});

/** The outcome of `parseResult`: a checked result, or one plain-text problem. */
export type ParseOutcome =
  { readonly ok: true; readonly result: Result } | { readonly ok: false; readonly problem: string };

/**
 * Check an untrusted, already JSON-parsed value and return it as a `Result`.
 *
 * @param value - The parsed JSON.
 * @returns `{ ok: true, result }`, or `{ ok: false, problem }` naming the first problem found.
 */
export function parseResult(value: unknown): ParseOutcome {
  try {
    const result = resultReader.read(value, "result");
    result.rules.forEach((entry, index) => {
      const where = `result.rules[${String(index)}]`;
      if (entry.rule !== RULE_IDS[index]) {
        throw new InvalidResultError(`${where}.rule: rules must be R1 to R6 in order`);
      }
      if (
        entry.priority !== null &&
        (result.workflow !== "changetwin" || entry.verdict !== "FAIL")
      ) {
        throw new InvalidResultError(
          `${where}.priority: a priority is set only for a changetwin FAIL`,
        );
      }
    });
    return { ok: true, result };
  } catch (error: unknown) {
    if (error instanceof InvalidResultError) return { ok: false, problem: error.message };
    throw error;
  }
}
