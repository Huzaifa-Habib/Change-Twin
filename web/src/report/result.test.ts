import { describe, expect, it } from "vitest";

import { InvalidResultError, isRecord } from "./reader";
import { parseResult, type Result } from "./result";
import { exampleResult, FAIL_PATCH, PASS_PATCH, withRule } from "./testFixtures";

/** A deep, mutable JSON copy of the example, for breaking one field at a time. */
function mutableExample(): Record<string, unknown> {
  return JSON.parse(JSON.stringify(exampleResult())) as Record<string, unknown>;
}

function firstRule(doc: Record<string, unknown>): Record<string, unknown> {
  const rules = doc.rules as Record<string, unknown>[];
  const rule = rules[0];
  if (rule === undefined) throw new Error("example has no rules");
  return rule;
}

function problemOf(value: unknown): string {
  const outcome = parseResult(value);
  if (outcome.ok) throw new Error("expected the value to be rejected");
  return outcome.problem;
}

describe("parseResult", () => {
  it("accepts the bundled example and returns it unchanged", () => {
    const result = exampleResult();
    expect(result.case_id).toBe("T1-INC-DEV-01");
    expect(result.rules.map((entry) => entry.rule)).toEqual(["R1", "R2", "R3", "R4", "R5", "R6"]);
    expect(parseResult(JSON.parse(JSON.stringify(result)))).toEqual({ ok: true, result });
  });

  it("accepts a PASS and a ranked FAIL", () => {
    const result: Result = withRule(withRule(exampleResult(), 0, FAIL_PATCH), 1, PASS_PATCH);
    expect(parseResult(result).ok).toBe(true);
  });

  it.each([
    ["not an object", null, "result: must be an object (Result)"],
    ["an array", [], "result: must be an object (Result)"],
    ["a string", "PASS", "result: must be an object (Result)"],
  ])("rejects %s at the top level", (_label, value, problem) => {
    expect(problemOf(value)).toBe(problem);
  });

  it("rejects a missing field and an unexpected field", () => {
    const missing = mutableExample();
    delete missing.git_commit;
    expect(problemOf(missing)).toBe('result: is missing the field "git_commit"');

    const extra = mutableExample();
    extra.html = "<b>x</b>";
    expect(problemOf(extra)).toBe('result: has an unexpected field "html"');
  });

  it("shortens a long unexpected field name in the message", () => {
    const extra = mutableExample();
    extra["x".repeat(500)] = 1;
    expect(problemOf(extra)).toBe(`result: has an unexpected field "${"x".repeat(40)}"`);
  });

  it("rejects an unknown verdict, workflow and disposition", () => {
    const verdict = mutableExample();
    firstRule(verdict).verdict = "MAYBE";
    expect(problemOf(verdict)).toBe("result.rules[0].verdict: must be one of PASS, FAIL, UNKNOWN");

    const workflow = mutableExample();
    workflow.workflow = "manual";
    expect(problemOf(workflow)).toMatch(/^result\.workflow: must be one of/);

    const disposition = mutableExample();
    (firstRule(disposition).batfish as Record<string, unknown>).dispositions = ["DROPPED"];
    expect(problemOf(disposition)).toMatch(/^result\.rules\[0\]\.batfish\.dispositions\[0\]/);
  });

  it("rejects wrong types", () => {
    const flag = mutableExample();
    firstRule(flag).protected = "yes";
    expect(problemOf(flag)).toBe("result.rules[0].protected: must be true or false");

    const count = mutableExample();
    (firstRule(count).batfish as Record<string, unknown>).diff_flows = 1.5;
    expect(problemOf(count)).toBe("result.rules[0].batfish.diff_flows: must be an integer");

    const list = mutableExample();
    firstRule(list).missing_devices = "core";
    expect(problemOf(list)).toBe("result.rules[0].missing_devices: must be a list");

    const text = mutableExample();
    firstRule(text).reason = 42;
    expect(problemOf(text)).toBe("result.rules[0].reason: must be a string");

    const notNullable = mutableExample();
    firstRule(notNullable).checks = null;
    expect(problemOf(notNullable)).toBe("result.rules[0].checks: must be an object (Checks)");
  });

  it("enforces patterns, lengths and bounds from the schema", () => {
    const commit = mutableExample();
    commit.git_commit = "NOT-HEX";
    expect(problemOf(commit)).toBe("result.git_commit: has an invalid format");

    const newline = mutableExample();
    firstRule(newline).reason = "line one\nline two";
    expect(problemOf(newline)).toBe("result.rules[0].reason: has an invalid format");

    const long = mutableExample();
    firstRule(long).name = "n".repeat(81);
    expect(problemOf(long)).toBe("result.rules[0].name: must be at most 80 characters");

    const priority = mutableExample();
    firstRule(priority).rule_priority = 4;
    expect(problemOf(priority)).toBe("result.rules[0].rule_priority: must be between 1 and 3");

    const few = mutableExample();
    few.rules = (few.rules as unknown[]).slice(0, 5);
    expect(problemOf(few)).toBe("result.rules: must have at least 6 items");

    const many = mutableExample();
    many.rules = [...(many.rules as unknown[]), firstRule(many)];
    expect(problemOf(many)).toBe("result.rules: must have at most 6 items");
  });

  it("counts maxLength in code points, as JSON Schema does", () => {
    const emoji = mutableExample();
    // 80 astral characters are 160 UTF-16 units but 80 code points: allowed.
    firstRule(emoji).name = "\u{1F600}".repeat(80);
    expect(parseResult(emoji).ok).toBe(true);
  });

  it("checks created_at is an RFC 3339 date-time", () => {
    const bad = mutableExample();
    bad.created_at = "12/04/2027";
    expect(problemOf(bad)).toBe("result.created_at: must be an RFC 3339 date-time");

    const impossible = mutableExample();
    impossible.created_at = "2027-13-45T10:20:00Z";
    expect(problemOf(impossible)).toBe("result.created_at: must be an RFC 3339 date-time");

    const offset = mutableExample();
    offset.created_at = "2027-04-12T10:20:00.123+05:00";
    expect(parseResult(offset).ok).toBe(true);
  });

  it("checks nested warnings, including nullable line and block", () => {
    const doc = mutableExample();
    firstRule(doc).related_warnings = [
      {
        snapshot: "new",
        file: "configs/core.cfg",
        line: null,
        text: "x",
        block: null,
        device: null,
      },
    ];
    expect(parseResult(doc).ok).toBe(true);

    firstRule(doc).related_warnings = [
      { snapshot: "new", file: "../etc/passwd", line: 1, text: "x", block: null, device: null },
    ];
    expect(problemOf(doc)).toBe("result.rules[0].related_warnings[0].file: has an invalid format");
  });

  it("requires the rules in order R1 to R6", () => {
    const doc = mutableExample();
    const rules = doc.rules as unknown[];
    doc.rules = [rules[1], rules[0], ...rules.slice(2)];
    expect(problemOf(doc)).toBe("result.rules[0].rule: rules must be R1 to R6 in order");
  });

  it("allows a priority only on a changetwin FAIL", () => {
    expect(problemOf(withRule(exampleResult(), 2, { priority: "Low" }))).toBe(
      "result.rules[2].priority: a priority is set only for a changetwin FAIL",
    );
    const baseline = { ...withRule(exampleResult(), 0, FAIL_PATCH), workflow: "batfish_only" };
    expect(problemOf(baseline)).toBe(
      "result.rules[0].priority: a priority is set only for a changetwin FAIL",
    );
  });

  it("does not hide errors other than invalid input", () => {
    const hostile = new Proxy(mutableExample(), {
      get() {
        throw new RangeError("boom");
      },
    });
    expect(() => parseResult(hostile)).toThrow(RangeError);
  });
});

describe("reader helpers", () => {
  it("isRecord accepts only plain objects", () => {
    expect(isRecord({})).toBe(true);
    expect(isRecord([])).toBe(false);
    expect(isRecord(null)).toBe(false);
    expect(isRecord("x")).toBe(false);
  });

  it("InvalidResultError has its own name", () => {
    expect(new InvalidResultError("x").name).toBe("InvalidResultError");
  });
});
