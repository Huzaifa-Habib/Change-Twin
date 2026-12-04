import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import axe from "axe-core";
import { describe, expect, it } from "vitest";

import { AXE_TEST_TIMEOUT_MS } from "../test/axe";
import { Report } from "./Report";
import type { Result } from "./result";
import { exampleResult, FAIL_PATCH, hostileWarning, PASS_PATCH, withRule } from "./testFixtures";

/** The example with R1 a ranked FAIL and R2 a PASS; R3 to R6 stay UNKNOWN. */
function mixedResult(): Result {
  return withRule(withRule(exampleResult(), 0, FAIL_PATCH), 1, PASS_PATCH);
}

function ruleSection(rule: string): HTMLElement {
  const heading = screen.getByRole("heading", { level: 4, name: new RegExp(`^${rule}: `) });
  const section = heading.closest("section");
  if (section === null) throw new Error(`no section for ${rule}`);
  return section;
}

async function axeViolations(container: HTMLElement): Promise<string[]> {
  const results = await axe.run(container);
  return results.violations.map((violation) => violation.id);
}

describe("Report header", () => {
  it("shows case, workflow, change type, versions, commit and created_at", () => {
    render(<Report result={exampleResult()} />);
    expect(
      screen.getByRole("heading", { level: 2, name: "Report for case T1-INC-DEV-01" }),
    ).toBeInTheDocument();
    const header = screen.getByRole("banner");
    expect(header).toHaveTextContent("WorkflowChangeTwin (coverage gate on)");
    expect(header).toHaveTextContent("Change typeACL");
    expect(header).toHaveTextContent(
      "sha256:54cb0ed94fd9a3c1ca0985f73e5be479e955cee9b9f6a6799b66be3364fd8e5c",
    );
    expect(header).toHaveTextContent("pybatfish2026.9.17.3748");
    expect(header).toHaveTextContent("Code commita1b2c3d");
    const time = within(header).getByText("2027-04-12T10:20:00Z");
    expect(time.tagName).toBe("TIME");
    expect(time).toHaveAttribute("datetime", "2027-04-12T10:20:00Z");
  });

  it.each([
    ["batfish_only", "Batfish only (baseline B1)"],
    ["any_warning", "Any warning means UNKNOWN (baseline B2)"],
  ] as const)("labels the %s workflow", (workflow, label) => {
    render(<Report result={{ ...exampleResult(), workflow }} />);
    expect(screen.getByRole("banner")).toHaveTextContent(label);
  });
});

describe("Report verdicts", () => {
  it("shows UNKNOWN as text and as a named icon, with the reason and failed checks", () => {
    render(<Report result={exampleResult()} />);
    const r1 = ruleSection("R1");
    expect(within(r1).getByText("UNKNOWN")).toBeInTheDocument();
    expect(within(r1).getByRole("img", { name: "Unknown (question mark)" })).toBeInTheDocument();
    expect(r1).toHaveTextContent("Reason: C1: device file missing or unreadable (new): core");
    const checks = within(r1).getByRole("table", { name: "Coverage gate checks for R1" });
    expect(within(checks).getByRole("row", { name: "C1 Device check fail" })).toBeInTheDocument();
    expect(within(checks).getByRole("row", { name: "C2 Link check skipped" })).toBeInTheDocument();
    expect(
      within(checks).getByRole("row", { name: "C3 Warning check skipped" }),
    ).toBeInTheDocument();
    expect(r1).toHaveTextContent("Missing devicescore");
    expect(r1).toHaveTextContent("Batfish dispositionsDENIED_IN, INSUFFICIENT_INFO");
    expect(within(r1).queryByText(/^Priority:/)).not.toBeInTheDocument();
  });

  it("shows FAIL with its icon and priority, and PASS with its icon and no priority", () => {
    render(<Report result={mixedResult()} />);
    const r1 = ruleSection("R1");
    expect(within(r1).getByText("FAIL")).toBeInTheDocument();
    expect(within(r1).getByRole("img", { name: "Fail (cross)" })).toBeInTheDocument();
    expect(r1).toHaveTextContent("Priority: High");
    expect(r1).toHaveTextContent("Batfish: traffic got through (old / new)no / yes");
    expect(r1).toHaveTextContent("Changed flows / zones / trace hops4 / 1 / 3");

    const r2 = ruleSection("R2");
    expect(within(r2).getByText("PASS")).toBeInTheDocument();
    expect(within(r2).getByRole("img", { name: "Pass (tick)" })).toBeInTheDocument();
    expect(within(r2).queryByText(/Priority:/)).not.toBeInTheDocument();
    expect(within(r2).getByRole("row", { name: "C1 Device check pass" })).toBeInTheDocument();
  });

  it("says so when a FAIL has no priority", () => {
    render(<Report result={withRule(exampleResult(), 0, { ...FAIL_PATCH, priority: null })} />);
    expect(ruleSection("R1")).toHaveTextContent(
      "Priority: not ranked (the ranking model gave no priority)",
    );
  });

  it("counts verdicts in the summary, in text", () => {
    render(<Report result={mixedResult()} />);
    const summary = screen.getByRole("heading", { name: "Summary" }).closest("section");
    if (summary === null) throw new Error("no summary");
    expect(summary).toHaveTextContent("PASS: 1 of 6 rules");
    expect(summary).toHaveTextContent("FAIL: 1 of 6 rules");
    expect(summary).toHaveTextContent("UNKNOWN: 4 of 6 rules");
  });

  it("lists missing links in words", () => {
    render(
      <Report
        result={withRule(exampleResult(), 0, {
          checks: { C1: "pass", C2: "fail", C3: "skipped" },
          missing_devices: [],
          missing_links: [
            { a: "core", a_if: "GigabitEthernet0/2", b: "dc", b_if: "GigabitEthernet0/0" },
          ],
        })}
      />,
    );
    expect(ruleSection("R1")).toHaveTextContent(
      "Missing linkscore GigabitEthernet0/2 to dc GigabitEthernet0/0",
    );
  });
});

describe("Report warnings are untrusted text", () => {
  const SCRIPT = "<script>alert(1)</script>";
  const IMG = '<img src=x onerror="alert(1)">';

  function hostileResult(): Result {
    return withRule(exampleResult(), 0, {
      ...FAIL_PATCH,
      reason: `Reason with ${SCRIPT}`,
      related_warnings: [hostileWarning(SCRIPT, null)],
      unrelated_warnings: [hostileWarning(IMG, `ip access-list extended ${IMG}`)],
    });
  }

  it("renders HTML-looking text literally and creates no element from it", () => {
    const { container } = render(<Report result={hostileResult()} />);
    expect(screen.getByText(SCRIPT)).toBeInTheDocument();
    expect(screen.getByText(IMG)).toBeInTheDocument();
    expect(screen.getByText(`Block: ip access-list extended ${IMG}`)).toBeInTheDocument();
    expect(ruleSection("R1")).toHaveTextContent(`Reason: Reason with ${SCRIPT}`);
    expect(container.querySelector("script")).toBeNull();
    expect(container.querySelector("img")).toBeNull();
    expect(container.querySelector("[onerror]")).toBeNull();
  });

  it("shows where each warning came from and its block", () => {
    render(<Report result={hostileResult()} />);
    const related = screen.getByRole("list", { name: "Related warnings (1)" });
    expect(related).toHaveTextContent("configs/edge.cfg, line 12 (new snapshot, device edge)");
    expect(related).toHaveTextContent("Block: not mapped to a block");
    expect(screen.getByRole("list", { name: "Unrelated warnings (1)" })).toBeInTheDocument();
  });

  it("handles a warning without a line or device", () => {
    render(
      <Report
        result={withRule(exampleResult(), 0, {
          checks: { C1: "pass", C2: "pass", C3: "fail" },
          missing_devices: [],
          related_warnings: [{ ...hostileWarning("x", null), line: null, device: null }],
        })}
      />,
    );
    expect(screen.getByRole("list", { name: "Related warnings (1)" })).toHaveTextContent(
      "configs/edge.cfg, line not given (new snapshot)",
    );
  });
});

describe("Report planned sections", () => {
  it("marks the future enhancements as planned, with their ADRs", () => {
    render(<Report result={exampleResult()} />);
    const planned = screen
      .getByRole("heading", { name: "Planned sections (ADR 0006/0007/0009)" })
      .closest("section");
    if (planned === null) throw new Error("no planned section");
    expect(planned).toHaveTextContent("Planned, not built.");
    expect(planned).toHaveTextContent("Root cause and verified fix (ADR 0006)");
    expect(planned).toHaveTextContent("Unintended impact (ADR 0007)");
    expect(planned).toHaveTextContent("Path view and explained ranking (ADR 0009)");
  });
});

describe("Report accessibility", () => {
  it("has no axe violations for the example", { timeout: AXE_TEST_TIMEOUT_MS }, async () => {
    const { container } = render(<Report result={exampleResult()} />);
    expect(await axeViolations(container)).toEqual([]);
  });

  it(
    "has no axe violations with PASS, FAIL and hostile warnings",
    { timeout: AXE_TEST_TIMEOUT_MS },
    async () => {
      const result = withRule(mixedResult(), 2, {
        related_warnings: [hostileWarning("<script>alert(1)</script>", null)],
        checks: { C1: "fail", C2: "skipped", C3: "fail" },
      });
      const { container } = render(<Report result={result} />);
      expect(await axeViolations(container)).toEqual([]);
    },
  );

  it("keeps a sensible keyboard order: the rule links R1 to R6, then nothing else", async () => {
    const user = userEvent.setup();
    render(<Report result={mixedResult()} />);
    const names: string[] = [];
    for (let step = 0; step < 6; step += 1) {
      await user.tab();
      const active = document.activeElement;
      expect(active?.tagName).toBe("A");
      names.push(active?.textContent ?? "");
    }
    expect(names).toEqual([
      "R1 Guest to Payroll: FAIL",
      "R2 Guest to Internet: PASS",
      "R3 Staff to DNS: UNKNOWN",
      "R4 Staff to Payroll: UNKNOWN",
      "R5 Printer to Staff: UNKNOWN",
      "R6 Management to routers: UNKNOWN",
    ]);
    await user.tab();
    expect(document.activeElement).toBe(document.body);
  });

  it("links each rule to its own section", () => {
    render(<Report result={exampleResult()} />);
    const nav = screen.getByRole("navigation", { name: "Rules in this report" });
    for (const link of within(nav).getAllByRole("link")) {
      const target = link.getAttribute("href")?.slice(1) ?? "";
      expect(document.getElementById(target)?.tagName).toBe("SECTION");
    }
  });
});
