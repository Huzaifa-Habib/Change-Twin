# Golden file changes

Every change to `tests/golden/` is listed here with its date and reason. Lines are added only by
`nox -s update-golden -- --reason "<why>"`, and golden files change only with the user's approval.
The tool ends every new line with `(user approval: pending)`; it never records an approval. Once the user
has approved, a team member replaces that marker with who approved and the date, in the same pull request.

- 2026-12-13: First golden files (Phase 2 task 14): the 5 demo cases x 3 workflows, generated offline from the saved Phase 1 evidence by the task 13 pipeline; verdicts match the expected table confirmed by Huzaifa on 5 Dec 2026 (user approval: Huzaifa, team lead, 13 Dec 2026)
- 2026-12-21: Batfish pin moved to test-2026.12.20.3993 (PR #104); demo evidence regenerated in CI; only tool_versions.batfish_image changes (user approval: Huzaifa, team lead, 21 Dec 2026)
