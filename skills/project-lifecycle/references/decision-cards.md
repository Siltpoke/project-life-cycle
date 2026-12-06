# Decision cards — spec/plan approval emission

Load this when the per-milestone cadence reaches a **sign-off checkpoint** (the
brainstorm step 1 spec sign-off, or the writing-plans step 4 plan sign-off). It
holds the one instruction that makes the cadence record that approval into the
evidence-spine card store, so the future control layer has a populated store to
read. The store itself lives in `scripts/spine/cards.py`; this file is only the
*when* and the *exact call*.

## When to emit — a cadence event, never a prose judgment

Emit exactly once at each of these two existing checkpoints, when the human has
signed off on the document:

1. **Brainstorm spec sign-off** (step 1) — after the user approves the per-phase
   design spec under `docs/superpowers/specs/`. Emit with `--kind spec`.
2. **Writing-plans plan sign-off** (step 4) — after the user approves the plan
   under `docs/superpowers/plans/`. Emit with `--kind plan`.

Emission fires on the checkpoint **event** — the sign-off at step 1 and step 4 —
never on an interpretation of fuzzy prose. Do not scan conversation text to
decide "was this an approval?"; the two checkpoints above are the only triggers.
If a checkpoint is skipped for a phase (e.g. a pure-refactor phase with no spec),
no card is emitted for that kind.

## The exact call

At each checkpoint, run:

```
python3 scripts/spine/cards.py approve <doc-handle> --kind spec|plan --root docs/spine/cards
```

- `--kind spec` at the brainstorm spec sign-off; `--kind plan` at the plan sign-off.
- **What is gate-backed vs discipline-only.** Close-gate check 17 enforces only the
  **spec** card (it derives the phase handle from the spec glob). The **plan** card is
  emitted by the same discipline but nothing reds if it is forgotten — so emitting it is
  cadence discipline, not a mechanism. Stated so the "emit at both" instruction above is
  not read as "both are enforced."
- `--root docs/spine/cards` is the store location (git-tracked, additive; no gate
  reads it as the journal tree).
- `<doc-handle>` is the **approved document's `YYYY-MM-DD-<slug>` filename stem** —
  the stable handle, without the `.md` extension and without any directory prefix.
  Example: for `docs/superpowers/specs/2026-11-22-phase-demo-card-store-design.md`
  the handle is `2026-11-22-phase-demo-card-store-design` (the stem must
  carry the `-phase-<id>-` segment, since the close-gate check derives the phase
  handle from that glob). A later re-approval of the
  same document reuses the same handle, so the CLI supersedes the prior card
  (tombstone over real data) rather than writing a duplicate.

Commit the written card files (under `docs/spine/cards/`) with the phase — they are
durable decision provenance, not scratch state.

## Provenance — what the card does and does not prove

Every emitted approval card carries a structured `provenance: "ai-recorded"` field.
That means **Claude recorded that the human approved this document** — it is NOT
proof that a human cryptographically signed off. A reader (or gate) must branch on
this field and must never treat an `ai-recorded` card as verified human consent.
Real human-signed provenance is a separate, deferred concern; until it exists, the
card is a record of the sign-off checkpoint, not evidence that consent was genuine.

## Requirement and proof cards — discipline only, report-only this slice

Two further emits ride on the same cadence events. Neither is gate-backed: nothing
reds if either is forgotten, so both are cadence discipline, exactly like the plan
card above.

- **Requirement card — at the SAME spec sign-off checkpoint** that emits the
  approval card (brainstorm step 1), also run:

  ```
  python3 scripts/spine/cards.py requirement <doc-handle> --root docs/spine/cards
  ```

- **Proof card — at the verify/close step**, after the test run has written
  real test-evidence, run:

  ```
  python3 scripts/control/proof_emit.py proof <doc-handle> --root docs/spine/cards
  ```

  The outcome is derived from the evidence file (`--evidence`, default
  `.claude/.last-test-run`); the emitter refuses (exit 2) when that evidence is
  absent or stale. It never takes a caller-asserted result. It also refuses
  (exit 2) when there is no live requirement card for the handle, so the
  requirement card emitted at spec sign-off must exist before the proof emit at
  verify/close.

`<doc-handle>` is the same `YYYY-MM-DD-<slug>` stem used for the approval card. The
same rules apply: emit on the checkpoint **event**, never on an interpretation of
prose; if the checkpoint is skipped, no card is emitted.

To see the verdict for a handle (report-only, always exits 0 on a normal run):

```
python3 scripts/control/proof_oracle.py docs/spine/cards <doc-handle>
```

### Per-AC proof (slice 2) — automatic when `ac-evidence.json` has oracle rows

Both commands above **auto-dispatch**: when `.claude/ac-evidence.json` (override with
`--ac-evidence`) carries `status: oracle` rows, the emitter and oracle switch from one
card per phase to **one requirement + one proof card per acceptance criterion**
(`REQ-<handle>-AC<k>-<n>` / `PRF-<handle>-AC<k>-<n>`); with no oracle rows (or no file)
they fall back to the per-phase cards above. There is no flag to pick a mode — the
`ac-evidence.json` rows are the only signal, read identically by both sides.

**The `run` field.** A `status: oracle` row MAY add `"run": "<command>"` — the machine
check for that AC. The emitter executes it (`shell=False`, a single command, **not** a
pipeline and **no shell operators** `&& || ; | > <` — any of these would mask the exit code,
the bare-`tee` lesson; a command containing one is refused as `fail`, so wrap a pipeline/chain in a
script and name the script), with a bounded timeout (timeout → `fail`). Relative paths in `run`
resolve against the directory the emitter is invoked from (the repo root, in cadence). It
derives the proof's `outcome` from the exit code (`0` → `pass`, else `fail`). The outcome
is **never** caller-asserted — the per-AC emitter has no outcome parameter, same guarantee
as the per-phase one. A `run` that is a read-only test invocation is the contract; a row
with no `run` yields no proof card and the oracle reports that AC `not-yet: no run command`.

**Staleness (report-only limit).** The outcome is fresh only when the card is written; the
oracle does not re-run. It does drive off the CURRENT `ac-evidence.json` rows, so a removed
`run` reads `not-yet` despite a stale passing card — but a `run` whose code later changed
can still read `proven`. Binding card freshness is a prerequisite of the later
gate-promotion slice, not done here.
