/**
 * The report page for one `result.json` (Phase 1 mock-up).
 *
 * Every string from the result (reasons, warning text, blocks, device names) is untrusted and is
 * rendered as a React text node only, which React escapes. Nothing here builds HTML.
 */
import type { CheckStatus, ConfigWarning, Link, Result, RuleResult, Verdict } from "./result";
import { VERDICTS } from "./result";
import { VerdictIcon } from "./VerdictIcon";

const WORKFLOW_LABELS: Readonly<Record<Result["workflow"], string>> = {
  changetwin: "ChangeTwin (coverage gate on)",
  batfish_only: "Batfish only (baseline B1)",
  any_warning: "Any warning means UNKNOWN (baseline B2)",
};

const CHECK_LABELS = {
  C1: "C1 Device check",
  C2: "C2 Link check",
  C3: "C3 Warning check",
} as const;

const CHECK_STATUS_TEXT: Readonly<Record<CheckStatus, string>> = {
  pass: "pass",
  fail: "fail",
  skipped: "skipped",
};

function verdictClass(verdict: Verdict): string {
  return `verdict verdict--${verdict.toLowerCase()}`;
}

function VerdictBadge({ verdict }: { readonly verdict: Verdict }) {
  return (
    <span className={verdictClass(verdict)}>
      <VerdictIcon verdict={verdict} />
      <span className="verdict-text">{verdict}</span>
    </span>
  );
}

function linkText(link: Link): string {
  return `${link.a} ${link.a_if} to ${link.b} ${link.b_if}`;
}

function WarningList({
  id,
  title,
  warnings,
}: {
  readonly id: string;
  readonly title: string;
  readonly warnings: readonly ConfigWarning[];
}) {
  return (
    <div className="warnings">
      <h5 id={id}>
        {title} ({warnings.length})
      </h5>
      {warnings.length === 0 ? (
        <p className="muted">None.</p>
      ) : (
        <ul aria-labelledby={id}>
          {warnings.map((warning, index) => (
            <li
              key={`${warning.snapshot}-${warning.file}-${String(warning.line)}-${String(index)}`}
            >
              <span className="warning-where">
                {warning.file}, line {warning.line === null ? "not given" : String(warning.line)} (
                {warning.snapshot} snapshot
                {warning.device === null ? "" : `, device ${warning.device}`})
              </span>
              <code className="config-text">{warning.text}</code>
              <span className="warning-block">
                Block: {warning.block ?? "not mapped to a block"}
              </span>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function RuleSection({ entry }: { readonly entry: RuleResult }) {
  const headingId = `rule-${entry.rule}-title`;
  return (
    <section className="rule" id={`rule-${entry.rule}`} aria-labelledby={headingId}>
      <h4 id={headingId}>
        {entry.rule}: {entry.name}
      </h4>
      <p className="rule-verdict">
        Verdict: <VerdictBadge verdict={entry.verdict} />
      </p>
      <p className="rule-reason">
        <span className="label">Reason:</span> {entry.reason}
      </p>
      {entry.verdict === "FAIL" && (
        <p className="rule-priority">
          <span className="label">Priority:</span>{" "}
          {entry.priority ?? "not ranked (the ranking model gave no priority)"}
        </p>
      )}
      <dl className="facts">
        <dt>Must be</dt>
        <dd>{entry.expect}</dd>
        <dt>Rule priority</dt>
        <dd>{entry.rule_priority} of 3</dd>
        <dt>Protected</dt>
        <dd>{entry.protected ? "yes" : "no"}</dd>
      </dl>

      <table className="checks">
        <caption>Coverage gate checks for {entry.rule}</caption>
        <thead>
          <tr>
            <th scope="col">Check</th>
            <th scope="col">Outcome</th>
          </tr>
        </thead>
        <tbody>
          {(["C1", "C2", "C3"] as const).map((check) => (
            <tr key={check}>
              <th scope="row">{CHECK_LABELS[check]}</th>
              <td className={`check check--${entry.checks[check]}`}>
                {CHECK_STATUS_TEXT[entry.checks[check]]}
              </td>
            </tr>
          ))}
        </tbody>
      </table>

      <dl className="facts">
        <dt>Missing devices</dt>
        <dd>{entry.missing_devices.length === 0 ? "none" : entry.missing_devices.join(", ")}</dd>
        <dt>Missing links</dt>
        <dd>
          {entry.missing_links.length === 0
            ? "none"
            : entry.missing_links.map((link) => linkText(link)).join("; ")}
        </dd>
        <dt>Batfish: traffic got through (old / new)</dt>
        <dd>
          {entry.batfish.old_ok ? "yes" : "no"} / {entry.batfish.new_ok ? "yes" : "no"}
        </dd>
        <dt>Batfish dispositions</dt>
        <dd>
          {entry.batfish.dispositions.length === 0 ? "none" : entry.batfish.dispositions.join(", ")}
        </dd>
        <dt>Changed flows / zones / trace hops</dt>
        <dd>
          {entry.batfish.diff_flows} / {entry.batfish.diff_zones} / {entry.batfish.trace_hops}
        </dd>
      </dl>

      <WarningList
        id={`rule-${entry.rule}-related`}
        title="Related warnings"
        warnings={entry.related_warnings}
      />
      <WarningList
        id={`rule-${entry.rule}-unrelated`}
        title="Unrelated warnings"
        warnings={entry.unrelated_warnings}
      />
    </section>
  );
}

/** The sections planned by ADRs 0006, 0007 and 0009. Nothing in them is built yet. */
function PlannedSections() {
  return (
    <section className="planned" aria-labelledby="planned-title">
      <h3 id="planned-title">Planned sections (ADR 0006/0007/0009)</h3>
      <p>
        <strong>Planned, not built.</strong> These parts of the report are placeholders. They show
        no data.
      </p>
      <ul>
        <li>
          <span className="label">Root cause and verified fix</span> (ADR 0006): for each FAIL, the
          failing flow, the config line responsible, and a fix suggestion checked by Batfish. Advice
          only, never applied.
        </li>
        <li>
          <span className="label">Unintended impact</span> (ADR 0007): flows changed by the change
          that no rule names, from a bounded differential reachability run.
        </li>
        <li>
          <span className="label">Path view and explained ranking</span> (ADR 0009): the failing
          path drawn on the topology with a text hop list, and the features behind each priority.
        </li>
      </ul>
    </section>
  );
}

interface ReportProps {
  readonly result: Result;
}

/** Render one checked `Result`: header, summary, one section per rule, planned sections. */
export function Report({ result }: ReportProps) {
  const counts = VERDICTS.map(
    (verdict) =>
      [verdict, result.rules.filter((entry) => entry.verdict === verdict).length] as const,
  );
  return (
    <article className="report" aria-labelledby="report-title">
      <header className="report-header">
        <h2 id="report-title">Report for case {result.case_id}</h2>
        <dl className="facts">
          <dt>Case</dt>
          <dd>{result.case_id}</dd>
          <dt>Workflow</dt>
          <dd>{WORKFLOW_LABELS[result.workflow]}</dd>
          <dt>Change type</dt>
          <dd>{result.change_type}</dd>
          <dt>Batfish image</dt>
          <dd>
            <code className="digest">{result.tool_versions.batfish_image}</code>
          </dd>
          <dt>pybatfish</dt>
          <dd>{result.tool_versions.pybatfish}</dd>
          <dt>Code commit</dt>
          <dd>
            <code>{result.git_commit}</code>
          </dd>
          <dt>Created at (UTC)</dt>
          <dd>
            <time dateTime={result.created_at}>{result.created_at}</time>
          </dd>
        </dl>
      </header>

      <section aria-labelledby="summary-title">
        <h3 id="summary-title">Summary</h3>
        <ul className="counts">
          {counts.map(([verdict, count]) => (
            <li key={verdict}>
              <VerdictBadge verdict={verdict} />: {count} of {result.rules.length} rules
            </li>
          ))}
        </ul>
        <nav aria-label="Rules in this report">
          <ul className="rule-links">
            {result.rules.map((entry) => (
              <li key={entry.rule}>
                <a href={`#rule-${entry.rule}`}>
                  {entry.rule} {entry.name}: {entry.verdict}
                </a>
              </li>
            ))}
          </ul>
        </nav>
      </section>

      <section aria-labelledby="rules-title">
        <h3 id="rules-title">Rules</h3>
        {result.rules.map((entry) => (
          <RuleSection key={entry.rule} entry={entry} />
        ))}
      </section>

      <PlannedSections />
    </article>
  );
}
