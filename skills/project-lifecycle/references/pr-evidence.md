# PR evidence (`pr-evidence`)

A PR carries `before -> expected -> after` of the change, so a human can *see* what it did. The agent captures it while doing the work, the evidence is fingerprint-bound to its `evidence_sources` (stale means red), and the gate checks that it is there. This generalizes close-gate check 14 (`ui-mock-contract`), which covers the **expected** slot for the **UI** surface only. For UI, the approved-mock half stays in check 14 and is not restated here.

## The spine (one rule)

> A PR carries `before -> expected -> after`. The agent captures it during the work. Evidence is fingerprint-bound to the files it documents. The gate checks presence (and freshness).

Priority order: (1) before / expected / after present, `expected` pointing at the approved record; (2) a re-runnable recipe beats a frozen capture where the change admits it; (3) able-to-fail for executable / golden evidence only (never forced on screenshots or benchmarks, which would breed fake mutations); (4) fresh.

## Taxonomy: evidence form follows the kind of change

A change declares one or more **surfaces**. Each declared surface owes its own `before / expected / after` block. One PR, one concern is the norm: a multi-surface PR is nudged to split, and carries one block per surface only when genuinely unsplittable.

| surface | before | expected | after | capture method |
|---|---|---|---|---|
| `ui` | screenshot on the base commit | the approved mock (check 14 owns this slot) | screenshot on the PR branch, same state and size | browser automation against the running app |
| `behavior` | recording or terminal output of the old interaction | the acceptance test or stated interaction | recording or terminal output of the new one | `asciinema` + `agg`, `vhs`, or a screen recording |
| `debug` | repro steps (plus optional example data) where the bug reproduces | the stated correct outcome | the same steps, bug no longer reproduces | re-runnable repro command |
| `performance` | baseline numbers | the target | post-change numbers | statistical protocol: warm-up, sample count, variance reported |
| `data` | redacted sample or row counts before the migration | the intended shape | redacted sample or counts after, plus the up and down both run | migration dry-run on a copy |
| `api` | request -> response before | the contract (schema or doc) | request -> response after | recorded request/response pair |
| `refactor` | golden / characterization output before | identical output (no behavior change) | identical output after, able-to-fail proven | characterization test (behavior-lock carrier) |
| `security` | redacted vulnerability class only | the invariant that should hold | blocked-after (the class is now refused) | see Security below; never a working exploit |
| `infra` | state before bring-up | the intended healthy state | bring-up output and health check | run the bring-up and the health check |
| `docs` | rendered page or text before | the intended content | rendered page or text after, or doc-to-implementation parity | rendered diff |

Media rules: screenshot `before` is the base commit and `after` is the PR branch, same state and size. Terminal capture is `asciinema` + `agg` or `vhs`. Raw media stays OUT of main git history (PR attachment, external store, or LFS: an adopter policy).

## The evidence file

`docs/evidence/<phase>.md` is tracked text. A copyable example is `references/templates/evidence-file.md`.

Front-matter (a YAML fenced block at the very top):

| key | meaning |
|---|---|
| `phase` | the phase id |
| `surfaces` | list drawn from the ten names above |
| `evidence_sources` | repo-relative paths whose change must re-trigger capture (the freshness floor) |
| `run` | a string recorded at capture time (the command or session that produced it) |

Body: one `## <surface>` section per declared surface, each holding `### before`, `### expected`, `### after`. Each subsection holds a media link `[label](path-or-url)` and/or inline text proof. Every media link is followed by a `hash:` line (content hash of the media, so a swapped file is detectable).

The author may add surfaces and may never drop one the diff implies. Glob derivation of the obligation is an acknowledged-imperfect floor.

## Capture model

1. **Agent-captured (default).** The agent making the change captures with the access it already has (browser, running app, terminal): `before` on the base commit, `after` on the change. Evidence is not hand-pasted by the human and does not require CI.
2. **Auto-generated where a harness exists (v2, not built here).** Playwright `toHaveScreenshot` or `vhs` tapes regenerated against base and head.
3. **Freshness-bound.** The artifact is fingerprinted to `evidence_sources` at emit time; a later change to those files without re-capture is stale, which is red. The emitter writes the record and the gate only reads it (the gate stays inside its jq-only envelope).

## SKIP categories (the enum)

A phase that owes no evidence, or cannot give it, says so with `SKIP: pr-evidence -- <category>` in the branch journal. The category must be one of three; a free-text reason is not accepted.

- `security-embargo` — a fix whose details must not appear in tracked history. Work happens in a GitHub Repository Security Advisory with a private fork (status checks do not run there by design). The public PR carries only the redacted class and the blocked-after statement. Exploit detail never enters the artifact or git history.
- `hotfix` — an emergency revert or fix where capture-first would extend an outage. Evidence is owed afterwards; the revert/hotfix evidence path is v2.
- `no-observable-surface` — the change has none (for example a comment-only edit or an internal rename with no output change). Declaring this to dodge an obligation the diff implies is the residual hole below.

## Enforcement reach (honest)

The local close-gate runs every time in the agent flow and gives fast feedback, but it is **advisory and bypassable**: a git hook is not distributed with the clone and `--no-verify` skips it. Only a **server-side required status check** with branch protection that includes admins enforces "every PR". The reference for that is `.github/workflows/pr-evidence-required-check.yml`: it checks out full history and runs the recorder's check in CI against each `docs/evidence/<phase>.md` the PR touches, failing on any non-zero exit. A PR with no evidence file passes only if its journal diff (`docs/journal.d/`) adds a whole-line categorized `SKIP: pr-evidence -- <category>`; a `security-embargo` fix runs in a private advisory where checks do not run at all. Adopters opt in by making that Action a required check; the local gate alone does not give the guarantee. The phase-from-path derivation in the workflow is the part adopters customize. This repo runs the Action in its own CI too (its primary enforcement is still the local close-gate; the Action adds the run-string axis the local gate does not check); the PR that first adds the recorder has no base copy to pin and is passed as a bootstrap. Residual, stated plainly: a required check that runs PR-authored code can be weakened by that PR. The workflow pins the checker from the base ref, but it cannot pin itself, so adopters should also protect the workflow and `scripts/control/` with CODEOWNERS. In v1 any fresh evidence file in the PR satisfies the check, even one for an unrelated phase; deriving the obligation per changed surface is v2.

## Honest boundary

This check proves PRESENCE and freshness, never truth. The close-gate is bash/jq with no browser: it cannot verify that a screenshot depicts the change, that a recording is of the right build, or that a benchmark number is honest. Trust is "the agent captured it honestly during the work". Freshness is by content, not semantics: it notices that a source file changed, not whether the change matters. Splitting a PR to dodge a surface, or declaring `no-observable-surface` falsely, is held back only by review. A server-side re-execution check is optional hardening, not part of v1.
