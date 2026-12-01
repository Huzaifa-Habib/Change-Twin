# PR #3: ADRs 0000 to 0003 and the threat model

**Owner:** Huzaifa (M5, team lead) · **Agent:** `huzaifa-m5` · **Merged:** 2026-11-30 · **Phase / task:** Phase 0,
task 2
**Files:** `docs/adr/0000-template.md`, `docs/adr/0001-use-adrs.md`, `docs/adr/0002-uv-and-nox-tooling.md`,
`docs/adr/0003-local-only-threat-model.md`, `docs/threat_model.md` (all new), `docs/ai_usage.md`,
`docs/phases/PHASE-0.md`, `docs/progress.md`

Study pack for Prompt 8 (`PROMPTS.md`). Written by `huzaifa-m5` from the merged PR. Read it next to the files on
`main`, answer the questions without looking, then write your own row in `docs/learning/huzaifa.md`.

## (a) Summary

PR #3 is Phase 0 task 2. It started the decision record and the security design. ADR 0000 is the template
(Michael Nygard style: Title, Status, Date, Context, Decision, Consequences). ADR 0001 says every significant
decision gets an ADR. ADR 0002 fixes the tooling: uv with a committed `uv.lock`, nox as the only command runner,
Python pinned to 3.12, Node.js 26 LTS, and a minimal web app in Phase 0. ADR 0003 says ChangeTwin is a
local-only, single-user tool: the user is trusted, the input files are not. `docs/threat_model.md` turns that into
assets, a trust boundary, a list of untrusted inputs, an attacker model, what is out of scope, and one row per
security rule of `CLAUDE.md` (controls C01 to C43), each with the phase that builds it. When the PR merged, every
control had status "planned", because none was built yet.

## (b) Walkthrough

### `docs/adr/0000-template.md`

- **What it does:** the blank ADR with Status (Proposed, Accepted, Superseded by ADR NNNN, Deprecated), Date,
  Context, Decision ("We will ..."), Consequences, and a comment on how to use it.
- **Why:** one fixed shape makes ADRs quick to write and easy to compare. The rule "never rewrite an accepted
  ADR; supersede it" keeps the history honest.

### `docs/adr/0001-use-adrs.md`

- **What it does:** decides that significant decisions are ADRs in `docs/adr/NNNN-short-title.md`. "Significant"
  means a change to scope, a tool or version pin, a data format, a security control, the dataset or the
  evaluation, or anything costly to reverse. Any scope change needs an ADR and the user's approval first. ADRs
  go through normal reviewed PRs.
- **Why:** decisions made in chat or PR comments get lost; the panel and the report need the reasons.

### `docs/adr/0002-uv-and-nox-tooling.md`

- **What it does:** records the facts checked on 30 Nov 2026 (pybatfish `2026.9.17.3748` needs Python >= 3.10
  and lists 3.10 to 3.14; Node v26.13.1 is "Latest LTS"; the lead's machine before and after installation) and
  decides: uv for Python dependencies with a committed lock nobody edits by hand; nox for every check, the same
  sessions in CI; `requires-python = ">=3.12,<3.13"` plus `.python-version`; Node.js 26 LTS with a committed
  `package-lock.json`; a minimal `web/` app in Phase 0 so the `web` gate checks real code (D5).
- **Why 3.12:** a mature release in the middle of pybatfish's range, which gives the other libraries the most
  room to have wheels. Moving later needs a new ADR, a support check and a fresh lock.
- **What breaks without it:** different machines would install different versions and run different commands.

### `docs/adr/0003-local-only-threat-model.md`

- **What it does:** decides that every service listens on `127.0.0.1`, there are no accounts and no secrets,
  the user is trusted and the input files (configs, zips, YAML, JSON, path parameters) are not. The CLAUDE.md
  security rules are the required controls. Hosting on a server or the internet would need a new ADR and threat
  model. Another process on the same machine reaching `127.0.0.1` is an accepted residual risk.
- **Why:** the controls depend on who can reach the tool. A local single-user tool needs input validation and
  safe extraction, not authentication or TLS.

### `docs/threat_model.md`

- **Sections:** 1 system summary; 2 assets (correct verdicts first, "a wrong PASS is the worst outcome"; the
  user's files; repository evidence; `ml/model.joblib`; secrets inside configs; the supply chain); 3 trust
  boundary (diagram user, nginx, FastAPI, changetwin, Batfish; data is untrusted until validated at the first
  point ChangeTwin code touches it); 4 untrusted inputs with their risks (for example zip slip, zip bombs, unsafe
  YAML tags, path traversal, unpickling); 5 attacker model (someone who controls the content of a file the user
  opens, plus supply-chain risk); 6 out of scope; 7 controls C01 to C43; 8 how to keep it current.
- **The control table:** one row per CLAUDE.md security rule, with the threat it addresses, the phase that
  builds it, and a status. Examples: C02 `yaml.safe_load` only; C03 to C12 upload limits and zip slip (Phase 3);
  C13 and C14 path-parameter pattern and containment (Phase 2); C19 the model hash check (Phase 4); C35 never mask
  files given to Batfish; C41 Actions pinned to SHAs; C43 no stack traces in API errors.
- **Why:** each CLAUDE.md rule is tied to a threat and a phase, so nothing is forgotten and the panel can see why
  each control exists.
- **What breaks if removed:** controls would have no stated reason or schedule, and no place to record when they
  become real.
- **How it is tested:** not tested automatically. The task's check was that every CLAUDE.md security rule
  appears in the table with a phase; Hasan's review was still pending at merge (logged in `ai_usage.md`).
- **Later changes (other PRs):** C44 (PR #12), C01 and C02 status (PR #18), and C45 to C51 with a new input row
  (PR #24).

## (c) Panel questions

1. **What is an ADR and why do you use them?** An Architecture Decision Record: one short file per significant
   decision with its context, the decision and its consequences. It keeps the reasons where the panel, the
   report and new members can find them.
2. **When is a decision "significant"?** When it changes scope, a tool or version pin, a data format, a security
   control, the dataset or the evaluation, or would cost real work to reverse (ADR 0001).
3. **What is the main threat to ChangeTwin?** Untrusted input files: a hostile or malformed config, zip, YAML or
   JSON file that the user opens. Not network attackers, because services listen on `127.0.0.1` only.
4. **What is the worst outcome you protect against?** A wrong PASS, because it lets a risky change through. That
   is why correct verdicts are the first asset in the threat model.
5. **What does the trust boundary mean in practice?** The user and the repository code are trusted. Anything
   that arrives in a file or a request is untrusted until it is validated at the first point ChangeTwin code
   touches it: the API handlers, the upload extractor, and the CLI's file loaders.
6. **Why does every control have a phase?** So the plan shows when each control is built and tested, and the
   status column can change from "planned" to "implemented (PR, test)" only when that is true.

## (d) Trap questions

1. **If the tool is local, why validate input at all?** The user is trusted but the files are not: a config or
   zip shared by someone else can still try zip slip, a YAML tag that builds objects, or a huge file.
2. **Why not add authentication anyway, to be safe?** There are no accounts and no network exposure in scope.
   Authentication would add code and secrets to protect against an attacker the design excludes. If the tool
   were ever hosted, ADR 0003 says a new ADR and threat model come first.
3. **Can you edit ADR 0002 to move to Python 3.13?** No. An accepted ADR is never rewritten. A new ADR would
   supersede it, after checking that pybatfish and every dependency support 3.13 and re-locking.
4. **Why did the table say "planned" for controls that tools already enforce?** At merge time none was built.
   The rule is that a status changes only when the control and its test are merged. (Several Phase 0 controls are
   now in code but still show "planned"; updating them is listed as known work in `docs/study/huzaifa.md`.)

## (e) Say it in one minute

> PR 3 started our decision record and our security design. ADR 0000 is the template; ADR 0001 says every
> significant decision gets an ADR and accepted ADRs are never rewritten. ADR 0002 fixes the tools: uv with a
> committed lock, nox as the one command runner, Python 3.12 because pybatfish supports 3.10 to 3.14 and 3.12 is
> the mature middle, Node 26 LTS, and a minimal web app so the web gate tests something. ADR 0003 says ChangeTwin
> is a local, single-user tool on 127.0.0.1: the user is trusted, the input files are not. The threat model turns
> that into assets, with a wrong PASS as the worst outcome, a trust boundary, the untrusted inputs, the attacker,
> what is out of scope, and one control for each security rule in CLAUDE.md, C01 to C43, each with the phase that
> builds it.
