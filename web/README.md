# web (React + Vite + TypeScript)

**Purpose.** The local user interface: choose a case or upload configs, run the check, read the report.

**Status (Phase 1).** A report-page mock-up (Phase 1, task 8). The page loads the bundled example
`public/examples/result.json`, checks it at runtime, and renders it. Choosing a case, uploading configs and
running the check are Phase 2 and Phase 3 work. The example illustrates the format; it is not the output of a
real run.

## Report page (`src/report/`)

| File               | Public names                                                    | What it does                                                                                                             |
| ------------------ | --------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------ |
| `result.ts`        | `Result` and the other types, `resultReader`, `parseResult`     | The `result.json` format (ADR 0004) as TypeScript types, and the runtime check of untrusted JSON                         |
| `reader.ts`        | `string`, `integer`, `boolean`, `enumOf`, `arrayOf`, `objectOf` | Small readers that check one value each and describe what they accept                                                    |
| `loadExample.ts`   | `fetchResultJson`, `exampleUrl`, `LoadError`                    | Fetches the bundled example (same origin, size limit) and parses the JSON                                                |
| `ReportLoader.tsx` | `ReportLoader`, `describeLoadFailure`                           | Loading notice, error state (invalid JSON, wrong shape, HTTP error) with "Try again", or the report                      |
| `Report.tsx`       | `Report`                                                        | Header (case, workflow, versions, commit, created_at), summary, one section per rule, placeholder for ADR 0006/0007/0009 |
| `VerdictIcon.tsx`  | `VerdictIcon`, `VERDICT_ICON_NAMES`                             | Tick, cross or question mark with an accessible name; the verdict text is always shown next to it                        |
| `testFixtures.ts`  | (tests only)                                                    | PASS, FAIL and hostile-warning variants of the example, for rendering tests. Not Batfish output.                         |

Each rule section shows the verdict as text plus an icon whose shape differs per verdict (colour is never the
only signal), the reason, the C1 to C3 coverage-gate outcomes in a table, the missing devices and links, the
Batfish facts, the related and unrelated warnings as plain text, and the priority for a FAIL.

**Why the types are written by hand.** The types in `result.ts` mirror `docs/schemas/result.schema.json`.
We did not generate them with `json-schema-to-typescript`, because the page needs a runtime check anyway,
and a generated type file plus a separate validator would be two copies to keep in line. Instead:

- `objectOf<T>` takes exactly one reader per field of the interface `T` (a mapped type), so the compiler
  checks that the readers and the types agree;
- `result.schema.test.ts` compares every reader's description (fields, required, enums, patterns, lengths,
  bounds, nullability) with the exported JSON Schema, so a change in `changetwin/schema.py` fails the test
  until the web types are updated;
- no new dependency, and no `eval` or `new Function` (a JSON Schema compiler such as Ajv generates code at run
  time, which the planned CSP `default-src 'self'` blocks).

`parseResult` also checks two cross-field rules the page relies on (R1 to R6 in order; a priority only on a
`changetwin` FAIL). The other cross-field rules stay in the Pydantic models on the server.

`public/examples/result.json` is a byte-for-byte copy of `docs/schemas/examples/result.json`;
`loadExample.test.ts` fails if they differ. Prettier skips it (`.prettierignore`) so the copy stays exact.

Example:

```tsx
import { fetchResultJson } from "./report/loadExample";
import { ReportLoader } from "./report/ReportLoader";

<ReportLoader load={fetchResultJson} />;
```

## Tooling

| Tool                                   | Notes                                                                                            |
| -------------------------------------- | ------------------------------------------------------------------------------------------------ |
| Node.js 26                             | `engines.node >=26`, `.nvmrc` is `26`                                                            |
| TypeScript 6.0                         | `strict`, `noUncheckedIndexedAccess`, `exactOptionalPropertyTypes` (`tsconfig.json`)             |
| ESLint 9 (flat config)                 | typescript-eslint `strictTypeChecked` and `stylisticTypeChecked`, react-hooks, jsx-a11y `strict` |
| Prettier                               | `.prettierrc.json`; checked as part of `npm run lint`                                            |
| Vitest + React Testing Library + jsdom | `src/**/*.test.{ts,tsx}`; axe-core checks accessibility; user-event checks keyboard focus order  |

ESLint forbids `any` (`@typescript-eslint/no-explicit-any`) and raw HTML injection
(`dangerouslySetInnerHTML`, `innerHTML`/`outerHTML` assignment, `insertAdjacentHTML`). Config lines and
warnings are untrusted text and are rendered as plain text only.

ESLint stays on 9.x because `eslint-plugin-jsx-a11y` 6.10.2 (the latest release) does not support ESLint 10
yet. Move to ESLint 10 when it does.

## Scripts

| Script                 | What it does                                              |
| ---------------------- | --------------------------------------------------------- |
| `npm run lint`         | ESLint (zero warnings allowed), then `prettier --check .` |
| `npm run typecheck`    | `tsc --noEmit`                                            |
| `npm test`             | `vitest run`                                              |
| `npm run format:check` | `prettier --check .`                                      |
| `npm run format`       | `prettier --write .`                                      |
| `npm run build`        | type check, then `vite build` into `dist/`                |
| `npm run dev`          | dev server on `127.0.0.1:5173`                            |

`nox -s web` runs `npm ci`, `lint`, `typecheck` and `test`. CI runs the same session, then `npm run build`.

## Example

```sh
cd web
npm ci
npm run lint && npm run typecheck && npm test && npm run build
```
