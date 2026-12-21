/**
 * The `result.json` format (ADR 0004) as TypeScript types, and its runtime check.
 *
 * The types are written by hand to mirror `docs/schemas/result.schema.json`, which is exported from
 * `changetwin/schema.py` (the single source of truth). Two checks keep them in line:
 * - at compile time, `objectOf<T>` needs exactly one reader per field of each interface;
 * - at test time, `result.schema.test.ts` compares every reader's description (fields, enums,
 *   patterns, limits, nullability) with the exported JSON Schema.
 *
 * Phase 2 (ADRs 0006, 0007, 0012, 0013) added `rules[*].root_cause`, `rules[*].dependency_coverage`,
 * `rollback`, `unintended_impact` and `lint`. They are optional (`?:`): results written before
 * Phase 2 leave them out, and the baseline workflows set them to `null`. All text in them (config
 * lines, block and ACL names, reasons) is untrusted and is rendered as plain text only.
 *
 * Phase 3 (ADR 0012 upgrade 3, ADR 0013 item 7, issue #81) added `rules[*].fix_hint`, `rollout` and
 * `lint_incomplete`, optional in the same way. The server leaves them out when they are null.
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
  number,
  objectOf,
  optional,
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
export const RESPONSIBLE_KINDS = ["ACL_LINE", "ROUTE"] as const;
export const LINE_CHANGES = ["added", "removed", "changed", "unchanged"] as const;
export const FIX_ACTIONS = ["remove_line", "restore_line", "restore_route", "move_line"] as const;
export const FIX_STATUSES = ["verified", "not_verified"] as const;
export const IMPACT_DIRECTIONS = ["newly_allowed", "newly_blocked"] as const;
export const IMPACT_STATUSES = [
  "complete",
  "capped",
  "timed_out",
  "incomplete_input",
  "error",
] as const;
export const ROLLBACK_STATUSES = ["restores_all", "breaks_rules", "unknown"] as const;
export const LINT_CODES = [
  "PERMIT_IP_ANY_ANY",
  "DENY_REMOVED_ABOVE_PERMIT",
  "SHADOWED_LINE",
  "SHADOWING_LINE",
  "DENY_WITHOUT_LOG",
] as const;

export const GATE_CHECKS = ["C1", "C2", "C3"] as const;
export const CONFIG_BLOCK_KINDS = ["acl", "routing", "interface", "banner", "other"] as const;
export const HINT_LINE_STATUSES = ["found", "no_line", "file_not_read", "outside_file"] as const;
export const BLOCK_PROBLEMS = ["not_defined", "not_found"] as const;
export const ROLLOUT_STATUSES = [
  "safe_order_found",
  "no_safe_order_found",
  "not_applicable",
  "not_checked",
  "capped",
  "timed_out",
  "incomplete_input",
  "error",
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
export type ResponsibleKind = (typeof RESPONSIBLE_KINDS)[number];
export type LineChange = (typeof LINE_CHANGES)[number];
export type FixAction = (typeof FIX_ACTIONS)[number];
export type FixStatus = (typeof FIX_STATUSES)[number];
export type ImpactDirection = (typeof IMPACT_DIRECTIONS)[number];
export type ImpactStatus = (typeof IMPACT_STATUSES)[number];
export type RollbackStatus = (typeof ROLLBACK_STATUSES)[number];
export type LintCode = (typeof LINT_CODES)[number];
export type GateCheck = (typeof GATE_CHECKS)[number];
export type ConfigBlockKind = (typeof CONFIG_BLOCK_KINDS)[number];
export type HintLineStatus = (typeof HINT_LINE_STATUSES)[number];
export type BlockProblem = (typeof BLOCK_PROBLEMS)[number];
export type RolloutStatus = (typeof ROLLOUT_STATUSES)[number];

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

/** One concrete packet (ADR 0006). */
export interface Flow {
  readonly src_ip: string;
  readonly dst_ip: string;
  readonly protocol: string;
  readonly dst_port: number | null;
  readonly start_location: string;
}

/** One device on a flow's path, from a Batfish trace (ADRs 0006, 0009). */
export interface TraceHop {
  readonly device: string;
  readonly in_interface: string | null;
  readonly out_interface: string | null;
  readonly action: string;
  readonly filter: string | null;
}

/** The config line that decides the failing flow's new outcome. `text` is untrusted. */
export interface ResponsibleLine {
  readonly kind: ResponsibleKind;
  readonly change: LineChange;
  readonly device: string;
  readonly file: string;
  readonly block: string;
  readonly old_line: number | null;
  readonly new_line: number | null;
  readonly text: string;
}

/** The proposed fix: advice only, never applied. `lines` are untrusted. */
export interface FixSuggestion {
  readonly action: FixAction;
  readonly device: string;
  readonly file: string;
  readonly block: string;
  readonly lines: readonly string[];
  readonly status: FixStatus;
  readonly status_reason: string | null;
}

/** Why a `changetwin` FAIL happened (ADRs 0006, 0012). */
export interface RootCause {
  readonly flow: Flow;
  readonly old_path: readonly TraceHop[];
  readonly new_path: readonly TraceHop[];
  readonly old_disposition: Disposition;
  readonly new_disposition: Disposition;
  readonly responsible: ResponsibleLine | null;
  readonly not_found_reason: string | null;
  readonly fix: FixSuggestion | null;
}

/** Dependency devices with a usable file (C1). */
export interface DeviceCoverage {
  readonly ok: number;
  readonly total: number;
  readonly missing: readonly string[];
}

/** Dependency links found in `layer3Edges` (C2). */
export interface LinkCoverage {
  readonly ok: number;
  readonly total: number;
  readonly missing: readonly Link[];
}

/** One config block of one device. */
export interface BlockRef {
  readonly device: string;
  readonly block: string;
}

/** Dependency blocks with no related warning (C3). */
export interface BlockCoverage {
  readonly ok: number;
  readonly total: number;
  readonly not_understood: readonly BlockRef[];
}

/** How much of a rule's dependency set is present and understood (ADR 0013 item 8). */
export interface DependencyCoverage {
  readonly devices: DeviceCoverage;
  readonly links: LinkCoverage;
  readonly blocks: BlockCoverage;
  readonly ratio: number;
}

/** C1: a dependency device without a usable config file. */
export interface DeviceHint {
  readonly device: string;
  readonly expected_file: string;
  readonly present_files: readonly string[];
}

/** One end of a missing link. */
export interface LinkEndHint {
  readonly device: string;
  readonly interface: string;
  readonly config_file: string | null;
  readonly interface_configured: boolean | null;
}

/** C2: a dependency link missing from `layer3Edges`. */
export interface LinkHint {
  readonly a: LinkEndHint;
  readonly b: LinkEndHint;
}

/** A config block named by a line hint. `name` is untrusted: plain text only. */
export interface HintBlock {
  readonly kind: ConfigBlockKind;
  readonly name: string;
  readonly name_cut: boolean;
  readonly start: number;
  readonly end: number;
}

/** C3: the line a related warning names. `text` is untrusted: plain text only. */
export interface LineHint {
  readonly snapshot: Snapshot;
  readonly file: string;
  readonly line: number | null;
  readonly status: HintLineStatus;
  readonly text: string | null;
  readonly text_cut: boolean;
  readonly block: HintBlock | null;
  readonly previous: HintBlock | null;
}

/** C3: a dependency block that is undefined or not found. */
export interface BlockHint {
  readonly device: string;
  readonly block: string;
  readonly problem: BlockProblem;
}

/** What input to supply for a `changetwin` UNKNOWN (ADR 0012 upgrade 3). Advice only. */
export interface FixHint {
  readonly check: GateCheck;
  readonly summary: string;
  readonly devices: readonly DeviceHint[];
  readonly insufficient_info: boolean;
  readonly links: readonly LinkHint[];
  readonly lines: readonly LineHint[];
  readonly blocks: readonly BlockHint[];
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
  readonly root_cause?: RootCause | null;
  readonly dependency_coverage?: DependencyCoverage | null;
  readonly fix_hint?: FixHint | null;
  readonly root_cause_not_built?: string | null;
}

/** The rollback verdict for one rule (ADR 0013 item 4). */
export interface RollbackRule {
  readonly rule: RuleId;
  readonly verdict: Verdict;
  readonly reason: string;
}

/** The rollback check: same rules and gate, snapshots swapped. */
export interface Rollback {
  readonly status: RollbackStatus;
  readonly rules: readonly RollbackRule[];
}

/** One changed flow beyond the rule checks (ADR 0007). */
export interface ImpactFlow {
  readonly flow: Flow;
  readonly src_zone: string | null;
  readonly dst_zone: string | null;
  readonly direction: ImpactDirection;
  readonly old_dispositions: readonly Disposition[];
  readonly new_dispositions: readonly Disposition[];
  readonly covered_by: RuleId | null;
}

/** Changed flows counted by source zone, destination zone and direction. */
export interface ImpactGroup {
  readonly src_zone: string | null;
  readonly dst_zone: string | null;
  readonly direction: ImpactDirection;
  readonly count: number;
}

/** Changed flows beyond R1 to R6: evidence only, never a verdict (ADR 0007). */
export interface UnintendedImpact {
  readonly status: ImpactStatus;
  readonly status_reason: string | null;
  readonly flows_found: number;
  readonly flows: readonly ImpactFlow[];
  readonly groups: readonly ImpactGroup[];
}

/** One advisory ACL lint finding (ADR 0013 item 9). `text` is untrusted. */
export interface LintFinding {
  readonly code: LintCode;
  readonly device: string;
  readonly file: string;
  readonly block: string;
  readonly line: number;
  readonly text: string;
  readonly message: string;
  readonly batfish_confirmed: boolean | null;
}

/** An intermediate state that breaks a rule (ADR 0013 item 7). */
export interface UnsafeState {
  readonly applied: readonly string[];
  readonly rule: RuleId;
  readonly verdict: Verdict;
  readonly reason: string;
}

/** The safe rollout order check. Only `safe_order_found` may be shown as safe. */
export interface Rollout {
  readonly status: RolloutStatus;
  readonly status_reason: string | null;
  readonly devices_changed: readonly string[];
  readonly user_order: readonly string[] | null;
  readonly exhaustive: boolean;
  readonly safe_order: readonly string[] | null;
  readonly states_checked: number;
  readonly snapshot_cap: number;
  readonly unsafe_states_found: number;
  readonly unsafe_states: readonly UnsafeState[];
}

/** A line or block the ACL lint could not read (issue #81). `text` is untrusted. */
export interface LintNotUnderstood {
  readonly file: string;
  readonly block: string | null;
  readonly line: number | null;
  readonly text: string | null;
  readonly reason: string;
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
  readonly rollback?: Rollback | null;
  readonly unintended_impact?: UnintendedImpact | null;
  readonly lint?: readonly LintFinding[] | null;
  readonly rollout?: Rollout | null;
  readonly lint_incomplete?: readonly LintNotUnderstood[] | null;
  readonly git_commit: string;
  readonly created_at: string;
}

const COUNT_MAX = 10_000_000;
const ONE_LINE = String.raw`^[^\x00-\x1f\x7f]+$`;
const ONE_LINE_TAB = String.raw`^[^\x00-\x08\x0a-\x1f\x7f]+$`;
const DEVICE = "^[a-z0-9][a-z0-9-]{0,62}$";
const INTERFACE =
  "^(GigabitEthernet|FastEthernet|TenGigabitEthernet|Ethernet|Loopback|Serial|Tunnel|Vlan|Port-channel)[0-9]+(/[0-9]+){0,2}(\\.[0-9]+)?$";

const ZONE = "^[a-z][a-z0-9_]{0,31}$";
const CONFIG_FILE = String.raw`^configs/[A-Za-z0-9][A-Za-z0-9_-]{0,63}\.(cfg|txt)$`;
const lineNumber = integer(1, COUNT_MAX);
const coverageCount = integer(0, COUNT_MAX);
const configText = string({ pattern: ONE_LINE_TAB, maxLength: 1000 });
const blockName = string({ pattern: ONE_LINE_TAB, maxLength: 300 });
const reasonText = string({ pattern: ONE_LINE, maxLength: 500 });
const deviceName = string({ pattern: DEVICE });
const interfaceName = string({ pattern: INTERFACE, maxLength: 64 });
const configFile = string({ pattern: CONFIG_FILE });
const zoneOrNull = nullable(string({ pattern: ZONE }));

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

const flowReader = objectOf<Flow>("Flow", {
  src_ip: string({ format: "ipv4" }),
  dst_ip: string({ format: "ipv4" }),
  protocol: string({ pattern: "^[A-Z][A-Z0-9_]{0,31}$" }),
  dst_port: nullable(integer(0, 65535)),
  start_location: string({ pattern: ONE_LINE, maxLength: 200 }),
});

const traceHopReader = objectOf<TraceHop>("TraceHop", {
  device: deviceName,
  in_interface: nullable(interfaceName),
  out_interface: nullable(interfaceName),
  action: string({ pattern: "^[A-Z][A-Z_]{0,63}$" }),
  filter: nullable(string({ pattern: "^[!-~]{1,128}$" })),
});

const responsibleLineReader = objectOf<ResponsibleLine>("ResponsibleLine", {
  kind: enumOf("ResponsibleKind", RESPONSIBLE_KINDS),
  change: enumOf("LineChange", LINE_CHANGES),
  device: deviceName,
  file: configFile,
  block: blockName,
  old_line: nullable(lineNumber),
  new_line: nullable(lineNumber),
  text: configText,
});

const fixSuggestionReader = objectOf<FixSuggestion>("FixSuggestion", {
  action: enumOf("FixAction", FIX_ACTIONS),
  device: deviceName,
  file: configFile,
  block: blockName,
  lines: arrayOf(configText, { minItems: 1, maxItems: 64 }),
  status: enumOf("FixStatus", FIX_STATUSES),
  status_reason: nullable(reasonText),
});

const rootCauseReader = objectOf<RootCause>("RootCause", {
  flow: flowReader,
  old_path: arrayOf(traceHopReader, { minItems: 1, maxItems: 64 }),
  new_path: arrayOf(traceHopReader, { minItems: 1, maxItems: 64 }),
  old_disposition: enumOf("Disposition", DISPOSITIONS),
  new_disposition: enumOf("Disposition", DISPOSITIONS),
  responsible: nullable(responsibleLineReader),
  not_found_reason: nullable(reasonText),
  fix: nullable(fixSuggestionReader),
});

const dependencyCoverageReader = objectOf<DependencyCoverage>("DependencyCoverage", {
  devices: objectOf<DeviceCoverage>("DeviceCoverage", {
    ok: coverageCount,
    total: coverageCount,
    missing: arrayOf(deviceName, { maxItems: 64 }),
  }),
  links: objectOf<LinkCoverage>("LinkCoverage", {
    ok: coverageCount,
    total: coverageCount,
    missing: arrayOf(linkReader, { maxItems: 256 }),
  }),
  blocks: objectOf<BlockCoverage>("BlockCoverage", {
    ok: coverageCount,
    total: coverageCount,
    not_understood: arrayOf(
      objectOf<BlockRef>("BlockRef", { device: deviceName, block: blockName }),
      { maxItems: 1000 },
    ),
  }),
  ratio: number(0, 1),
});

const rollbackReader = objectOf<Rollback>("Rollback", {
  status: enumOf("RollbackStatus", ROLLBACK_STATUSES),
  rules: arrayOf(
    objectOf<RollbackRule>("RollbackRule", {
      rule: enumOf("RuleId", RULE_IDS),
      verdict: enumOf("Verdict", VERDICTS),
      reason: reasonText,
    }),
    { minItems: 6, maxItems: 6 },
  ),
});

const impactFlowReader = objectOf<ImpactFlow>("ImpactFlow", {
  flow: flowReader,
  src_zone: zoneOrNull,
  dst_zone: zoneOrNull,
  direction: enumOf("ImpactDirection", IMPACT_DIRECTIONS),
  old_dispositions: arrayOf(enumOf("Disposition", DISPOSITIONS), { minItems: 1, maxItems: 10 }),
  new_dispositions: arrayOf(enumOf("Disposition", DISPOSITIONS), { minItems: 1, maxItems: 10 }),
  covered_by: nullable(enumOf("RuleId", RULE_IDS)),
});

const impactGroupReader = objectOf<ImpactGroup>("ImpactGroup", {
  src_zone: zoneOrNull,
  dst_zone: zoneOrNull,
  direction: enumOf("ImpactDirection", IMPACT_DIRECTIONS),
  count: integer(1, COUNT_MAX),
});

const unintendedImpactReader = objectOf<UnintendedImpact>("UnintendedImpact", {
  status: enumOf("ImpactStatus", IMPACT_STATUSES),
  status_reason: nullable(reasonText),
  flows_found: integer(0, COUNT_MAX),
  flows: arrayOf(impactFlowReader, { maxItems: 50 }),
  groups: arrayOf(impactGroupReader, { maxItems: 10_000 }),
});

const lintFindingReader = objectOf<LintFinding>("LintFinding", {
  code: enumOf("LintCode", LINT_CODES),
  device: deviceName,
  file: configFile,
  block: blockName,
  line: lineNumber,
  text: configText,
  message: reasonText,
  batfish_confirmed: nullable(boolean),
});

const HINT_TEXT = String.raw`^[^\x00-\x08\x0a-\x1f\x7f]*$`;
const hintText = string({ pattern: HINT_TEXT, maxLength: 1000 });
const deviceList = arrayOf(deviceName, { maxItems: 64 });

const linkEndHintReader = objectOf<LinkEndHint>("LinkEndHint", {
  device: deviceName,
  interface: interfaceName,
  config_file: nullable(configFile),
  interface_configured: nullable(boolean),
});

const hintBlockReader = objectOf<HintBlock>("HintBlock", {
  kind: enumOf("ConfigBlockKind", CONFIG_BLOCK_KINDS),
  name: hintText,
  name_cut: boolean,
  start: lineNumber,
  end: lineNumber,
});

const fixHintReader = objectOf<FixHint>("FixHint", {
  check: enumOf("GateCheck", GATE_CHECKS),
  summary: reasonText,
  devices: arrayOf(
    objectOf<DeviceHint>("DeviceHint", {
      device: deviceName,
      expected_file: configFile,
      present_files: arrayOf(configFile, { maxItems: 2 }),
    }),
    { maxItems: 64 },
  ),
  insufficient_info: boolean,
  links: arrayOf(objectOf<LinkHint>("LinkHint", { a: linkEndHintReader, b: linkEndHintReader }), {
    maxItems: 256,
  }),
  lines: arrayOf(
    objectOf<LineHint>("LineHint", {
      snapshot: enumOf("Snapshot", SNAPSHOTS),
      file: configFile,
      line: nullable(lineNumber),
      status: enumOf("HintLineStatus", HINT_LINE_STATUSES),
      text: nullable(hintText),
      text_cut: boolean,
      block: nullable(hintBlockReader),
      previous: nullable(hintBlockReader),
    }),
    { maxItems: 1000 },
  ),
  blocks: arrayOf(
    objectOf<BlockHint>("BlockHint", {
      device: deviceName,
      block: blockName,
      problem: enumOf("BlockProblem", BLOCK_PROBLEMS),
    }),
    { maxItems: 1000 },
  ),
});

const rolloutReader = objectOf<Rollout>("Rollout", {
  status: enumOf("RolloutStatus", ROLLOUT_STATUSES),
  status_reason: nullable(reasonText),
  devices_changed: deviceList,
  user_order: nullable(deviceList),
  exhaustive: boolean,
  safe_order: nullable(deviceList),
  states_checked: integer(0, COUNT_MAX),
  snapshot_cap: integer(1, 10_000),
  unsafe_states_found: integer(0, COUNT_MAX),
  unsafe_states: arrayOf(
    objectOf<UnsafeState>("UnsafeState", {
      applied: arrayOf(deviceName, { minItems: 1, maxItems: 64 }),
      rule: enumOf("RuleId", RULE_IDS),
      verdict: enumOf("Verdict", VERDICTS),
      reason: reasonText,
    }),
    { maxItems: 64 },
  ),
});

const lintNotUnderstoodReader = objectOf<LintNotUnderstood>("LintNotUnderstood", {
  file: configFile,
  block: nullable(blockName),
  line: nullable(lineNumber),
  text: nullable(configText),
  reason: reasonText,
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
  root_cause: optional(nullable(rootCauseReader)),
  dependency_coverage: optional(nullable(dependencyCoverageReader)),
  fix_hint: optional(nullable(fixHintReader)),
  root_cause_not_built: optional(nullable(reasonText)),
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
  rollback: optional(nullable(rollbackReader)),
  unintended_impact: optional(nullable(unintendedImpactReader)),
  lint: optional(nullable(arrayOf(lintFindingReader, { maxItems: 1000 }))),
  rollout: optional(nullable(rolloutReader)),
  lint_incomplete: optional(nullable(arrayOf(lintNotUnderstoodReader, { maxItems: 1000 }))),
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
