import { useCallback, useEffect, useId, useState } from "react";

import type { ApiClient, ResultList } from "./api/client";
import { describeLoadFailure, ReportLoader } from "./report/ReportLoader";

type ListState =
  | { readonly status: "loading" }
  | { readonly status: "ready"; readonly list: ResultList }
  | { readonly status: "error"; readonly message: string };

async function listState(api: ApiClient): Promise<ListState> {
  try {
    return { status: "ready", list: await api.listResults() };
  } catch (error: unknown) {
    return { status: "error", message: describeLoadFailure(error) };
  }
}

interface ResultBrowserProps {
  readonly api: ApiClient;
}

/**
 * Load the list of stored results from the API, let the user choose a case, and show its report.
 * Each step has a loading notice and an error state with "Try again".
 */
export function ResultBrowser({ api }: ResultBrowserProps) {
  const [state, setState] = useState<ListState>({ status: "loading" });
  const [attempt, setAttempt] = useState(0);
  const [chosen, setChosen] = useState<string | null>(null);
  const selectId = useId();

  useEffect(() => {
    let active = true;
    void listState(api).then((next) => {
      if (active) setState(next);
    });
    return () => {
      active = false;
    };
  }, [api, attempt]);

  const retry = useCallback(() => {
    setState({ status: "loading" });
    setAttempt((count) => count + 1);
  }, []);

  const caseId =
    state.status === "ready"
      ? chosen !== null && state.list.case_ids.includes(chosen)
        ? chosen
        : (state.list.case_ids[0] ?? null)
      : null;

  const load = useCallback(
    () => (caseId === null ? Promise.resolve(null) : api.loadResult(caseId)),
    [api, caseId],
  );

  if (state.status === "loading") {
    return (
      <p role="status" className="muted">
        Loading the list of results...
      </p>
    );
  }
  if (state.status === "error") {
    return (
      <div role="alert" className="load-error">
        <h2>The list of results cannot be shown</h2>
        <p>{state.message}</p>
        <button type="button" onClick={retry}>
          Try again
        </button>
      </div>
    );
  }
  if (caseId === null) {
    return (
      <p role="status" className="muted">
        No stored results yet. Results appear here after a check has run.
      </p>
    );
  }
  return (
    <>
      {state.list.mock_data && (
        <p className="notice">
          Mock data (Phase 2): the API serves the example file{" "}
          <code>docs/schemas/examples/result.json</code>, which illustrates the result format and is
          not the output of a real run.
        </p>
      )}
      <p>
        <label htmlFor={selectId}>Case</label>{" "}
        <select
          id={selectId}
          value={caseId}
          onChange={(event) => {
            setChosen(event.target.value);
          }}
        >
          {state.list.case_ids.map((id) => (
            <option key={id} value={id}>
              {id}
            </option>
          ))}
        </select>
      </p>
      <ReportLoader key={caseId} load={load} />
    </>
  );
}
