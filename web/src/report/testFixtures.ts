/**
 * Test-only fixtures built from the bundled example result.
 *
 * The variants below (a PASS, a FAIL, warnings with HTML in them) are hand-made for rendering tests.
 * They are NOT Batfish output and must never be used as evidence or as a golden file.
 */
import example from "../../public/examples/result.json";
import { parseResult, type ConfigWarning, type Result, type RuleResult } from "./result";

/** The bundled example, checked by `parseResult`. */
export function exampleResult(): Result {
  const outcome = parseResult(example);
  if (!outcome.ok) throw new Error(`bundled example is invalid: ${outcome.problem}`);
  return outcome.result;
}

/** A copy of `result` whose rule at `index` has the fields in `patch`. */
export function withRule(result: Result, index: number, patch: Partial<RuleResult>): Result {
  return {
    ...result,
    rules: result.rules.map((entry, position) =>
      position === index ? { ...entry, ...patch } : entry,
    ),
  };
}

/** Patch for a coverage-gate PASS of a DENY rule (traffic blocked before and after). */
export const PASS_PATCH: Partial<RuleResult> = {
  verdict: "PASS",
  reason: "Test fixture: all checks passed and the traffic stays blocked.",
  checks: { C1: "pass", C2: "pass", C3: "pass" },
  missing_devices: [],
  batfish: {
    old_ok: false,
    new_ok: false,
    dispositions: ["DENIED_IN"],
    diff_flows: 0,
    diff_zones: 0,
    trace_hops: 2,
  },
  priority: null,
};

/** Patch for a confirmed FAIL of a DENY rule (traffic now gets through), ranked High. */
export const FAIL_PATCH: Partial<RuleResult> = {
  verdict: "FAIL",
  reason: "Test fixture: guest traffic now reaches payroll.",
  checks: { C1: "pass", C2: "pass", C3: "pass" },
  missing_devices: [],
  batfish: {
    old_ok: false,
    new_ok: true,
    dispositions: ["DELIVERED_TO_SUBNET"],
    diff_flows: 4,
    diff_zones: 1,
    trace_hops: 3,
  },
  priority: "High",
};

/** A warning whose text looks like HTML, to prove it is rendered as plain text. */
export function hostileWarning(text: string, block: string | null): ConfigWarning {
  return { snapshot: "new", file: "configs/edge.cfg", line: 12, text, block, device: "edge" };
}
