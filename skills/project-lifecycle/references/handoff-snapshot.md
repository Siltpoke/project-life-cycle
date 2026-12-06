# Handoff-snapshot brief — the PLC-native mid-session continuity prompt

This is the discipline behind `commands/handoff.md`: write a **schema-enforced, MOMENT-tense**
mid-session continuity snapshot to `RESUME.md` (the moment half) and, *only when warranted*, a durable
**journal FACT** (the persistent half). It is the third "give the guts a button" command — the PLC-owned
button that replaces reaching for an external end-of-session tool, symmetric with
`/research` and `/review`.

**Delegation — this brief does not fork the journal schema.** The durable half reuses
`references/journal-schema.md`'s FACT schema verbatim; the moment half writes `RESUME.md`, whose shape is
consumed by the SessionStart:resume hook (`hooks/inject-resume.sh.template`). When this brief and
`journal-schema.md` disagree on the FACT shape, `journal-schema.md` wins — fix this brief to match, never
the reverse. This brief only **operationalizes** the write into a dispatchable prompt.

**Why a snapshot at all.** Capture the *invisible* knowledge — what `git` + a test run can't cheaply
recover. A clean session renders light (core fields only); a messy one renders full. The snapshot exists
so the next session (or the next you) resumes with **zero re-derivation**, instead of leaning on
end-of-session discipline.

---

## The snapshot schema

Eight fields, split **core (required)** vs **progressive (omit-if-empty)**. MOMENT-tense throughout.

### Core — required; **refuse to write** the snapshot if any cannot be truthfully filled

1. **Current task + phase** — "I am [X], in [phase]." The orientation anchor; disambiguates a bare
   branch name.
2. **Next concrete action** — the single most load-bearing field: the in-flight pointer. One concrete
   next step, not a plan.
3. **Staleness anchor** — `HEAD <sha> · <branch> · <ISO-timestamp>` captured at write-time. Lets a
   resuming session *trust* the snapshot rather than re-audit, and detect drift by diffing against the
   current HEAD.
   **The anchor is LOCAL-GIT-ONLY and makes no claim about CI health** — it answers "has the tree
   moved since I wrote this", never "does the default branch build". A snapshot whose anchor still
   matches HEAD is *not* evidence that anything is green. This is an explicit decline, stated
   rather than left to inference: an anchor either carries the CI fact **or** declines it, and
   silence is not an option, because a staleness field that quietly says nothing about CI is exactly
   how a welcome-back surface ends up implying everything is fine. The CI state on record is carried
   by `/catchup`, which reads `.claude/ci-status.json` and reports the comparison.

   **The decline's stated REASON changed, and the old one is quoted rather than dropped**,
   because a justification that silently evaporates leaves a decline nobody can re-examine. It used
   to read *"Declining is the choice because `/handoff` is prompt-only with no script"* — and a later change
   gave `/handoff` a deterministic step (`scripts/handoff_reconcile.py`, invoked through
   `scripts/plc-python.sh`), so that sentence is now **false**. The decline itself is unchanged and
   still correct, for the reason that was always the real one: the anchor answers a question about
   *this repository's own history*, and nothing it can read locally is evidence about a service
   somewhere else. Having a script does not change what a sha knows. What that step adds is the
   LOCAL half the anchor was always missing — whether the commit being stamped has already fallen
   behind the upstream.

### Progressive — render only when non-empty; an empty field is **omitted entirely**, never a literal "None" line

4. **State so far** — logically-done + *uncommitted* work, as a pointer not a transcript. `git` is the
   source of truth for the mechanical file list; this field carries only what git can't show (e.g. "the
   refactor is applied but the callers aren't migrated yet").
5. **Decisions + rationale** — *why* the current approach. If the session reasoned through no explicit
   decision, write **"no explicit decision recorded"** — never an invented post-hoc justification.
6. **What NOT to retry** — failed approaches + why they failed. The highest-value, lowest-coverage field.
   **Actively scan** for it: reverted edits, abandoned branches, "that didn't work" signals — do not
   merely summarize forward progress. Repeating a failed approach costs a whole edit→run→observe loop,
   not just thinking.
7. **Blockers / open questions.**
8. **Gotchas / context** — env quirks, flaky tests, non-obvious constraints.
9. **Behavior contracts** (conditional — rendered only when the branch has behavior-lock rows) —
   one line per active `.claude/behavior-lock.tsv` row, each **self-contained**:
   `BL-<id> <class> · <behavior, one line> · carrier <path::name> · baseline <recorded|not>`. The
   baseline state is read from `.claude/behavior-baseline.tsv` (a row has `recorded` when it carries both
   a `before` and an `after`). This field exists so a resuming session reconstructs *what is locked and
   whether it is verified* straight from `RESUME.md`, **without re-running `behavior-lock.sh`** — a field
   that merely said "see behavior-lock.tsv" would force the re-derivation the whole snapshot exists to
   avoid. Omit the whole section when the branch has no behavior-lock rows (progressive-prune, like every
   other field). It is a pointer to a durable registry, not a second copy of it: the registry stays the
   source of truth; this is the resume-time reconstruction aid.

### MOMENT-tense rule

Record the moment ("I just did X; next is Y"), **never** the state ("the system does X"). A STATE-tense
snapshot rots silently as work continues and becomes a lie. The moment + the staleness timestamp is
honest about being a point-in-time capture.

### Rendered shape (illustrative, not rigid)

```markdown
# RESUME — <date> · <milestone> (<phase status line>)

> snapshot: HEAD <sha> · <branch> · <ISO-ts>        ← staleness anchor (core 3)

## Now
I am <task>, in <phase>.                             ← core 1
**Next:** <next concrete action>                     ← core 2

## State so far        (progressive — omit the whole section if empty)
- <uncommitted / logically-done pointer>

## Decisions           (progressive)
- <decision> — <why>     |  "no explicit decision recorded"

## What NOT to retry     (progressive)
- <failed approach> — <why it failed>

## Blockers / Gotchas    (progressive — fields 7 + 8, co-rendered)
- <blocker or gotcha>

## Behavior contracts     (progressive — field 9; omit if no behavior-lock rows)
- BL-<id> <class> · <behavior> · carrier <path::name> · baseline <recorded|not>
```

### The anchor line — exact form

The `snapshot:` line is the one line in the snapshot that is **read back by code** (`/catchup`'s
`read_anchor`), so its form is a contract, not prose. Four rules — all measured against real
`RESUME.md` files where a hand-assembled line silently became "no anchor" and `/catchup` reported
SAVE-STATE as `unverified`:

1. **Paste it verbatim from the module.** Check 5 below runs `handoff_reconcile.py`, which
   **prints the `snapshot:` line itself**. Copy that line as-is. Do not hand-assemble it from the
   three field values — a hand-assembled line is where every deviation below comes from.
2. **The comparison rows go on their OWN lines, below the anchor** — never folded into it. The
   module prints them as separate lines already. A line such as
   `snapshot: HEAD <sha> · <branch> · <ts> · checkout unchanged · upstream unchanged` is the
   fold mistake: everything after the ts is a comparison row that belongs on its own line.
3. **The sha is bare** — `HEAD <sha>`, never `` HEAD `<sha>` ``. No backticks around it.
4. **The literal field label is `snapshot:`.** In the illustrative block above, `← staleness
   anchor (core 3)` is a margin annotation describing the line, **not** the field name — do not
   write `**Staleness anchor:** …`. The reader anchors on the `snapshot:` token; a relabeled line
   carries no such token and is read as "no handoff" (the reader tolerates a folded line and a
   backtick-wrapped sha, but it deliberately does NOT widen to a second label spelling — so this
   one is yours to get right here).

The snapshot **replaces** the prior one in `RESUME.md` — it does not append, so the hot file the
SessionStart hook loads stays a single small moment. (RESUME is the current moment; history lives in the
journal.) But the outgoing snapshot is **not discarded**: immediately before the overwrite it is
**archived in full** to the cold sibling `RESUME-archive.md` — see §"Archive-before-overwrite" below — so
the full session-by-session prose narrative accumulates where it costs no context. If `RESUME.md` does not
yet exist (first `/handoff` in a project), **create it** with the snapshot; there is nothing to archive.

## Generation-time self-validation

Enforcement lives **here, at the point the artifact is born** — not in a downstream close-gate grep. A
grep can only check that field headers are *present* (trivially true from any stale prior snapshot); it
cannot catch the two real failure modes (fabrication, staleness), and a green-but-blind gate launders
confidence. Run these five checks **before writing**:

1. **Core check** — are all 3 core fields truthfully fillable? If any is not → **refuse to write**;
   surface which core field is unresolvable. No partial-core snapshot.
2. **Fabrication guard** — for each progressive field, is the content *actually grounded in this
   session*? If a field would require inventing rationale → mark it absent ("no explicit decision
   recorded") rather than fabricate. **Fabrication is worse than empty.**
3. **Progressive prune** — drop every empty progressive field; never emit a "None" placeholder.
4. **Staleness stamp** — compute the anchor: `git rev-parse HEAD`, `git rev-parse --abbrev-ref HEAD`,
   and a timestamp. If not in a git repo / no HEAD resolvable → record `no-git` and still write core
   fields 1-2.
5. **Reconcile the stamp** — run the shared module and record what it says beside the anchor:

   ```bash
   bash "${CLAUDE_PLUGIN_ROOT}/scripts/plc-python.sh" "${CLAUDE_PLUGIN_ROOT}/scripts/handoff_reconcile.py"
   ```

   It prints the `snapshot:` line itself — the anchor is assembled by code rather than by
   concatenating three command outputs by hand — followed by one line per comparison. **An anchor
   that is ALREADY behind the upstream is recorded, not omitted**, which is the normal case on a
   phase branch. Exit **0** = every attempted comparison concluded · **4** = one could not,
   and its cause is on the line that failed · **2** = there was no HEAD to stamp, in which case
   check 4's `no-git` path owns the outcome. It makes **no network call**: the row about the real
   remote reads `not-attempted` by design, and `/catchup --refresh` is where that one is asked.
   The same module is what `/catchup` reads the anchor back with, so the writer and the reader
   cannot drift apart — a test pins the round trip.

## Archive-before-overwrite

Runs **after** the four self-validation checks pass and **immediately before** the `RESUME.md` overwrite —
this is the one step that keeps the overwrite from destroying history. It preserves the *outgoing*
snapshot in full, in a cold file the SessionStart hook never loads, so the hot `RESUME.md` stays a single
small moment while the full prose narrative accrues at zero context cost.

1. **Skip on first run.** If `RESUME.md` does not exist or is empty, there is nothing to archive — skip
   silently (no warning) and proceed to the overwrite.
2. **Read the outgoing snapshot** — the *current, pre-overwrite* full body of `RESUME.md` (its staleness
   stamp intact — that stamp is what makes each archived entry a legible "this was current at HEAD <sha> ·
   <ts>" timeline marker).
3. **Prepend it to `RESUME-archive.md`** (sibling of `RESUME.md`, wherever the project keeps `RESUME.md`;
   repo root in PLC's own layout) — **newest-first**, each archived snapshot separated from the next by a
   `---` horizontal rule. Create `RESUME-archive.md` if it does not yet exist.
4. **Verbatim — no distillation, no reformatting.** Archive the outgoing snapshot body as-is. It is
   already a compact schema snapshot (not long free prose), so entries are small and accrue slowly; there
   is no hot-cap on this file and no retention drain — it is cold, human-scroll-back storage the hook is
   blind to by design.
5. **THEN overwrite `RESUME.md`** with the new snapshot (per §"The snapshot schema").

**Commit / gitignored handling mirrors `RESUME.md` exactly** (see §"Commit behavior"): commit
`RESUME-archive.md` where tracked; where gitignored,
write it locally and **report the local-only reality — never a phantom "committed" claim.**

## The conditional journal FACT

The durable half. The FACT schema already exists (`references/journal-schema.md` §FACT —
`Date / Decision / Why / Backing / Rejected / Gotcha? / Source`), and `phase-done`'s grep requires
six of them (all but `Gotcha?`) in this phase's journal entry (resolved as `references/journal-schema.md` §"The FACT entry (track close)" describes). Append a FACT to `docs/journal.d/<date>-<branch-slug>.md`
**only when** the session produced a non-derivable decision or gotcha worth persisting. A zero-decision
session writes **no FACT** — skipping is the correct outcome, emit no warning. The same "fabrication worse
than empty" law applies: do not manufacture a FACT to look thorough.

**Mid-session field applicability (the one place the reuse bends — field *presence*, never a schema
fork).** `Source` (`<sha>:<path the working doc had BEFORE archival>`) and `Rejected` are **track-close
artifacts**: mid-session, before any archival, `Source` has no pre-archival path to point at. Mark them
**absent** on a mid-session FACT rather than fabricate one — the fabrication guard outranks a rote
"all-fields-required" reading. The other four (`Date / Decision / Why / Backing`) are always
truthfully fillable when a real decision occurred, so a mid-session FACT is a genuine journal entry,
not a gate-gaming stub — but `phase-done` greps for all six fields, so fill `Rejected` + `Source` at track close.

## Commit behavior

Write `RESUME.md` (+ the conditional FACT), then commit **where those paths are tracked**. In a repo where
`RESUME.md` is gitignored, the writes
are **local files**: report the local-only reality ("wrote RESUME.md locally; gitignored, not committed"),
**never a phantom "committed" claim**. Authored generically so downstream projects (tracked docs) get a
real `docs(handoff): snapshot` commit.

## Not this brief's job

- **NOT the phase-delivery handoff** — this is a mid-session *continuity* snapshot (`RESUME.md` + conditional FACT), not the retired standalone phase-delivery handoff doc / PR-body appendix (`references/handoff-template.md`). Same word, different artifact; do not conflate.
- **Modifying the SessionStart:resume hook** — this brief writes what the existing hook already reads;
  the hook is untouched.
- **Auto-firing** — `/handoff` is manual only; no context-pressure / phase-boundary trigger.
- **Replacing an external end-of-session command you may already use** — distinct artifact (in-repo, MOMENT-tense, schema-enforced); no
  migration, no deprecation of the external command.
- **Adding a close-gate grep for the RESUME snapshot** — enforcement is generation-time (above). The
  journal FACT half keeps its existing `phase-done` grep; the moment half is validated at generation.
- **Forking the FACT schema** — the durable half reuses `journal-schema.md`; that file wins on any
  disagreement.
