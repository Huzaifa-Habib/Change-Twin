# web (React + Vite + TypeScript)

**Purpose.** The local user interface: choose a case or upload configs, run the check, read the report.

**Status (Phase 0).** A minimal app with one accessible page: the heading "ChangeTwin" and a note that the
app arrives in Phase 2 (decision D5). It exists so `nox -s web` and the CI `web` job test something real.
The report UI is Phase 2 and Phase 3 work.

## Tooling

| Tool                                   | Notes                                                                                            |
| -------------------------------------- | ------------------------------------------------------------------------------------------------ |
| Node.js 26                             | `engines.node >=26`, `.nvmrc` is `26`                                                            |
| TypeScript 6.0                         | `strict`, `noUncheckedIndexedAccess`, `exactOptionalPropertyTypes` (`tsconfig.json`)             |
| ESLint 9 (flat config)                 | typescript-eslint `strictTypeChecked` and `stylisticTypeChecked`, react-hooks, jsx-a11y `strict` |
| Prettier                               | `.prettierrc.json`; checked as part of `npm run lint`                                            |
| Vitest + React Testing Library + jsdom | `src/**/*.test.tsx`; axe-core checks accessibility                                               |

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
