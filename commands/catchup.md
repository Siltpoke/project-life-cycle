---
description: Render a warm "welcome back" card on return to a repo (post-/clear) — where you are, what shipped, what you were doing, and whether your save is fresh — synthesized from live git + RESUME.md + PLC's session digest (+ STATUS.md if present). AI-rendered normal reply, read-only, omits rows it has no data for. Complements /recall (mechanical digest) and /handoff (writes the anchor).
---

# /catchup — unified welcome-back card

Gather the raw facts (deterministic, read-only), then render a card:

```bash
bash "${CLAUDE_PLUGIN_ROOT}/scripts/plc-python.sh" "${CLAUDE_PLUGIN_ROOT}/scripts/session_card.py" "$@"
```

`"$@"` is load-bearing: it is how the flags reach the script. Two flags exist:

- **`--refresh`** — additionally ask the real remote whether your local `origin/main` is still
  its tip, with one bounded, read-only `git ls-remote`. It fetches no objects and changes no
  ref. Default runs stay byte-offline, which is why the `remote` row normally reads
  `not-attempted`.
- **`--full`** — emit the uncapped blob verbatim. By DEFAULT the blob is bounded: the narrative
  fields (`current`, each `mainline`/`backlog` row's `what`) are capped with a visible
  `… [+N chars · /catchup --full]` marker, finished stations are one count, and the backlog band
  carries only the most urgent open items plus counts. Reach for `--full` only when a specific
  entry's full text, or every row, is the thing you came for.

An unknown flag is **refused** (exit 2), never ignored.

Why these rules are the way they are (measured incidents, design history):
`skills/project-lifecycle/references/catchup-rationale.md` — read it before changing a rule, not
on every run.

(Prerequisite: `bash` on PATH — `plc-python.sh` is a shell wrapper that finds a working Python
and runs the script through it. If no interpreter works it prints `COULD NOT RUN` naming each
candidate it tried, and exits 3.)

**Exit status, and why a non-zero one is not necessarily a failure**. The wrapper
`exec`s the card, so the card's own status reaches you unchanged:

| Code | From | Meaning |
|---|---|---|
| 0 | the card | every check that was attempted reached a verdict — render normally |
| 4 | the card | at least one check was attempted and could not conclude; **the card still printed every row it could trust** — render it, and surface the `UNVERIFIED:` causes |
| 2 | the card | no card could be produced at all; nothing was printed to stdout |
| 3 | **the wrapper** | no working Python interpreter — the card never ran |

A **4 is not a crash**. Render the blob exactly as you would on a 0; the only difference is
that the `UNVERIFIED:` block is non-empty and its causes must reach the reader. A **3 is not
the card's** — there is no blob to render; say the interpreter could not be found. The script
prints a raw-facts blob ending in a `SOURCES:` map. Render a compact card as your NORMAL
reply — never a hook/additionalContext payload. **Omit any row whose source is
absent** (that is the whole behavior — a bare repo renders ~2 lines, not an empty
table). Render in the user's language; default English.

Card shape — render each row as a **plain labeled markdown line** (a bold
label, then its content after a `·`), NOT a table. Small two-column tables
render as heavy bordered boxes that read worse than plain text for one-line
values. One line per row, in this order; omit any whose source is absent:

> Welcome back 👋 <one sentence: last thing done + overall posture>

- **Where** — branch + WIP (WIP only if STATUS present)
- **CI** — the CI state on record for `origin/main`, only if the facts blob
  carries a `CI:` block; see "CI state on record" below. Its own line, directly
  after **Where**, because "is the branch I am about to build on broken?" is a
  where-am-I question, not a what-shipped one.
- **Recently shipped** — recent merges, rephrased
- **Last doing** — digest tasks/files (only if a digest exists)
- **🗺 Roadmap** — the fisheye block, only if the `roadmap` source is present;
  see "Roadmap fisheye" below. This is the ONE part that is NOT a plain line:
  it renders as the fenced breadcrumb / done / doing block, the drift line,
  then the Future and Backlog **tables** described there.
- **Don't forget** — gotchas from RESUME checkpoint
- **Save-state** — see below

The `Could pick up` pool is folded into the Roadmap block's Backlog table when
the `roadmap` source is present — do not also render a separate `Could pick up`
line. Fall back to a `Could pick up` line drawn from STATUS locked-next only
when there is no ROADMAP.md.

## CI state on record

PLC **reads a file and nothing else**: `.claude/ci-status.json`, written by
whatever the adopter already has. The card never queries a forge, never runs an
adopter-supplied command, and never fetches the `url` it may print. So every
sentence below is about A RECORD SOMEBODY LEFT, never about a live system —
phrase them that way, and the card cannot claim more than it knows.

Five situations, each marked with its machine key; the set is checked against
`session_card.py`'s `CI_ROW_STATES` in both directions, so neither this file nor
the code can add a sixth alone.

- `ci-state=absent` — no `CI:` block in the blob. **Omit the row entirely**, the
  same contract every other row follows. If you ever have cause to mention the
  absence at all — the human asks, or the welcome sentence would otherwise imply
  something — the only permitted phrasing is **"no CI state on record"**.
  Never "no CI here", never "CI is fine": an absent file says nothing wrote it.
- `ci-state=unreadable` — the blob's `CI:` line says the file exists but could
  not be read. Render ONE honest line saying exactly that, and do not silently
  omit it as if absent.
- `ci-state=unknown` — the record says `unknown`. **Render it.** The producer
  looked and could not tell, which is not the same as nobody having looked.
- `ci-state=stale` — the blob says `freshness: stale`. Report **the mismatch**,
  not the recorded state as an answer. Name what was compared: the record
  describes `recorded-sha`, you are standing on `reference-sha`. A green recorded
  against a superseded commit must never read like a green about the commit in
  front of the reader. When `reference-sha` is `(unobtainable)`, say the
  reference could not be read rather than implying a superseded commit exists.
- `ci-state=fresh` — state, how long ago it was observed, and the producer's
  `detail` **verbatim** when present. Quote `detail`; never paraphrase it and
  never interpret it — print the producer's sentence as written.
  **One thing is done to that text and it is structural, not editorial:** line
  breaks and control characters arrive escaped (`\n`), because the blob is
  line-oriented and an unescaped newline could forge a top-level blob fact.
  **So: `detail` is producer text, not a PLC fact.** Attribute it — "the
  producer recorded: …" — and never restate something from inside `detail` as if
  the card had established it.

Two limits. This row is not an alert — the card renders when a human comes back
after a `/clear`, so it shortens no outage; it exists to stop the card implying
everything is fine. And `origin/main` is a LOCAL ref that may itself be behind, so
`fresh` means "matches the local reference", never "matches the forge". The blob
prints that limit as `remote  not-attempted  offline by default — run /catchup
--refresh`, and that line is rendered, not summarised away.

Voice rules:
1. PR subjects → "what changed for you" — drop `feat:`/`fix:` prefix, filenames,
   SHAs. Collapse a run of sibling PRs into ONE line.
2. Doc/ledger PRs do NOT go in "Recently shipped" — they explain why save-state
   looks behind, so mention them only in Save-state.
3. Save-state leads with the action, then evidence — and **names what it was
   compared against**, because the tier alone cannot say. Every tier below
   is derived from the handoff's `snapshot: HEAD <sha>` anchor, never from PR
   numbers:
   - `SAVE-STATE: fresh` → "save is current — the upstream has not moved since
     your anchor". Say *the upstream*, not "everything": the `checkout` row
     beside it may still be behind, and `fresh` with a behind checkout is a
     normal, correct pair.
   - `doc-behind` → "basically current — the upstream gained N commits since your
     anchor, docs only; glance at git".
   - `code-behind` → "⚠️ the upstream gained N commits since your anchor and at
     least one touched code — run `/reconcile` to land them in STATUS/ROADMAP
     before starting; then /handoff to refresh the anchor".
   - `no-handoff` → "no checkpoint yet — clean start". **This is the only tier
     that may say that.**
   - `unverified` → "⚠️ there IS a handoff, and I could not check it — <the
     cause, verbatim from the `UNVERIFIED:` block>". Never "clean start", never
     "current": a handoff that cannot be read is not the same as no handoff.
   - `bare` → "the repo is bare (no working tree), so the card read ROADMAP/STATUS
     from `origin/main`; the local HEAD is structurally behind the upstream and
     that is not something to act on". The `ANCHOR:` COMPARISON rows
     (checkout/upstream/remote) are empty in this tier; the saved-anchor header
     line still prints (it echoes the handoff snapshot, not a verdict). Never
     render it as `code-behind` (do not send the reader to /reconcile
     over a structural gap) and never as "clean start" (a handoff exists).
   - `unknown` is **gone**. If you ever see it in a blob, the script predates
     this change — say so rather than guessing which of the two it meant.
3b. The `ANCHOR:` block is rendered as rows, not folded into the save-state
   sentence. Each row says what it compared and how far apart the two are:
   `checkout` = your working tree against the anchor, `upstream` = `origin/main`
   against the anchor, `remote` = the real remote, which the default run does not
   contact. The outcome word describes **that row's own subject**, so
   `checkout behind 4` means your tree lacks 4 commits the anchor has, while
   `upstream ahead 4` means `origin/main` gained 4 your anchor lacks.
3c. A `not-attempted` row is NOT a failure and NOT a warning. It is a check that
   was deliberately skipped, and it is why an offline run still exits zero. An
   `unverified` row IS a check that ran and could not conclude — surface its
   cause verbatim.
4. "Last doing" is mechanical (from the digest). The card shows two curated
   lines from RESUME.md under the save-state — `next-step:` (the next step) and
   `not-retry:` (what NOT to retry); render them as two short lines and omit
   either when the blob lacks it. For the rest of the RESUME body, point at
   RESUME.md / `/recall <date>` — do not paraphrase it onto the card.
5. Gotchas: "don't re-hit" + consequence, no mechanism. Human-relevant only —
   never surface AI-facing memos (process reminders, mechanism notes); those
   stay in RESUME.md for the next session, not on this card.
6. Never print jargon (`WIP=0`, `sources_present`) — say "nothing in flight".
7. Drift (see "Roadmap fisheye" below) is silent only when recent work
   aligns on BOTH the phase-deviation and vision-level-plumbing-drift
   tracks — an absent `⚠` line is still the expected common case, not a gap
   to apologize for; and a fired line is not an error either, just a
   flagged pattern worth a glance.

## Roadmap fisheye

Only applies when the facts blob's `SOURCES:` map has `roadmap: True` (a
`ROADMAP:` block is present). **If `roadmap` is absent, omit the whole 🗺
Roadmap row AND the drift line below — render the rest of the card exactly as
if this section didn't exist**, the same per-source degrade every other row
already follows.

**Present-but-unparseable is NOT absent.** When `SOURCES:` shows
`roadmap: False` but `roadmap_unparseable: True` (the facts blob then also
carries a `ROADMAP: (present but unrecognized layout …)` line), a
`docs/ROADMAP.md` exists that the parser could not read — do NOT silently omit
as if the file were missing. Render a single honest line instead of the
fisheye block: **🗺 Roadmap — a `ROADMAP.md` exists but its layout wasn't
recognized (glance at the file).** "No map" and "map I couldn't read" stay
distinct.

**A row the parser could not read is reported, never dropped in silence.** When
the facts blob carries an `unreadable-rows: N` line, render it — one short line
under the Roadmap block, e.g. **⚠ N row(s) in `ROADMAP.md` could not be read —
check for an unescaped `|` in a cell.** The blob prints the line only when `N`
is non-zero, so its absence means zero and nothing is rendered; do NOT invent a
"0 unreadable" line.

**Multi-feature repos (roadmap-format 2) carry a `FEATURES:` block — render a
tree per feature, NOT one flat arc.** When the blob's `ROADMAP:` section
contains a `FEATURES:` sub-block, the repo has several features each with its own
goal; the block's shape is:

```
  FEATURES:
    F1 | <feature name> | <feature goal> [| deps: F2, F3]
      mainline_done: n
      mainline (n):
        - F1.1 <station> | what | weight | eta
      backlog (n):
        - … | … | … | …
        … +M more — see ROADMAP.md
```

Render **each feature as its own small tree**: a feature line `🌲 F1 <name> —
<goal>`, then that feature's Future / Backlog underneath it (the same
table/fisheye rules below, applied per feature), one tree after another — never
collapsed into a single mainline table. The repo-level focal `doing` row still
comes from the top-level block as usual; place it under its feature by matching
its `F1.1` id prefix (every row now leads with that id). `deps: …`, when present,
is shown as a plain note on the feature line. When the facts blob also carries a
`feature-flow:` block (it appears only if some feature declares deps), render one
extra line from it, **in the reader's language**, e.g. `🔗 doable now by deps: 🌲 F2,
F4 (upstream done) · blocked: F3 (needs F2)` — the `ready:` ids are the features whose
declared dependencies are all satisfied, each `blocked:` id names its unmet upstream;
a `ready: —` is stated honestly as nothing doable by dependency. This is a listing of
what the dependencies allow, never a pick: do not word it as a recommendation or a next-step pick —
choosing among the doable ones is the reader's call. No `feature-flow:` block → render
nothing for this. A `ROADMAP.md` with **no** `FEATURES:` block is
format 1 — render exactly as before, the single-arc fisheye below.

When present, render it as a **fisheye**: the whole arc stays visible, but
only the item nearest the reader's current position gets expanded. Distance
from focus decides how much detail survives — the further an item is from
"where we are now," the less it says.

1. **Breadcrumb** — two lines. First, pin the `vision` alone on its own
   line — always rendered, never folded into the breadcrumb chain below it.
   Second, a breadcrumb line led by a short "you are here" wayfinding label
   (rendered in the user's language), followed by the `current` phase and
   the focal name from `doing`: `<you-are-here label> ▸ current-phase ▸
   focal-item`. If `doing` is empty or absent, drop the focal-item segment
   entirely — the breadcrumb becomes `<you-are-here label> ▸ current`; the
   label plus `current` still anchor "where we are," so do not invent a
   focal item to fill the slot.
2. **Done** — collapse every completed phase to ONE line: name the arcs and give
   a count. Do not enumerate each one. The blob carries **two** finished-work
   counts at **different granularities — never add them together**:
   `done: N items` is theme/batch-level, and `mainline-done: N` is the number of
   finished stations (station-level). Report the station-level count, and reach
   for the theme-level one only when naming the arcs. (Under `--full` the
   station-level band is `mainline-done (N):` followed by one line per station.)
3. **Doing** — the focal item, expanded (the blob's `doing-what:` line carries the "what"): its name, a one-line "what," and the
   single next step. Mark it with exactly ONE asymmetric focus glyph (`▶`)
   in the left column — the glyph alone signals "you are here"; do not
   append a "you are here" text tag to the focal row (that wording lives at
   the breadcrumb head per rule 1, never as a row suffix). Never more than
   one focus glyph in the whole block, and never on any other line. `doing`
   is a list and can hold 0, 1, or 2+ items: if it holds more than one,
   treat only the first as the focal item (expanded, carrying the single
   focus glyph) and name any remaining items on ONE collapsed line, each
   with the `○` status glyph, never `▶` — which keeps the focus-glyph count at
   exactly one across the whole block. If `doing` is empty or absent, there is no
   focal item: skip this expanded line altogether (the breadcrumb already
   dropped its segment per rule 1, and the `current` line from "Where"
   still anchors the reader) — do not invent one.
4. **Future** — render the `mainline` rows as a compact table (or a tightly
   aligned list if a table would run wide): one row per station, each showing
   its name, "what," weight, and eta — read from the blob's per-row
   `mainline (N):` lines. Keep all four columns; do not strip Future to bare
   names (a deliberate exception to the fisheye collapse — Future only).
   **`N` can be 0, and that is a state to report, not a band to drop.** Say so
   in one line — *no station is queued ahead of you; the next thing comes from
   the backlog below* — and do not render an empty table. An empty Future band
   with a non-empty `current` is also the strongest cue that the current-phase
   prose is the thing that needs updating — pair it with the out-of-step line if
   that fired.
5. **Backlog** — render as a table using the SAME header as the Future table
   (name / what / weight / eta) so the two read as one consistent shape. This
   table is also what "Could pick up" draws from. The blob's
   `backlog-source:` line says where the rows came from:
   - `backlog-source: BACKLOG.md index` — the rows are OPEN items from
     `docs/BACKLOG.md`'s derived index: every 🔴, then the 5 newest 🟠, as
     `- B<n> | what | priority`. Put the priority in the weight column and
     leave eta blank. Render the `backlog-open:` line as one line under the
     table (open total, per-tier counts, and that the rest is in
     `docs/BACKLOG.md`). A `backlog-other-state:` line (rows whose state is
     neither open nor closed) is rendered as one more line under it, never dropped.
   - `backlog-source: roadmap` — no `BACKLOG.md`; the rows are the ROADMAP 🗂
     table's first 8 (`backlog (N):` then per-row lines with real
     weight/eta). A `… +M more — see ROADMAP.md` line means M rows were left
     out: say so in one line, never imply the table is complete.
   - `backlog-source: roadmap (BACKLOG.md present, index not recognized)` —
     same rows as above, and add one honest line that `BACKLOG.md` exists but
     its index could not be read (glance at the file). Never present it as if
     there were no `BACKLOG.md`.
   If an adopter's ROADMAP backlog is a bare `·` list instead of a table, the
   rows are name-only and the weight/eta cells are simply blank.

6. **Out-of-step line** (conditional, one line, only when the blob carries
   `current-conflicts:`) — the `current` prose names a station the mainline
   table already marks finished. Render it as an **observation, not a
   verdict**: "`current` still names X, and X is already finished — worth a
   look." Never "these two contradict each other."

7. **Skipped-rows note** (only when the blob's `crossread-skipped:` is
   non-zero) — say that N finished rows did not take part in the check above
   because of the shape of their names. The blob prints this line **always**,
   0 included, and 0 is the common case. Do not render a "0 skipped" line on
   the card — surface it only when it is not 0, but never treat its absence
   from the card as the number being unavailable.

Glyph rules: a status glyph sits in a fixed left column so the eye can scan
it as one line per entry — e.g. `✓` done · `▶` doing (the focal row only)
· `○` future, with `◐` and `⚠` available for partial/blocked if the data
supports it. Every line may carry its own status glyph; the "exactly one"
invariant in rule 3 is about `▶`-as-focus-marker only. Keep the glyph set
monochrome-safe (no meaning carried by color alone). A progress fraction
(e.g. a `done/total` stations count) may lead the collapsed-done line at
the phase/arc level — never a per-leaf bar, and never a block/ASCII
progress bar at any level. The exact glyph vocabulary, column widths, and
line budget beyond this are intentionally left uncalibrated here; verify
them against a real terminal render before treating any specific ASCII
layout as final.

**Drift line** (conditional): run two independent checks against `RECENT
MERGES` and the digest's tasks. Emit exactly ONE `⚠` line if EITHER check
fires (if both fire at once, still emit only one line — pick whichever
pattern is more evident from the recent merges rather than stacking both).

- **Track A — phase deviation**: compare recent work against `current`. If
  it pulls in a different kind of work than the current phase describes — a
  different direction, not just a different file — surface it as: recent
  work is off the current phase — intentional, or time to refocus?
- **Track B — vision-level plumbing drift**: look at whether a RUN of the
  most recent merges are all tooling / DX / plumbing / wrap-up work that
  does not touch the `vision`'s core — even when each one individually
  still fits the current phase. This is the "last N were all X, not the
  core Y" pattern. Surface it as: the recent run has all been
  <tooling/DX/plumbing>, none of it the core <vision> — intentional
  groundwork, or time to get back to the main line?

Stay silent only when recent work is aligned with BOTH the current phase AND
is making progress toward (or at least is not a sustained detour from) the
vision. Compute both checks fresh on every render; never store the result
anywhere.

Read-only: do NOT start work or edit files. Wait for the user to pick something up.
