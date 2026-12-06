/**
 * Phase 2 result fields (ADRs 0006, 0007, 0012, 0013): root cause, dependency coverage, rollback,
 * unintended impact and lint. The FAIL example and the Phase 0 result are read from the repository,
 * so the page is tested on the same files the Python tests use. They are format examples only, not
 * Batfish output.
 */
import { describe, expect, it } from "vitest";

import { repoText } from "../test/repoFiles";
import { number, optional, string } from "./reader";
import { parseResult } from "./result";

type Doc = Record<string, unknown>;

function load(relative: string): Doc {
  return JSON.parse(repoText(relative)) as Doc;
}

const failExample = (): Doc => load("docs/schemas/examples/result-fail.json");
const unknownExample = (): Doc => load("docs/schemas/examples/result.json");
const phase0Result = (): Doc => load("tests/unit/data/phase-0-result.json");

function rule(doc: Doc, index: number): Doc {
  const rules = doc.rules as Doc[];
  const entry = rules[index];
  if (entry === undefined) throw new Error(`no rule ${String(index)}`);
  return entry;
}

function firstLint(doc: Doc): Doc {
  const finding = (doc.lint as Doc[])[0];
  if (finding === undefined) throw new Error("example has no lint finding");
  return finding;
}

function rootCause(doc: Doc): Doc {
  return rule(doc, 0).root_cause as Doc;
}

function problemOf(value: unknown): string {
  const outcome = parseResult(value);
  if (outcome.ok) throw new Error("expected the value to be rejected");
  return outcome.problem;
}

describe("Phase 2 result fields", () => {
  it("accept the FAIL example with every section", () => {
    const outcome = parseResult(failExample());
    expect(outcome.ok).toBe(true);
    if (!outcome.ok) return;
    const { result } = outcome;
    expect(result.rules[0]?.root_cause?.responsible?.new_line).toBe(37);
    expect(result.rules[0]?.root_cause?.fix?.status).toBe("verified");
    expect(result.rules[0]?.dependency_coverage?.ratio).toBe(1);
    expect(result.rollback?.status).toBe("restores_all");
    expect(result.unintended_impact?.flows).toHaveLength(2);
    expect(result.lint?.[0]?.code).toBe("DENY_WITHOUT_LOG");
  });

  it("accept the UNKNOWN example, whose impact list is incomplete", () => {
    const outcome = parseResult(unknownExample());
    expect(outcome.ok).toBe(true);
    if (outcome.ok) expect(outcome.result.unintended_impact?.status).toBe("incomplete_input");
  });

  it("accept a result from before Phase 2, which leaves every new field out", () => {
    const outcome = parseResult(phase0Result());
    expect(outcome.ok).toBe(true);
    if (!outcome.ok) return;
    expect("rollback" in outcome.result).toBe(false);
    expect("root_cause" in (outcome.result.rules[0] ?? {})).toBe(false);
  });

  it("accept null for every new field (the baseline workflows)", () => {
    const doc = failExample();
    doc.rollback = null;
    doc.unintended_impact = null;
    doc.lint = null;
    rule(doc, 0).root_cause = null;
    rule(doc, 0).dependency_coverage = null;
    expect(parseResult(doc).ok).toBe(true);
  });

  it.each([
    [
      "a bad source address",
      (doc: Doc) => ((rootCause(doc).flow as Doc).src_ip = "10.1.10.300"),
      "result.rules[0].root_cause.flow.src_ip: must be an IPv4 address",
    ],
    [
      "an address with a leading zero",
      (doc: Doc) => ((rootCause(doc).flow as Doc).dst_ip = "10.1.200.010"),
      "result.rules[0].root_cause.flow.dst_ip: must be an IPv4 address",
    ],
    [
      "an empty new path",
      (doc: Doc) => (rootCause(doc).new_path = []),
      "result.rules[0].root_cause.new_path: must have at least 1 items",
    ],
    [
      "an unknown fix action",
      (doc: Doc) => ((rootCause(doc).fix as Doc).action = "apply_now"),
      "result.rules[0].root_cause.fix.action: must be one of remove_line, restore_line, restore_route, move_line",
    ],
    [
      "a responsible line with HTML-like extra field",
      (doc: Doc) => ((rootCause(doc).responsible as Doc).html = "<script>"),
      'result.rules[0].root_cause.responsible: has an unexpected field "html"',
    ],
    [
      "a ratio above 1",
      (doc: Doc) => ((rule(doc, 0).dependency_coverage as Doc).ratio = 1.5),
      "result.rules[0].dependency_coverage.ratio: must be between 0 and 1",
    ],
    [
      "a ratio as text",
      (doc: Doc) => ((rule(doc, 0).dependency_coverage as Doc).ratio = "1"),
      "result.rules[0].dependency_coverage.ratio: must be a number",
    ],
    [
      "an unknown rollback status",
      (doc: Doc) => ((doc.rollback as Doc).status = "partial"),
      "result.rollback.status: must be one of restores_all, breaks_rules, unknown",
    ],
    [
      "five rollback rules",
      (doc: Doc) => ((doc.rollback as Doc).rules as unknown[]).pop(),
      "result.rollback.rules: must have at least 6 items",
    ],
    [
      "more than 50 impact flows",
      (doc: Doc) => {
        const impact = doc.unintended_impact as Doc;
        const flows = impact.flows as unknown[];
        impact.flows = Array.from({ length: 51 }, () => flows[0]);
      },
      "result.unintended_impact.flows: must have at most 50 items",
    ],
    [
      "an unknown lint code",
      (doc: Doc) => (firstLint(doc).code = "ANY_ANY"),
      "result.lint[0].code: must be one of PERMIT_IP_ANY_ANY, DENY_REMOVED_ABOVE_PERMIT, SHADOWED_LINE, SHADOWING_LINE, DENY_WITHOUT_LOG",
    ],
    [
      "lint text with a line break",
      (doc: Doc) => (firstLint(doc).text = "deny ip any any\n<b>x</b>"),
      "result.lint[0].text: has an invalid format",
    ],
  ])("reject %s", (_label, mutate, problem) => {
    const doc = failExample();
    mutate(doc);
    expect(problemOf(doc)).toBe(problem);
  });
});

describe("number and optional readers", () => {
  it("number rejects non-finite values and describes its bounds", () => {
    const reader = number(0, 1);
    expect(reader.description).toEqual({ type: "number", minimum: 0, maximum: 1 });
    expect(reader.read(0.625, "x")).toBe(0.625);
    expect(() => reader.read(Number.NaN, "x")).toThrow("x: must be a number");
    expect(() => reader.read(Number.POSITIVE_INFINITY, "x")).toThrow("x: must be a number");
    expect(() => reader.read(-0.1, "x")).toThrow("x: must be between 0 and 1");
  });

  it("optional still checks a present value", () => {
    const reader = optional(string({ pattern: "^a$" }));
    expect(reader.optional).toBe(true);
    expect(reader.description).toEqual({
      type: "optional",
      inner: { type: "string", pattern: "^a$" },
    });
    expect(reader.read("a", "x")).toBe("a");
    expect(() => reader.read("b", "x")).toThrow("x: has an invalid format");
  });
});
