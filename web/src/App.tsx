import { createApiClient, type ApiClient } from "./api/client";
import { ResultBrowser } from "./ResultBrowser";

const DEFAULT_API = createApiClient();

/**
 * The ChangeTwin web app. Phase 2 loads stored results through the read-only API (`api/`); the
 * upload and the run arrive in Phase 3.
 */
export function App({ api = DEFAULT_API }: { readonly api?: ApiClient }) {
  return (
    <main>
      <h1>ChangeTwin</h1>
      <ResultBrowser api={api} />
    </main>
  );
}
