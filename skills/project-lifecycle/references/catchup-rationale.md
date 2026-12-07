# `/catchup` — why the rules are the way they are

`commands/catchup.md` carries the rules the renderer follows. This file carries the reasons:
the measured incidents, the design history, and the trade-offs behind each rule. Read it when a
rule looks odd and you are about to "fix" it. Nothing here is an instruction to the renderer; if
a sentence here and a rule in the command disagree, the command wins and this file is stale.

Moved out of the command because the command is loaded into context on every
`/catchup` run and its reasons are needed only when someone changes it.

## Why the run line passes `"$@"`

`plc-python.sh` has always forwarded its own `"$@"`, but the command's run block once passed
nothing, so `/catchup --refresh` was unreachable from the only surface a user has while being fully
implemented one layer down. The `"$@"` is load-bearing, not boilerplate; a test pins it.

## Why the blob is capped at emission (`--full`)

The facts blob is the card's input, and the wrapper `exec`s the script, so the whole blob crosses
into the caller's context before the renderer collapses anything.

- **Width.** One backlog `what` was 11,369 chars and a 92-row roadmap produced
  an ~85 KB blob that ate ~30% of a session on one run. The four narrative fields (`current`, each
  `mainline`/`backlog` `what`, each finished-station line) are now capped with a visible
  `… [+N chars · /catchup --full]` marker. Headers, counts, ids, weight/eta and structural lines are
  untouched, so the card keeps its shape.
- **Row count.** After 5.2.0 one `/catchup` still pushed a fresh session to
  ~21%: the blob was 33 KB, with 47 finished-station lines and 44 ROADMAP backlog rows that the card
  never renders row by row. Finished stations became one count (the card only ever reported the
  count). The backlog band now reads `docs/BACKLOG.md`'s generated index, because ROADMAP's 🗂
  table is a stale copy that only gains rows, and a ✅ in that band meant "prerequisite lifted" in
  2 of 6 measured cases — inferring open/closed from it would silently hide unfinished work. The
  index's `state` column is derived from `.claude/backlog-closures.tsv`, not hand-written.
  On a real repository the default blob went from 32,641 B to ~7.4 KB.
- `--full` reproduces the uncapped blob byte for byte. It is the escape hatch to the old view, not
  a superset.

## Why the wrapper's exit 3 and the card's exit 4 are different numbers

In a draft of this feature the card's own status and the wrapper's failure (no interpreter) were
indistinguishable. That is the defect this design removed, one layer up. A 4 means "rendered what it
could trust, and some check could not conclude"; a 3 means the card never ran.

`plc-python.sh` exists because on Windows a bare `python3` is often an App Execution Alias rather
than an interpreter.

## CI state on record — why five situations

Collapsing any two of the five `ci-state` situations is how the CI row would grow the defect it
exists to remove.

- **absent.** One absent file is not evidence that a repo has no CI; it is evidence that nothing
  wrote the file. Over-warning is self-correcting, a reassuring falsehood is not, and the
  reassuring direction is the one this row was built after.
- **unreadable.** The card already refuses to silently drop an unparseable `ROADMAP.md` and an
  unreadable roadmap row; a silently-dropped unreadable CI file would be the third instance of the
  same defect on this surface.
- **unknown.** The producer looked and could not tell — different from nobody having looked, which
  an omitted row already means.
- **stale.** A green recorded against a superseded commit must never read like a green about the
  commit in front of the reader. Rendering it loosely relocates the defect rather than fixing it.
- **fresh.** PLC has no vocabulary for what a forge means. If the producer wrote "the run was
  cancelled because a newer run superseded it", the card prints that sentence; if the
  forge rewords it tomorrow, the card prints the new one and is still correct. The newline escaping
  was found in review: a producer whose `detail` contained a newline could emit what looks like a
  top-level blob fact — a forged `SAVE-STATE:` or a second `CI:` row.

The `remote` row: a limit that only the source code states is a limit nobody reads, so
"`origin/main` is a local ref" became a rendered row instead of a comment.

## Save-state — why `unverified` is never "clean start"

Once, a current, correct `RESUME.md` with no `#N` in it rendered as "no checkpoint yet —
clean start", and a session that believed it would re-derive everything from zero. A handoff that
cannot be read is not the same as no handoff. The fix replaced the old `unknown` tier with an anchor
comparison and the `unverified` tier.

The `bare` tier: a bare checkout's local HEAD never advances, so the upstream comparison the
other tiers make is structural noise, not an actionable `code-behind`.

## Roadmap fisheye — the history behind the rules

- **Present-but-unparseable.** The card used to render "no map" and "a map I could not read"
  identically.
- **Unreadable rows.** A card that is quietly short is worse than one that says what it
  missed; the count is what makes the shortfall visible at all.
- **Finished stations are not Future.** They used to render in the Future band; a finished
  station is not work ahead. That is also why the Future band can now be legitimately empty, and why
  its count is printed even at 0: a reader who sees nothing cannot otherwise tell "nothing is queued"
  from "the card failed to read your roadmap".
- **Two finished-work counts are never added.** `done: N items` is theme-level (one entry can
  swallow a dozen stations); the finished-station count is station-level, and a station is very
  often inside one of the themes. `done + mainline-done` would be a number describing nothing.
- **Future keeps what/weight/eta.** A pure fisheye would collapse Future to bare names, the way Done
  and Backlog collapse. The project's design guidance for this feature warns against solving "the
  card looks busy" with minimalism and requires the table. Only the Future band gets this override.
- **Out-of-step line.** The check cannot know why a name appears in the `current` prose; a
  deliberate backward reference ("the way we did the auth rewrite") trips it legitimately. A false alarm
  is affordable only while what is reported is something to glance at, so it is worded as an
  observation, never a verdict.
- **Progress bars.** Calibration against a real terminal render found a block/ASCII bar reads as
  clutter and misaligns in-terminal, so the bare `done/total` fraction is the chosen form.
- **Feature flow.** A listing of what the declared dependencies allow, never a pick:
  choosing among the doable features is the reader's call.
