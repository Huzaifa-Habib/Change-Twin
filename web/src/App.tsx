import { fetchResultJson } from "./report/loadExample";
import { ReportLoader } from "./report/ReportLoader";

/**
 * The ChangeTwin web app. Phase 1 shows a report-page mock-up for the bundled example result; the
 * full app (choose a case, upload configs, run the check) arrives in Phase 2 and Phase 3.
 */
export function App({ load = fetchResultJson }: { readonly load?: () => Promise<unknown> }) {
  return (
    <main>
      <h1>ChangeTwin</h1>
      <p className="notice">
        Report page mock-up (Phase 1). It shows the example file{" "}
        <code>docs/schemas/examples/result.json</code>, which illustrates the result format and is
        not the output of a real run. The full web app arrives in Phase 2.
      </p>
      <ReportLoader load={load} />
    </main>
  );
}
