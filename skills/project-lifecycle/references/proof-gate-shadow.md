# Proof-gate shadow telemetry and the promotion contract

The per-AC enough-proof oracle is being promoted toward a blocking close-gate check. This phase
ships only the SHADOW stage: `scripts/invariants/proof-gate-shadow.sh`
reads a telemetry ledger and prints what the gate WOULD have done, and it always exits 0. It
never reds. The flip to fail-closed is a separate later phase that needs an explicit human
go-ahead, taken against the thresholds below, not against an anecdotal window ended when
convenient.

## The ledger

`.claude/proof-shadow.tsv` is append-only. The first line is the header
`# plc-proof-shadow` followed by the nine fields, tab-separated (the order is
`proof_shadow.Row._fields`):

| field | meaning |
|---|---|
| `phase` | the phase id the AC belongs to |
| `ac_id` | `<phase>:AC<k>` |
| `carrier` | the pytest node id the AC declares as its oracle |
| `derived_cmd` | the command derived from the carrier (`python -m pytest <carrier>`), or the explicit/fallback form |
| `revision` | short git HEAD when the row was recorded |
| `inputs_digest` | digest of the covered paths (carrier file plus declared `freshness_sources`) |
| `runner` | identity of what ran the proof |
| `outcome_class` | one of the seven classes below |
| `would_block` | `True` if a fail-closed gate would have reded this AC, else `False` (the writer's `_cell(bool)` form; the invariant matches `True`) |

The ledger is written by the emit-time recorder, `python3 scripts/control/proof_shadow.py`
(`classify` + `append_ledger`), which runs OUTSIDE the gate. The gate invariant is pure bash/jq
and only READS the TSV, so no python3 enters the gate's dependency envelope. Its one-line note
ends with a static depth caveat, `(depth-b: carrier + declared sources only; transitive deps NOT
checked)`, so a self-attested declared set never reads as an unqualified "proven".

## The seven outcome classes

| class | meaning | would_block |
|---|---|---|
| `valid` | a live passing proof card, fresh at depth (b) | no |
| `stale` | a passing card, but the command or a covered path changed since (or the card carries no `sources`) | yes |
| `failed` | the proof ran and did not pass | yes |
| `missing` | the AC has no proof card at all | yes |
| `invalid` | the read, the row, or the command derivation errored (classify never raises; it fails safe to this) | yes |
| `waived` | the branch journal carries a `SKIP: proof-gate -- <reason>` line | no |
| `exempt` | the phase signed out of check 10 via `exempt_user_story` | no |

`missing` and `invalid` are the two would-block classes that mean "the gate could not tell",
as opposed to "the gate saw a bad proof". They must be understood separately before a flip.

## The denominator

The sample is every ELIGIBLE phase times its ACs. Eligible means: effective risk tier MEDIUM or
HIGH (the declared tier or the objective careful-paths floor, whichever is higher). LOW phases
are silent and never enter the denominator. `exempt` and `waived` rows are counted in the ledger
but are reported apart: they are not evidence that proof works. Aggregates must keep BOTH the
per-AC and the per-phase counts, so one large phase cannot hide the rest.

## Promotion thresholds (what the flip phase must meet)

Do not flip to fail-closed until all of these hold, and the human approver has read the data:

1. **Minimum sample.** At least 5 distinct eligible MEDIUM/HIGH phases recorded by the emit-time
   recorder in real cadence (not seeded by tests), covering at least 25 ACs, and at least one
   HIGH phase. Rows written by tests or by this phase's own dogfooding do not count.
2. **Every `would_block` category is understood.** For each of `stale`, `failed`, `missing`,
   `invalid` that occurred, the flip phase lists the rows and says whether the gate was right
   (a genuine gap), wrong (a gate bug to fix first), or a process hole (the cadence never
   emitted). An unexplained `would_block` row blocks the flip.
3. **`invalid` is near zero.** Every `invalid` row is a gate defect or an unreadable input;
   each must be fixed or explained. A flip with open `invalid` rows would turn gate bugs into
   red builds.
4. **`missing` is explained by cadence, not by absence of the recorder.** Until the recorder is
   wired into the cadence (prerequisite (a) below), every phase reads `missing`. That number is
   meaningless until the wiring exists.
5. **False-red estimate.** Of the would-block rows, the share that a human judged a false red
   is stated. A flip is proposed only when that share is low enough that the SKIP waiver is a
   rare escape and not the normal path.
6. **Freshness depth reviewed.** The flip phase reads the shadow window for any `valid` row
   whose proof a transitive-dependency change would have invalidated, and decides whether depth
   (b) is enough or depth (c) (full dependency closure) must land first.

## Prerequisites the flip phase inherits

These are NOT done in the shadow phase. The flip phase must do them, or the telemetry is empty:

- **(a) Wire the emit-time CLI into the cadence.** Nothing calls `scripts/control/proof_shadow.py`
  yet, so real phases do not populate the ledger. The recorder must run at the point a phase
  emits its proofs.
- **(b) Export `PLC_SHADOW_PHASE` from `close-gate.sh`.** `close-gate.sh` already exports
  `PLC_GATE_MODE` so invariants know phase vs task. The invariant needs the phase id too, so it
  can filter the ledger to the current phase rather than reading every row.

## Honest boundary

State this verbatim wherever the gate's verdict is shown:

- This gate NEVER detects a hollow test that passes while asserting nothing. It asserts "the
  carrier ran green and is fresh for this claim", never "this claim is correct". Human review and
  the behavior-lock own that.
- Depth-(b) freshness checks the carrier file plus the declared `freshness_sources`; transitive
  deps NOT checked. A change in a module the proof imports, but that was not declared, does not
  make a card stale.
