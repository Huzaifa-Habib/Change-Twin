# tests

| Folder | Content | Run with |
|---|---|---|
| `unit/` | fast tests with no services | `nox -s tests` |
| `integration/` | tests marked `integration` that need Batfish (Phase 0 task 7 onward) | `nox -s integration` |
| `golden/` | golden regression results (see its README) | `nox -s regression` |

Every new function gets tests. Parsers and the zip extractor also get Hypothesis property tests.
