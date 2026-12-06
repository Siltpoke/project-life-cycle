#!/usr/bin/env bash
# close-gate.sh — deterministic wrap-up gate for THIS repo (project-life-cycle).
#
# Usage: close-gate.sh task X.Y     (per-commit subset — run by the pre-push hook)
#        close-gate.sh phase X.Y    (phase close — adds CHANGELOG / spec / plan / ROADMAP; pre-merge)
#        close-gate.sh diff         (no phase: the DIFF-triggered subset — see below)
#
# WHY THIS IS NOT the canonical gate from references/close-gate.md:
# The canonical gate proves the journal / spec / plan / ROADMAP ceremony
# via git commit-range checks (git diff origin/main..HEAD), which structurally CANNOT see
# uncommitted or gitignored files. This gate proves the same
# ceremony via LOCAL FILE signals (existence + FACT content + freshness-vs-branch-point)
# instead — the only observable evidence for docs that are not (or not yet) committed. Tracked artifacts
# (CHANGELOG.md, the feat/fix commit, the test-evidence file) are still checked via git / file
# as normal.
#
# Envelope: bash + git + jq + coreutils only. NO python3 (a hard rule for this gate — the
# gate must stay a drop-in with a minimal dependency footprint).
set -euo pipefail

M=".claude/close-gate.json"   # hoisted: evidence_digest (below) reads test_evidence_inputs
                               # from here, but must keep working with no manifest at all —
                               # see the comment on GATE_RELEVANT_PATHS just below.

# --- test-evidence content fingerprint (shared by the runner and row 7) --------------------
#
# GATE-RELEVANT PATHS and the rationale for keeping the list narrow now live in the manifest
# (test_evidence_inputs, validator_input_paths_rationale — .claude/close-gate.json) instead of
# hardcoded here, so the two can never drift. Read OPTIMISTICALLY, before the manifest
# is required to exist below: the `evidence-header` subcommand must still work with no
# manifest at all (producing evidence cannot itself need a configured manifest), so a missing/
# unreadable/malformed test_evidence_inputs resolves to an EMPTY list here rather than erroring
# — evidence_digest() below turns "no pathspecs resolved" into the same sentinel it already
# uses for "declared paths matched no file in this repo", and row 7 (which DOES require the
# manifest) already fails closed on that sentinel, so a present-but-misconfigured manifest
# still reddens the gate at the point where reddening is actionable.
GATE_RELEVANT_PATHS=""
if [ -f "$M" ] \
   && _tei_type="$(jq -r '.test_evidence_inputs | type' "$M" 2>/dev/null)" \
   && [ "$_tei_type" = array ]; then
  GATE_RELEVANT_PATHS="$(jq -r '.test_evidence_inputs[]' "$M" 2>/dev/null || true)"
fi

# evidence_digest: a stable fingerprint of validate.py's tracked inputs, from WORKING-TREE
# content (so an uncommitted edit is caught). `git hash-object` is content-addressed — same
# bytes, same hash, on any machine — and keeps the envelope inside git (no sha256sum dep). The
# per-file hashes are sorted so ordering never perturbs the digest, then hashed as one blob.
# This is why the SHA-anchor design was abandoned: a fingerprint cannot be fooled by commit
# order, has no same-commit off-by-one (commits don't change content), and needs no anchor.
# ONE resolution of "which tracked files does the declared narrowing match" (p30:AC3).
#
# It exists because check 9 now REPORTS that count while check 7 fingerprints the same files, and
# two consumers resolving the pathspec list separately is two implementations of one question — the
# drift p30:AC3 forbids. Both callers below go through here.
#
# Writes the matched paths NUL-separated to stdout; writes NOTHING when the list resolved to no
# pathspecs at all. NUL-separated because a tracked path may contain a newline, and because the
# output is consumed by a pipeline rather than captured — command substitution drops NUL bytes.
#
# NOTE ON THE TWO HOMES: the canonical gate in references/close-gate.md carries its own copy of
# this factoring with the SAME function names and the SAME contract, because the two gates are
# separate artifacts that cannot share source. What must never differ is the ANSWER, and that task
# asserts the two agree on the same tree and manifest. Changing one without the other is what
# scripts/test_gate_conformance.py is there to catch.
evidence_matched_files() {
  # Disable globbing while splitting the pattern list: '*.md' must reach `git ls-files` as a
  # (recursive) PATHSPEC, not be expanded by the shell against the cwd first — in a directory
  # that happens to contain a top-level .md, an unquoted '*.md' globs to that one file and the
  # recursive match silently collapses. `set -- $LIST` under `set -f` passes them verbatim.
  set -f
  # shellcheck disable=SC2086
  set -- $GATE_RELEVANT_PATHS
  set +f
  # No pathspecs at all — either the manifest has no valid test_evidence_inputs (row 7 will
  # reject this) or `evidence-header` ran with no manifest configured at all. `git ls-files --`
  # with ZERO pathspecs after `--` matches EVERY tracked file, not none, so this case must be
  # caught explicitly or an unresolved list would silently fingerprint the whole repo.
  [ "$#" -gt 0 ] || return 0
  git ls-files -z -- "$@" 2>/dev/null
}
# How many tracked files the declared narrowing matches. This is the number check 9 reports, and it
# is DERIVED rather than declared precisely so it cannot be faked or go stale (p30). Counts NUL
# delimiters rather than lines: a path may contain a newline and `wc -l` would then over-count.
evidence_kept_count() { evidence_matched_files | tr -cd '\000' | LC_ALL=C wc -c | tr -d ' '; }
evidence_digest() {
  # Zero matches must NOT fall through to `git hash-object --stdin` on empty input: that
  # returns the FIXED empty-blob SHA e69de29b…, a constant that passes the header regex, so
  # row 7 would compare constant-to-constant and PASS vacuously — an adopter whose layout does
  # not fit GATE_RELEVANT_PATHS would silently green, the exact silent-degrade this check
  # removes. Emit a non-hex sentinel instead; the gate rejects it loudly (row 7).
  #
  # The "no pathspecs resolved" case reaches the SAME sentinel, deliberately and as before p30:
  # this gate has always folded the two, and splitting them here would change row 7's output for
  # an adopter who never asked for it.
  [ "$(evidence_kept_count)" -gt 0 ] || { printf 'EMPTY-no-gate-relevant-paths-matched\n'; return 0; }
  evidence_matched_files \
    | while IFS= read -r -d '' _f; do
        printf '%s %s\n' "$(git hash-object "$_f" 2>/dev/null || echo MISSING)" "$_f"
      done \
    | LC_ALL=C sort \
    | git hash-object --stdin
}

# The header the runner must write as the evidence file's first line. ONE definition, emitted
# by the `evidence-header` subcommand below and re-derived (its digest half — evidence_digest)
# by row 7 — the runner and the gate can never drift because they share that function.
#
# `set` records which gate mode this evidence was generated for
# (task|phase) so a task-mode and a phase-mode evidence file are distinguishable after the
# fact. It goes on the SAME header line and is MANDATORY — a caller with no set value gets no
# header at all (below), never a header missing the field. The gate does NOT compare this
# against the mode it is currently run in (out of scope: the field is recorded, not enforced) —
# row 7 only checks that the field is present and well-formed.
evidence_header() { printf '# plc-gate-evidence inputs=%s set=%s\n' "$(evidence_digest)" "$1"; }

# Subcommand: print just the header, so the runner can prepend it. Runs BEFORE the phase/
# manifest requirements — producing evidence must not itself need a configured manifest.
#
# The set value comes from an explicit second arg ONLY (`evidence-header task|phase`). The
# manifest's declared test_command carries the same value via a `{SET}` placeholder (same
# substitution idiom as `{PHASE}`/`{EVIDENCE_FILE}` — see the {EVIDENCE_FILE} comment at row 7
# below), resolved by gen-test-evidence.sh before it runs the command — never by an env var.
# There is deliberately no environment-variable fallback: an env var is public API the moment it
# ships. Absent, or not
# task/phase, is a hard fail: a header cannot be honest about a mode nobody supplied.
if [ "${1:-}" = evidence-header ]; then
  _EH_SET="${2:-}"
  case "$_EH_SET" in
    task|phase) ;;
    *) echo "✗ evidence-header needs a set value — pass it as \`close-gate.sh evidence-header task|phase\`"; exit 1 ;;
  esac
  evidence_header "$_EH_SET"; exit 0
fi

MODE="${1:?usage: close-gate.sh <task|phase|diff|test-command> X.Y}"
PHASE="${2:-}"
# Two modes. `task` (per-commit, run by the pre-push hook on every push) gates the
# per-task subset — product-tree change + this task's journal FACT + test-evidence unchanged since
# it was generated +
# declared invariants — so a phase's first completed task is pushable the moment it exists,
# reconciling SKILL.md's push-immediate rule with the gate that used to demand phase-close
# artifacts on commit one. `phase` (run before PR-merge) additionally requires the phase-close
# artifacts: CHANGELOG [Unreleased], spec + plan docs, and the ROADMAP row. The un-bypassable
# pre-push layer is not weakened — it still runs on every push; only its scope now matches the
# push moment (a task) instead of demanding a whole phase up front.
# `diff` is the third gating mode — the subset that applies to a branch with NO
# phase (this repo's `chore/…`, `docs/…`, `fix/…` branches, and `main`). It is triggered by what
# the DIFF touches rather than by what the branch is called: the manifest's declared
# product_paths decide whether the CHANGELOG + test-evidence rows fire, the declared invariants
# run regardless, and the phase-artifact rows (spec / plan / journal / ROADMAP) are not run at
# all because no phase exists for them to describe. The branch NAME is not read here — the
# caller (scripts/close-gate-prepush.sh) decides the mode; this script still derives nothing
# from the current branch.
case "$MODE" in
  task|phase) ;;
  diff) ;;          # the diff-triggered subset for a branch with no phase
  test-command) ;;  # a per-value accessor, not a phase-gating mode — see below
  *) echo "✗ mode must be 'task' (per-commit, pre-push), 'phase' (phase close), 'diff' (diff-triggered subset, no phase) or 'test-command' (print the declared test_command) — got '$MODE'"; exit 1 ;;
esac
# Declared invariants run in EVERY mode and get no argv; export the mode so a phase-only
# invariant (proof-gate-shadow) can no-op in task/diff mode. Unset = direct run = phase.
export PLC_GATE_MODE="$MODE"
# The phase id, for a phase-keyed invariant (pr-evidence-carriers). Empty in diff/test-command
# mode; the phase token is validated just below, before any invariant runs (check 8 is after it).
export PLC_GATE_PHASE="${PHASE:-}"
# test-command needs no PHASE — it prints one manifest key, unrelated to any phase's rows.
# `diff` needs none either, and that is structural rather than a convenience: every row it runs
# is a property of the diff or of the working tree, so a phase id would have nothing to select.
if [ "$MODE" != test-command ] && [ "$MODE" != diff ]; then
  [ -n "$PHASE" ] || { echo "✗ $MODE mode needs a PHASE arg (e.g. close-gate.sh $MODE X.Y-X.Z)"; exit 1; }
fi

# The phase token is substituted into manifest values by `g()` below, via `sed`, so it is not
# just a label -- it reaches a REGEX REPLACEMENT and, since the sidelines queue, a FILE PATH. Validated here rather
# than in the row that needed it, because a bad token kills the gate long before any row runs.
# MEASURED, not reasoned: `close-gate.sh phase a/b` printed
#   sed: 1: "s/{PHASE}/a/b/g": bad flag in substitute command: 'b'
# and exited 1 -- a cryptic failure with no row, no check-set line and no statement of what was
# wrong. The token is reachable: `scripts/close-gate-prepush.sh` derives it with
# a branch-name regex whose `[^-]+` PERMITS `/`, so a branch named
# `feat/x/y-slug` produces exactly this. `&` and `\` in a token would silently CORRUPT the
# substitution instead of failing it, which is worse. Empty is handled above, with its own message.
# Fail-closed with a message that names the token:
case "$PHASE" in
  '') ;;                                   # already handled per mode above; `diff` legitimately has none
  [A-Za-z0-9]*)
    case "$PHASE" in
      *[!A-Za-z0-9._-]*)
        echo "✗ phase token [$PHASE] contains a character that is not safe to substitute into a manifest value or a path. A token must match ^[A-Za-z0-9][A-Za-z0-9._-]*\$. This token reaches a sed replacement (every {PHASE} in the manifest) and a file path (the sidelines queue), so a '/' breaks the substitution outright and '&' or '\\' would corrupt it silently. The pre-push derivation permits these: a branch slug that itself contains a slash yields a token like 'a/b'."
        exit 1 ;;
    esac ;;
  *)
    echo "✗ phase token [$PHASE] must start with a letter or digit and match ^[A-Za-z0-9][A-Za-z0-9._-]*\$ — it is substituted into manifest values and into the sidelines queue path."
    exit 1 ;;
esac

[ -f "$M" ] || { echo "✗ missing manifest $M"; exit 1; }
g() { jq -r ".$1 // empty" "$M" | sed "s/{PHASE}/$PHASE/g"; }

# Subcommand: print ONLY the raw declared test_command — no human decoration,
# no {EVIDENCE_FILE} substitution (that placeholder stays UNRESOLVED here; resolving it is the
# runner's job — gen-test-evidence.sh — exactly like the substitution already done at row 7
# below). Deliberately NOT a general `get <key>` accessor: one subcommand, one key, so an
# accessor's output never becomes a wider contract than the one key it was built for.
#
# Placed HERE, after the manifest-existence check just above — unlike `evidence-header` (which
# runs before any manifest is required, because producing evidence must not itself need one),
# this accessor READS the manifest, so requiring one to exist first is the correct order for
# THIS subcommand; the analogy with `evidence-header`'s placement does not carry over.
if [ "$MODE" = test-command ]; then
  # Failing clearly: an absent key and a malformed manifest used to print the SAME "no
  # test_command declared" message — jq's own parse-error stderr was suppressed on the read
  # below, so the two causes were indistinguishable from the message alone. `jq empty` parses
  # without producing output and fails only on invalid JSON, so that cause gets checked, and
  # reported, before the key is even looked up.
  jq empty "$M" >/dev/null 2>&1 || { echo "✗ $M is not valid JSON — cannot read test_command"; exit 1; }
  TC="$(jq -r '.test_command // empty' "$M" 2>/dev/null)"
  [ -n "$TC" ] || { echo "✗ no test_command declared in $M"; exit 1; }
  printf '%s\n' "$TC"
  exit 0
fi

fail=0

# --- the lifecycle ledger, and why it cannot make this gate fail -----------------------------
#
# `ok`/`bad` take an OPTIONAL second argument: the registry stage this row is about. When given,
# the outcome is REMEMBERED here and every remembered outcome is written once, at the very end, by
# `ledger_flush`. Two properties follow from doing it that way rather than emitting inline:
#
#   * the gate's control flow is untouched. Nothing between the first check and the verdict gains a
#     new way to exit, which is what "no currently-unenforced stage becomes a gate
#     failure" has to mean in code and not only in prose.
#   * the writes happen after `GATE_VERDICT_REACHED`-adjacent work is done, so a ledger problem
#     cannot land between the last row and the verdict.
#
# FAIL-OPEN, ALWAYS. `ledger_flush` swallows every error and returns 0. A stage whose
# record never got written then reads as claimed/unknown in `/plc-status` -- never observed, and
# never a gate failure. That is a hard requirement, and it is the whole reason the emission is a tail call
# behind `|| true` rather than a check.
#
# NO AGENT-AUTHORED CLAIMS. Everything written here is `observed:true`, because the gate genuinely
# saw the thing. `bad` records `status=failed` and stays observed -- the gate watched it fail, which
# is a stronger fact than absence and is why a failed check is a record rather than a silence.
LEDGER_ROWS=""
ledger_note() { LEDGER_ROWS="${LEDGER_ROWS}$1 $2
"; }

ok()   { echo "✓ $1"; [ $# -ge 2 ] && ledger_note "$2" done   || true; }
bad()  { echo "✗ $1"; fail=1; [ $# -ge 2 ] && ledger_note "$2" failed || true; }
warn() { echo "⚠ $1"; }   # never touches $fail
glob_exists() { compgen -G "$1" >/dev/null 2>&1; }

ledger_flush() {
  [ "${PLC_LEDGER:-1}" = "1" ] || return 0
  # Relative to the working directory, exactly like `M=".claude/close-gate.json"` above: this gate
  # is defined to run from the repo root and every other path in it already assumes that.
  local emitter="scripts/ledger-append.sh" runner="scripts/ledger-run.sh"

  [ -r "$emitter" ] && [ -r "$runner" ] || return 0
  command -v jq >/dev/null 2>&1 || return 0

  local run_id ledger now stage status attempt
  run_id="$(PLC_RUN_ID="${PLC_RUN_ID:-}" /bin/bash "$runner" run-id --phase "${PHASE:-nophase}" 2>/dev/null)" || return 0
  [ -n "$run_id" ] || return 0
  # `--owner-pid $$` -- the gate is the writer, and only the writer knows its own pid. Without it
  # `ledger-path` would blame $PPID, which for a gate invoked from a hook is a shell that exits
  # first, and the ownership claim would name a corpse.
  ledger="$(/bin/bash "$runner" ledger-path "$run_id" --repo-root "$PWD" --owner-pid $$ 2>/dev/null)" || return 0
  [ -n "$ledger" ] || return 0
  # A deliberate break, for the fail-open oracle. It must make the emitter genuinely FAIL, not skip:
  # an absent emitter is handled above and returns 0 early, which would exercise the graceful path
  # instead of the criterion. A ledger path under /dev/null cannot be created, so the real emitter
  # runs and really fails -- and `|| true` at the call site is then the only thing keeping the gate
  # green. A test seam, never a mode anyone runs.
  [ -z "${PLC_LEDGER_BREAK:-}" ] || ledger="/dev/null/impossible/ledger.jsonl"
  now="$(date -u +%Y-%m-%dT%H:%M:%SZ)"

  # The gate's own run is a stage too, and its status is the verdict the reader would otherwise
  # have to infer from the other rows.
  ledger_note "close_gate_${MODE}" "$( [ "$fail" -eq 0 ] && printf done || printf failed )"

  # ONE record per stage per run, and `failed` wins. Without this, check 8 emits a row per declared
  # invariant -- one record and one attempt number each -- which reads as N retries of a stage that
  # ran once. A stage is a stage; the individual invariants are its content, not its history.
  local collapsed
  collapsed="$(printf '%s' "$LEDGER_ROWS" | awk '
      NF == 2 { if ($2 == "failed") state[$1] = "failed"; else if (!($1 in state)) state[$1] = $2 }
      END { for (k in state) print k, state[k] }' | sort)"

  while read -r stage status; do
    [ -n "$stage" ] || continue
    # A REFUSAL IS NOT A DEFAULT. `next-attempt` refuses when the ledger has a line it cannot
    # parse, precisely so nobody mints an id that may already exist -- and `|| attempt=1` would turn
    # that refusal into a guess of exactly the value it refused to give, producing a duplicate
    # attempt 1. The rule binds every CALLER, not only the callee.
    # Skipping the stage is the fail-open direction -- an
    # unwritten record renders `claimed`/`missing`, never `observed`.
    if ! attempt="$(/bin/bash "$runner" next-attempt "$ledger" "$stage" 2>/dev/null)" \
       || [ -z "$attempt" ]; then
      continue
    fi
    /bin/bash "$emitter" append --file "$ledger" \
      --run-id "$run_id" --repo-id "${PLC_REPO_ID:-$(git rev-list --max-parents=0 HEAD 2>/dev/null | head -1)}" \
      --phase "${PHASE:-nophase}" --stage-id "$stage" --attempt-id "$attempt" \
      --type stage_observation --status "$status" --observed true \
      --observer close-gate.sh --started-at "$now" --completed-at "$now" >/dev/null 2>&1 || true
  done <<EOF
$collapsed
EOF
  return 0
}

# context-floor arming row — WARN-ONLY (never flips $fail): the floor is a machine-local
# user-settings hook, so a project gate must not fail on it; but an un-armed floor silently
# costs 2-3x per late-session turn. The row is ported here from the canonical gate
# in skills/project-lifecycle/references/close-gate.md, where the FULL rationale is written out.
#
# THE FUNCTION BODY BELOW IS BYTE-IDENTICAL TO THE ONE IN references/close-gate.md, and
# nothing in this tree asserts that. ONE row in TWO files is two copies that can
# silently disagree, so a wording change to either copy has to be made in both. The durable fix
# is one source both gates read; it is not built here. What is deliberately NOT mirrored is the
# CALL SITE: the canonical gate calls this from its phase branch, and this gate calls it in every
# gating mode, because the pre-push hook runs `task` on every push and a floor warning that
# only reached the human at phase close would arrive once per milestone instead of once per push.
# The byte-identity covers the row, not where it is called.
#
# THREE states, never two. Wiring and capability are different questions — liveness (configured)
# vs readiness (able to do its job) — and a row that answers only the first reads as though it
# had answered both:
#   not wired        no settings file names context-floor.sh
#   wired            settings name it AND `jq` was resolvable when this gate ran
#   wired but inert  settings name it and `jq` was NOT resolvable when this gate ran.
#                    skills/project-lifecycle/hooks/context-floor.sh's first act is
#                    `command -v jq >/dev/null || exit 0`, so the floor is silently off wherever
#                    that probe fails — the fail-open is deliberate (a broken floor must never
#                    block work) and this row is the separate warning that comment relies on.
# All three go through ok()/warn(), never bad(), so warn-only is structural rather than a
# property to be remembered. `${HOME:-}`: under set -u a stripped hook/CI environment without
# HOME would abort the whole gate on a bare expansion — the one thing a warn-only row must not do.
#
# WHAT THE ✓ DOES NOT PROVE. `command -v jq` runs in THIS process, with THIS PATH, at gate time.
# It is the same probe the hook uses, in a different environment, and says nothing about the
# environment the hook is later spawned in. The concrete blind spot is a GUI client (or any
# launchd-started app) whose PATH is stripped to /usr/bin:/bin while jq lives in
# /opt/homebrew/bin: this gate, started from a login shell, finds jq and prints "wired", and the
# hook that client spawns does not and exits 0. So the ✓ may say only that jq was resolvable when
# the gate ran; it may not say the hook works, will run, or is verified.
#
# WHAT THE GREP SEES: a literal substring search for `context-floor.sh` across the three settings
# files — exactly the string the ✓ names, so neither can drift wider than the other. It does NOT
# parse the hooks array: the same ✓ prints when the name appears only in a comment, in an
# unrelated key, or inside a `disabledHooks` list. That is the price of staying grep-only in the
# not-wired branch (jq is not yet known to exist there — it is what the next branch probes), and
# it is why the row says "settings reference" rather than "the hook is installed".
#
# THE INERT BRANCH CANNOT PRINT FOR A USER, IN EITHER DIRECTION — a product fact about this
# branch, not a note about how it is tested. This gate is jq-only and reads its manifest through
# `jq` long before this row runs, so both worlds the warning could describe swallow it: on a
# genuinely jq-less machine the gate dies at its first `g` call with rc 127 and prints NOTHING AT
# ALL; on the stripped-PATH GUI client this warning is actually about, the gate resolves jq and
# prints the ✓ WIRED row while the HOOK is the inert one. Both measured. The branch
# exists as a CONTRACT for gates that CAN reach it, and the tests drive floor_arming_row directly
# because that is the only execution context in which it exists at all.
#
# The ⚠ is held to the same claim↔pattern tie as the ✓, and was not at first: it said "project
# `.claude/settings*.json`" while the grep reads two named files, so the row whose entire subject
# is a claim wider than its mechanism carried one. It now names the three paths the grep is given,
# in the same order, with `~` for the `${HOME:-}` the shell expands. A test pins the ⚠'s path list
# to the grep's the way the ✓'s pattern is already pinned — adding a file to the grep without
# naming it in the ⚠, or widening the ⚠ back to a glob, is a failure and not a wording preference.
floor_arming_row() {
  if ! grep -qs 'context-floor\.sh' "${HOME:-}/.claude/settings.json" .claude/settings.json .claude/settings.local.json 2>/dev/null; then
    warn "context-floor hook not wired in ~/.claude/settings.json, project .claude/settings.json or .claude/settings.local.json — sessions can silently run to very large per-turn contexts. Fix: /init-harness --refresh (references/harness-primitives.md §9)"
  elif command -v jq >/dev/null 2>&1; then
    ok "context-floor hook wired (settings reference context-floor.sh) and jq was resolvable when this gate ran — not proof the hook fires where your client spawns it"
  else
    warn "context-floor hook wired but inert: jq was not resolvable when this gate ran, and hooks/context-floor.sh exits 0 without jq — the floor is silently off. Fix: install jq"
  fi
}

# freshness: `find X -newer Y` reads full sub-second mtime (bash 3.2's `[ a -nt b ]` truncates
# to whole seconds and mis-orders files placed <1s apart). Fails
# CLOSED on an exact tie (equal mtime = NOT fresh).
#
# ⚠ mtime IS NOT EVIDENCE OF CONTENT, and under a sync daemon it is barely evidence
# of anything at all: such a daemon rewrites and re-touches
# files it did not change. A freshness-only row
# here false-PASSES *by construction*, not by accident: a gate can print
# `✓ ROADMAP.md updated this phase` while a grep for the phase identifier returns 0.
# So: where the artifact's CONTENT can be checked, check the content — `fresh()` is only
# for rows where nothing but recency is being claimed, and those rows must SAY so in their
# ✓ text. Do not reintroduce `fresh`-only as proof that a ceremony was performed.
fresh() { [ -e "$1" ] && [ -e "$2" ] && [ -n "$(find "$1" -newer "$2" -print 2>/dev/null)" ]; }

# Stamp a temp file's mtime to a commit's committer-date. --date=format-LOCAL renders the digits
# in THIS machine's timezone — exactly how `touch -t` interprets them. (Plain --date=format:
# renders in the commit's OWN offset, which touch -t then misreads as local time — a cross-tz
# freshness bug that can false-PASS stale docs or false-FAIL fresh ones. format-local sidesteps
# it and stays BSD-touch-safe, unlike a GNU-only `touch -d @epoch`.)
#
# ⚠ `touch -t` accepts whole seconds only, so the stamped mtime is the committer-date TRUNCATED
# down to its second. A file written earlier in that same second carries a larger sub-second mtime
# and so reads `fresh` — a ≤1s fail-OPEN window. Benign for the ONLY remaining consumer, BPREF
# (the branch-point commit): a phase artifact is written after `git checkout -b`, never within the
# same second as the merge-base commit it is compared against, so the tie cannot occur in a real
# run. The row where the window WAS reachable (test-evidence, once compared to a HEAD-second ref)
# no longer uses mtime at all — it fingerprints content (row 7). If a future `fresh()` consumer
# ever compares against a reference that CAN fall within 1s of the artifact, give it sub-second
# resolution instead of `touch -t` (e.g. a feature-detected GNU `touch -d @<epoch.frac>`); do not
# assume this truncation stays harmless.
stamp_ref() { touch -t "$(git show -s --format=%cd --date=format-local:%Y%m%d%H%M.%S "$1")" "$2"; }

# Branch-point ref: a docs artifact written DURING this phase is newer than the commit the branch
# forked from. Fail CLOSED if origin/main can't be resolved — the old genesis-commit fallback made
# every freshness check trivially pass (anything postdates the repo's first commit → false PASS).
BP="$(git merge-base origin/main HEAD 2>/dev/null || true)"
[ -n "$BP" ] || { echo "✗ cannot resolve 'git merge-base origin/main HEAD' — fetch origin/main before running the gate"; exit 1; }
# --- The gate publishes its own completion signal ------------------------------------
# Detecting "a close gate ran" by word-matching a bare gate-script
# token in ANY Bash command would count `wc -l` on this file and `git add` of this file each as
# a phase close.
# Reading a file about the gate is not the gate running, and nothing about a token scan
# can tell the two apart. The gate is a script this project owns, so it states the fact rather
# than being guessed at.
#
# Deliberately NOT an mtime, and not "the file exists": a checked-out tree may live under a file-syncing
# directory whose daemon re-touches files (the same reasoning drove the
# nonce in hooks/tasklist-first.sh). Identity comes from a per-RUN id the reader compares against
# what it last saw, so a marker left by an earlier run cannot be mistaken for a new one.
#
# Both outcomes are recorded, with the exit code. A gate that RAN AND FAILED is a different fact
# from a gate that never ran, and flattening the two is the defect this check exists to remove —
# the consumer decides what to do with each. (Today: hooks/tasklist-first.sh re-arms only on
# exit=0.)
GATE_RUN_DIR=".claude/.gate-runs"
GATE_MARKER="$GATE_RUN_DIR/last-run"
GATE_RUN_ID="$$-$(date +%s 2>/dev/null || echo 0)"
write_gate_marker() {
  _ec="${1:-1}"
  mkdir -p "$GATE_RUN_DIR" 2>/dev/null || return 0
  # The directory ships its OWN ignore entry — the pytest / mypy / husky pattern — so an adopter
  # never commits machine-local run state without having to edit anything first.
  [ -s "$GATE_RUN_DIR/.gitignore" ] || printf '*\n' > "$GATE_RUN_DIR/.gitignore" 2>/dev/null || true
  _tmp="$GATE_MARKER.$$.tmp"
  {
    printf 'run=%s\n'   "$GATE_RUN_ID"
    printf 'exit=%s\n'  "$_ec"
    printf 'phase=%s\n' "$PHASE"
    printf 'head=%s\n'  "$(git rev-parse HEAD 2>/dev/null || echo unknown)"
    printf 'at=%s\n'    "$(date -u +%Y-%m-%dT%H:%M:%SZ 2>/dev/null || echo unknown)"
  } > "$_tmp" 2>/dev/null || { rm -f "$_tmp" 2>/dev/null || true; return 0; }
  # write-temp-then-rename: POSIX rename() is atomic and keeps the destination name visible
  # throughout, so a reader sees either the previous marker or the new one, never a partial file.
  mv -f "$_tmp" "$GATE_MARKER" 2>/dev/null || rm -f "$_tmp" 2>/dev/null || true
}

# register the cleanup trap right after the mktemp so a later abort can't leak the temp file.
# `_gec=$?` MUST be the trap's first statement — anything before it clobbers the status being
# recorded. The trap (rather than a line at each exit point) is what makes the marker survive an
# early `set -e` abort or a signal: those paths are exactly the ones a final-line write misses.
#
# `$JSLICE` (the archived-fragment slice, created far below) is removed here too, and NOT at the
# point of use: the slice stays `$J` for the whole run, so there is no in-body line where deleting
# it would be correct. `${JSLICE:+…}` expands to nothing while the variable is still empty, which
# is its state on every run that never reaches the archive path.
# THE TRAP CANNOT LEARN THE EXIT STATUS FROM `$?`, AND THAT IS MEASURED, NOT ASSUMED.
# On bash 3.2.57 (what macOS ships, and what this gate is written for) an abort from `set -u`
# enters the EXIT trap with `$?` ALREADY 0. Probe:
#
#     trap '_g=$?; echo "TRAP SAW $?=$_g"' EXIT; set -euo pipefail; : "$UNBOUND"
#     -> "TRAP SAW $?=0", script exit 0
#
# So the old trap did two wrong things at once, and the second is worse than the exit code:
# the script exited **0** out of a half-finished run, AND `write_gate_marker` was handed **0**,
# recording a SUCCESS for a run that never reached a verdict. The obvious repair -- ending the
# trap with `exit "$_gec"` -- DOES NOT WORK for this shape and was measured failing before it
# was discarded: `_gec` is already 0, so exiting with it exits 0.
#
# THE FIX IS A POSITIVE MARK, NOT AN INFERENCE. `GATE_VERDICT_REACHED` is set to 1 only on the
# line immediately before the two explicit verdict exits, so its absence means control never got
# there -- for ANY reason, including ones nobody has thought of. The general rule:
# a success signal must be something the successful path WRITES, never something the failure path
# happens not to have disturbed.
#
# 90 is deliberate: it means "the check did not reach its own summary".
# A half-run gate is not a FAILING gate
# (exit 1 means "gate ran and judged: no") and must not be reported as one.
# IT ONLY OVERRIDES A ZERO, and that restraint is deliberate rather than chosen for elegance.
# Making EVERY unfinished run exit 90 would erase a diagnostic: this
# gate dies **127** when `jq` is unresolvable, and 127 tells "died on jq" from "died on
# something else". Flattening it to 90 would discard a real diagnostic to fix a problem 127 never had.
# So a non-zero status already says "did not succeed" and passes through untouched; 90 substitutes
# only for the case that is actually broken -- a ZERO with no verdict behind it.
GATE_VERDICT_REACHED=0
BPREF="$(mktemp)"; trap '_gec=$?; [ "${GATE_VERDICT_REACHED:-0}" = 1 ] || [ "$_gec" -ne 0 ] || _gec=90; write_gate_marker "$_gec"; rm -f "$BPREF" ${JSLICE:+"$JSLICE"}; exit "$_gec"' EXIT
stamp_ref "$BP" "$BPREF"
# (A HEAD-committer-date ref used to be stamped here for the test-evidence row's mtime freshness
# check. That row now compares a content fingerprint instead (row 7), so the HEAD ref had
# no remaining reader and was removed: a stamped reference that nothing consumes reads as a check
# that still runs when it does not — the exact honest-guards defect this design removes.)

# THREE dots, and that is load-bearing. For `git diff` two dots is not a commit range at all —
# `git diff A..B` is plain `git diff A B`, a tree-to-tree comparison. So on a branch that does
# not contain origin/main's tip, everything origin/main gained meanwhile shows up here IN
# REVERSE (as this branch deleting it): a file someone else added under skills/ matched the
# product-path test, and a docs-only branch was blocked and told to add a CHANGELOG entry for a
# file it never touched. `A...B` is `git diff $(git merge-base A B) B` — the branch's own
# changes and nothing else, which is the only thing this gate has standing to judge. (Same
# commit as $BP above; the symbolic form is used so every message that prints $RANGE stays
# readable instead of naming a bare SHA.)
RANGE="origin/main...HEAD"

# --- the declared product tree, and what THIS diff touches ------------------------------
# Hoisted above the rows because TWO consumers need the same answer: check 1 ("did this phase
# ship a product change?") and the diff TRIGGER ("does this diff owe the CHANGELOG + test-evidence
# rows at all?"). One resolution, one match computation, both consumers reading the same two
# variables — so the check-set line printed below cannot claim something different from what the
# rows are actually gated on. (A printed claim that CAN disagree with the logic it
# describes is the same true-but-shallow shape row 7 was repaired for. It is structurally
# prevented here, not asserted.)
#
# Gate on the JSON *type* first: `.product_paths[]?` also iterates an OBJECT's values, so a
# `{"a":"skills/"}` typo would silently run on those instead of failing closed. Only a non-empty
# ARRAY takes the read branch; an absent key (type "null") falls back to this repo's default
# tree; anything else leaves the list EMPTY, which check 1 turns into a ✗ in every mode.
PP_TYPE="$(jq -r '.product_paths | type' "$M" 2>/dev/null || echo null)"
# Why the list is unusable, in the manifest's own terms. The old fail-closed message said
# "present but empty or not a JSON array" for EVERY cause, including a sole `"/"` entry — which
# is present, non-empty AND well-typed, so the message named three things that were all false
# and the real fault (see pp_is_root below) went unnamed.
PP_BAD_WHY=""
if [ "$PP_TYPE" = array ] && PP_LIST="$(jq -r '.product_paths[]' "$M" 2>/dev/null)" && [ -n "$PP_LIST" ]; then
  PP_ENTRIES="$PP_LIST"
elif [ "$PP_TYPE" = null ]; then
  # absent key → this repo's default tree. Written as ENTRIES (not as a ready-made alternation)
  # so the default goes through the exact same escaping and matching path as a declared list —
  # a second hand-written form of the same list is how two copies drift apart.
  PP_ENTRIES='skills/
commands/
scripts/
.claude-plugin/'
else
  PP_ENTRIES=""   # present but not a non-empty array (object / string / empty array) → fail-closed
  if [ "$PP_TYPE" = array ]; then
    PP_BAD_WHY="it is a JSON array, but empty (or every entry is an empty string)"
  else
    PP_BAD_WHY="it is JSON type '$PP_TYPE', not a JSON array of path strings"
  fi
fi

# Normalise, then escape. Trailing slashes are stripped so `skills/`, `skills` and `skills//`
# are one entry; then EVERY ERE metachar is escaped (not just `.`, so an adopter path like
# `c++/` or `app(v2)/` can't reach grep -E raw and false-FAIL).
pp_norm()  { printf '%s' "$1" | sed -e 's#/*$##'; }
pp_regex() { pp_norm "$1" | sed -e 's#[][(){}.^$*+?|\\]#\\&#g'; }
# ROOT declarations. An entry that normalises to empty (a sole `/`) or to `.` (`.` or `./`) is
# a flat-layout adopter saying "the product tree IS this repo", and BOTH used to fail silently
# in opposite directions: `pp_regex(".")` gave `^\./`, which no `git diff --name-only` path can
# ever match (they are repo-relative and carry no `./` prefix), so the entire enforcement
# boundary vanished with no sound and checks 2/7/9 were off forever; a sole `/` normalised to
# the empty string and fell into the fail-closed arm above, which then blamed a manifest that
# is present, non-empty and well-typed. Neither is a manifest the adopter needs to fix — the
# intent is unambiguous — so both mean match-everything, and the report names them explicitly
# (a boundary that covers the whole tree is exactly the kind of fact a reader must not have to
# infer from a bare entry name).
pp_is_root() { _n="$(pp_norm "$1")"; [ -z "$_n" ] || [ "$_n" = "." ]; }

PP_DISPLAY=""; PP_MATCHED=""; PP_ROOT_NOTES=""
# `-c core.quotePath=false`: with git's DEFAULT quotePath, any path containing a non-ASCII byte
# comes back C-quoted — `skills/café.md` prints as `"skills/caf\303\251.md"`, whose first
# character is a double quote, so `^skills/` never matches. Enforcement would be silently off
# for that path AND the check-set line below would print `[none]` about a diff that plainly touched
# the product tree. Belongs on every `--name-only` read that feeds a path match; this is the
# only one in this gate, and a new one must carry it too.
CHANGED_FILES="$(git -c core.quotePath=false diff --name-only "$RANGE" 2>/dev/null || true)"
if [ -n "$PP_ENTRIES" ]; then
  PP_DISPLAY="$(printf '%s\n' "$PP_ENTRIES" | paste -sd' ' -)"
  # WHICH declared entries the diff touched, not just whether any did: the check-set line names them on every
  # run, so a stale or too-narrow product_paths is visible instead of silently under-firing.
  # Per-entry rather than one
  # `^(a|b|c)/` alternation because an alternation cannot say which arm matched; the union of
  # these tests is identical to that alternation by construction.
  while IFS= read -r _pp; do
    [ -n "$_pp" ] || continue
    if pp_is_root "$_pp"; then
      # Every changed path is inside the repo root, so "did the diff touch this entry?" is
      # exactly "is the diff non-empty?" — no regex can express that more honestly.
      PP_ROOT_NOTES="${PP_ROOT_NOTES:+$PP_ROOT_NOTES }$_pp"
      # an `if`, not `[ … ] && PP_MATCHED=…`: a trailing false AND-list leaves $? = 1 for
      # whatever reads it next (the hazard already written up at EV_SET below).
      if [ -n "$CHANGED_FILES" ]; then
        PP_MATCHED="${PP_MATCHED:+$PP_MATCHED }$_pp"
      fi
      continue
    fi
    # `grep -c … || true` then `-gt 0`, NEVER `grep -q`. `grep -q` exits at the FIRST match;
    # `printf` is then killed by SIGPIPE (141), and `set -o pipefail` makes 141 the PIPELINE's
    # status — so a MATCH reads as a non-match on any diff whose path list outruns the pipe
    # buffer (~64KB). Example: a diff whose FIRST path is the matching one (the match lands on
    # line 1 with the rest of the list unread) prints `touched by … [none]` and PASSES --
    # exactly the hole this row closes.
    # `grep -c` drains its input, so there is no early exit and no SIGPIPE. Check 2 below has
    # always used this idiom; the warning that said so was lost with an earlier rewrite of this
    # block, which is how `grep -q` got here.
    #
    # `(/|\$)` rather than a hard-appended `/`: an entry naming a FILE (`Makefile`) has to match
    # itself, or it silently matches nothing forever — while a directory entry must still match
    # only its CONTENTS, so `skills` must not match `skills-old/x.md`.
    if [ "$(printf '%s\n' "$CHANGED_FILES" | grep -cE "^$(pp_regex "$_pp")(/|\$)" || true)" -gt 0 ]; then
      PP_MATCHED="${PP_MATCHED:+$PP_MATCHED }$_pp"
    fi
  done <<PP_EOF
$PP_ENTRIES
PP_EOF
fi
DIFF_TOUCHES_PRODUCT=0
if [ -n "$PP_MATCHED" ]; then DIFF_TOUCHES_PRODUCT=1; fi

# --- which check-set this mode runs, and why ---------------------------------------------
# ONE table, read by the rows below AND by the report printed right after it.
#
#   1 product-tree change    — a MODE PRECONDITION (task/phase), never an any-branch obligation
#   2 CHANGELOG [Unreleased] — any branch whose diff touches product_paths (and every phase close)
#   3 spec · 4 plan · 5 journal · 6 ROADMAP — all four presuppose a phase exists
#   7 test-evidence          — same trigger as 2
#   9 rationale              — rides with 7. It is the argument for 7's OWN input list, so
#                              running it where 7 does not run would check a key nothing
#                              consumed on that run.
#   8 declared invariants    — EVERY branch, always (each one is a property
#                              of the working tree and cheap to run, and at least
#                              one — no-icloud-conflict-copies — guards an artifact that appears
#                              with nobody editing anything, so a docs-only branch is exactly
#                              where it must fire). Deliberately NOT gated on product_paths.
RUN_PRODUCT_TREE=0; RUN_CHANGELOG=0; RUN_PHASE_DOCS=0; RUN_JOURNAL=0; RUN_ROADMAP=0; RUN_EVIDENCE=0; RUN_AC=0
RUN_DIVERGENCE=0
RUN_CLOSURE_DECL=0
RUN_EXPERIMENT_GATE=0
RUN_EXEC_CONTRACT=0
RUN_APPROVAL_CARD=0
RUN_PR_EVIDENCE=0
RUN_SIDELINES=0
RUN_UI_MOCK=0
RUN_STORY_SMOKE=0
SKIP_WHY=""

# 13 is armed by the MANIFEST KEY, read HERE where the check-set line is computed -- the
# same placement as row 12 and deliberately NOT row 11's. Row 11 reads its key inside the check,
# so an unarmed adopter gets an `ok` line that is indistinguishable from a pass; this file's own
# comment at row 11 records that a later session copied that shape as precedent and that the
# comment it copied was false. Reading the key at the check-set is what makes "not
# configured" print as SKIPPED instead of vanishing.
#
# It runs in BOTH task and phase, checking DIFFERENT things -- see the row itself. The split is
# load-bearing rather than a cost optimisation: if `phase`'s empty-untriaged rule also ran on the
# push path, capturing one line would block the next push until it was routed, and a capture step
# that costs a push is a capture step nobody performs.
SL_QUEUE="$(g sidelines)"
SL_ARMED=0
[ -n "$SL_QUEUE" ] && SL_ARMED=1
case "$MODE" in
  phase)
    RUN_PRODUCT_TREE=1; RUN_CHANGELOG=1; RUN_PHASE_DOCS=1; RUN_JOURNAL=1; RUN_ROADMAP=1; RUN_EVIDENCE=1; RUN_AC=1
    RUN_DIVERGENCE=1
    # 11 is PHASE-ONLY, and not for cost. What a phase closes is only knowable when it is
    # closing: a phase's first task cannot know what the phase will close, so running this on
    # the push path would demand an answer that does not exist yet. It must never be on that path.
    RUN_CLOSURE_DECL=1
    # 12 is armed by the POLICY, not by the mode -- deliberately unlike row 11 directly above,
    # whose flag is mode-only and whose comment claimed manifest-arming it does not have.
    # Reading the key here, where the check-set line is computed, is what makes `off` visible as
    # SKIPPED rather than invisible.
    EG_POLICY="$(g experiment_gate)"
    case "$EG_POLICY" in
      required|ask) RUN_EXPERIMENT_GATE=1 ;;
      *)            RUN_EXPERIMENT_GATE=0 ;;
    esac
    # 16 exec-contract: PHASE-ONLY, armed by the POLICY and read HERE (row 12's placement,
    # not row 11's) so `off` prints as SKIPPED rather than vanishing. Unlike 12 there is no `ask`:
    # only the exact value `required` arms it, and anything else -- unset, a typo, or `ask` copied
    # from experiment-gate -- is off, and is listed as such.
    EC_POLICY="$(g exec_contract)"
    case "$EC_POLICY" in
      required) RUN_EXEC_CONTRACT=1 ;;
      *)        RUN_EXEC_CONTRACT=0 ;;
    esac
    # 17 approval-card: PHASE-ONLY, armed by the POLICY and read HERE (row 12/16's placement,
    # not row 11's) so an adopter without the evidence-spine store prints as SKIPPED rather than
    # vanishing. Like 16 there is no `ask`: only the exact value `required` arms it, and anything
    # else -- unset, a typo, or `ask` copied from experiment-gate -- is off, and is listed as such.
    DC_POLICY="$(g decision_cards)"
    case "$DC_POLICY" in
      required) RUN_APPROVAL_CARD=1 ;;
      *)        RUN_APPROVAL_CARD=0 ;;
    esac
    # 18 pr-evidence: PHASE-ONLY, armed by the MANIFEST KEY `pr_evidence` and read HERE (row 12/16/17's
    # placement) so an unarmed repo prints SKIPPED on the check-set line, never an `ok` that looks like a pass.
    # Only absent / null / false are a deliberate disarm (printed as SKIPPED).
    # ANY present value other than null/false arms it (true, a number, an array, "", a string): a
    # misconfigured value must reach the script, which judges it and exits 3 -- never print SKIPPED.
    PE_ARM="$(jq -r 'if (has("pr_evidence") and .pr_evidence != null and .pr_evidence != false) then "1" else "0" end' "$M" 2>/dev/null)" || PE_ARM=1   # a jq failure arms it: the script then exits 3, never a clean SKIPPED
    [ "$PE_ARM" = 1 ] && RUN_PR_EVIDENCE=1
    RUN_SIDELINES="$SL_ARMED"
    # 14 ui-mock-contract: PHASE-ONLY, armed by `ui_change:true` and read HERE (row 12/13's
    # placement, not row 11's) so an unarmed non-UI phase prints as SKIPPED, never vanishes. A phase
    # that does not change UI does not declare the key and is not asked for a mock. The machine
    # verifies a mock LINK + a checked confirm box are present; it cannot verify the user actually
    # confirmed — that half is a human marker, stated in the row and in the output.
    [ "$(g ui_change)" = "true" ] && RUN_UI_MOCK=1
    # 15 story-driven-smoke: PHASE-ONLY, armed by `smoke_a_glob` (a project that configures a
    # Track A manual smoke). A project with no Track A smoke is not asked to story-drive one. It
    # verifies every user-story AC id is NAMED in the Track A file; it cannot verify the step walked
    # the UI correctly — the human smoke run does that.
    [ -n "$(g smoke_a_glob)" ] && RUN_STORY_SMOKE=1
    # Built from EMPTY, one `if` per off-check (never `[ … ] && VAR=`, which this repo measured as a
    # set -e abort), joined with "; ". "nothing skipped" is the fallback ONLY when nothing is off --
    # an earlier version led with it and then appended "; 14 is off", so the line claimed both
    # "nothing skipped" and "14 skipped" at once (caught in review). Each reason keeps its full text;
    # the old `${SKIP_WHY%% —*}` trim silently dropped the prior reason's tail.
    SKIP_WHY=""
    if [ "$RUN_EXPERIMENT_GATE" = 0 ]; then
      SKIP_WHY="12 is off: experiment_gate is ${EG_POLICY:-<unset>} — an adopter who has not configured it is not failed by it, and this line is why \"off\" and \"this gate has no check 12\" do not look the same"
    fi
    if [ "$RUN_SIDELINES" = 0 ]; then
      SKIP_WHY="${SKIP_WHY:+$SKIP_WHY; }13 is off: no \`sidelines\` key in the manifest — an adopter who has not configured a side-discovery queue is not failed by it, and this line is why \"off\" and \"this gate has no check 13\" do not look the same"
    fi
    if [ "$RUN_UI_MOCK" = 0 ]; then
      SKIP_WHY="${SKIP_WHY:+$SKIP_WHY; }14 is off: no \`ui_change:true\` in the manifest, so this non-UI phase is not asked for a confirmed-mock link (\"off\" and \"this gate has no check 14\" must not look the same)"
    fi
    if [ "$RUN_STORY_SMOKE" = 0 ]; then
      SKIP_WHY="${SKIP_WHY:+$SKIP_WHY; }15 is off: no \`smoke_a_glob\` in the manifest, so a project with no Track A smoke is not asked to story-drive it"
    fi
    if [ "$RUN_EXEC_CONTRACT" = 0 ]; then
      SKIP_WHY="${SKIP_WHY:+$SKIP_WHY; }16 is off: exec_contract is ${EC_POLICY:-<unset>} (only \`required\` arms it) — an adopter who has not configured it is not failed by it, and this line is why \"off\" and \"this gate has no check 16\" do not look the same"
    fi
    if [ "$RUN_APPROVAL_CARD" = 0 ]; then
      SKIP_WHY="${SKIP_WHY:+$SKIP_WHY; }17 is off: decision_cards is ${DC_POLICY:-<unset>} (only \`required\` arms it) — an adopter without the evidence-spine card store is not failed by it, and this line is why \"off\" and \"this gate has no check 17\" do not look the same"
    fi
    if [ "$RUN_PR_EVIDENCE" = 0 ]; then
      SKIP_WHY="${SKIP_WHY:+$SKIP_WHY; }18 is off: no \`pr_evidence\` string in the manifest — a repo that has not armed the PR evidence gate is not failed by it, and this line is why \"off\" and \"this gate has no check 18\" do not look the same"
    fi
    if [ -z "$SKIP_WHY" ]; then
      SKIP_WHY="nothing skipped — phase close runs every declared check"
    fi
    ;;
  task)
    RUN_PRODUCT_TREE=1; RUN_JOURNAL=1; RUN_EVIDENCE=1; RUN_AC=1
    # 13 runs here too, but it is a DIFFERENT question in this mode: well-formedness only, and a
    # missing queue file is fine. See the row. Putting phase-mode's empty-untriaged rule on the
    # push path would make capturing one line block the next push, which is the one cost this
    # design cannot pay.
    RUN_SIDELINES="$SL_ARMED"
    # 9b stays OFF here, and the reason is not its cost. `task` is what the PRE-PUSH hook
    # runs, and git opens the connection and negotiates refs BEFORE it runs pre-push -- so the
    # hook's whole duration is idle time on an already-open socket. A slow enough hook -- 9b takes
    # minutes on a diff touching the pinned hook -- gets the push killed by the remote:
    # `Connection to github.com closed by remote host` / rc 141 (SIGPIPE), over SSH and
    # HTTPS alike. Reasoning about SLOWNESS alone misses it: the effect on
    # the diffs it actually fires for is not a slow push but an IMPOSSIBLE one -- and a gate that
    # cannot be satisfied is worse than a slow one, because the only way past it is the
    # `--no-verify` no gate should be designed toward.
    # Coverage is unchanged: 9b runs in `phase` (the pre-merge gate, invoked by hand with no
    # socket held open).
    SKIP_WHY="2/3/4/6 are phase-close artifacts one cadence task does not produce — \`close-gate.sh phase $PHASE\` checks them before the merge; 9b is held off the push path and runs at phase close when the differential harness is in the tree"
    ;;
  diff)
    if [ "$DIFF_TOUCHES_PRODUCT" = 1 ]; then
      RUN_CHANGELOG=1; RUN_EVIDENCE=1
      SKIP_WHY="1/3/4/5/6 each need a phase (product-tree precondition, spec, plan, journal FACT, ROADMAP row) and this branch has none"
    elif [ -z "$PP_ENTRIES" ]; then
      # A DIFFERENT cause, and it must not be reported as the one below. "nothing matched" sends
      # the reader to audit their own diff; "nothing COULD match" sends them to the manifest,
      # which is where the fault actually is. The row below fails closed and names it.
      SKIP_WHY="1/3/4/5/6 each need a phase and this branch has none; 2/7/9 did not fire because product_paths is UNUSABLE (✗ below), so nothing could have matched it — this is NOT a statement about what this diff touched"
    else
      SKIP_WHY="1/3/4/5/6 each need a phase and this branch has none; 2/7/9 did not fire because this diff touches NONE of the declared product_paths — if that is wrong, the declared list below is stale, which is the failure this line exists to make visible"
    fi
    ;;
esac

# Declared-invariant COUNT, read here rather than at check 8 because the check-set label below
# has to state it. `8(invariants)` printed unqualified even when the manifest declares
# `invariants: []` and the very next line says it is skipping the run — a label that reads as
# "the invariants ran" when there are none to run. Display only; check 8 does its own reads and
# its own fail-closed handling of a malformed value.
INV_DECLARED="$(jq -r 'if (.invariants|type)=="array" then (.invariants|length|tostring) elif has("invariants") then "malformed" else "0" end' "$M" 2>/dev/null || echo unknown)"
[ -n "$INV_DECLARED" ] || INV_DECLARED=unknown

# skip-escape-hatch: an exempt_* flag is only legit if a 'SKIP: <reason>' line is in the newest journal.
JD="$(g retention.journal_dir)"; JD="${JD:-docs/journal.d}"
# `|| true` on BOTH the pipeline and the assignment: with no *.md fragment (brand-new phase, or
# the dir absent), the glob doesn't expand, `ls` exits non-zero, and under `pipefail` the pipeline
# reports that — an unguarded `J="$(...)"` under `set -e` would then kill the script silently,
# before any ✗ row prints, on the exact "journal not written yet" case the gate must report.
newest_journal() { ls -t "$JD"/*.md 2>/dev/null | head -1 || true; }
# Prefer the fragment that NAMES this phase over the merely-newest one. `ls -t` is an mtime
# proxy for "the fragment this phase wrote", and it is wrong whenever a fragment from another
# phase is newer — a leftover, a parallel branch, or a sync-daemon re-touch. When that happens the
# FACT-field and Plan-deviations rows below are judged against the WRONG file, which can both
# false-FAIL a correct phase and false-PASS an incomplete one. Fragments are named
# `<date>-phase-<PHASE>-<slug>.md`, so identity is available; use it, and keep `ls -t` only as
# the fallback for projects whose fragments predate that convention.
# Within ONE phase's fragments, take the LAST BY NAME — not `head -1` (which took the
# earliest, so a phase that wrote a stub early and its real FACT entry later was judged on
# the stub) and deliberately not `ls -t`. Fragments are `<date>-phase-<id>-<slug>.md`, so the
# name already carries the ordering, and a name is something a background sync daemon cannot
# rewrite. Using mtime to order a phase's own fragments would reintroduce exactly the
# dependence this gate is being cured of.
phase_journal() { ls "$JD"/*phase-"$PHASE"-*.md 2>/dev/null | tail -1 || true; }
J="$(phase_journal || true)"
# FALLBACK IS NOT A SUBSTITUTE. If the phase has no fragment of its own, `ls -t` picks the
# newest fragment belonging to some OTHER phase, and every row below then judges that file —
# printing ✓ FACT / ✓ Plan-deviations for a phase that wrote no journal at all. The fallback
# exists only for repos whose fragments predate the `-phase-<id>-` naming convention, so it
# is allowed ONLY when no fragment in the directory carries that convention at all. Anything
# else is a missing journal, and must be reported as one.
# After the mandated milestone-close drain the fragment is GONE from $JD by design
# (`references/retention.md`: "the hot directory drains to zero"), so this row used to demand an
# artifact another mandated step deletes, and said "write this phase's FACT entry" about an entry
# that was written and archived.
#
# It is not only a close-time annoyance: this row runs in TASK mode too, and the pre-push hook runs
# task mode on every push of a feat/phase-* branch — so a drained branch could not be pushed at all,
# while the Stop hook kept advising the operator to run the command that could not pass.
#
# THIS BLOCK MUST STAY ABOVE THE JFALLBACK BLOCK BELOW. That fallback fires exactly when no
# `*phase-*.md` exists in $JD, which is precisely the post-drain state; placed after it, `J` would
# already hold whatever file happened to be newest by mtime and this lookup would never run on the
# case it exists for. A leftover draft — or an iCloud `" 2"` phantom copy — would then be judged
# instead, and the rows would print green about a file belonging to nothing.
AD="$(g retention.archive_dir)"; AD="${AD:-docs/archive}"
JARCHIVE=""; JSLICE=""; JFENCED=""
# The SLICE, never the whole file: from this phase's sentinel to the line before the next one
# (or EOF when it is the last). A whole-file read would let ANOTHER phase's complete FACT
# fields turn these rows green — the same "FALLBACK IS NOT A SUBSTITUTE" failure documented
# above, arriving through a different door. The `[-.]` accepts the slugless fragment name too.
#
# A SENTINEL IS A POSITION, NOT A STRING. Scanning for the literal marker cannot tell a fragment
# boundary written by `drain_journal` from a line that merely QUOTES that format — a code block in
# some other phase's archived entry showing what a sentinel looks like, and naming this phase while
# it does so, redirected the slice and printed `✓ journal FACT entry read from the archived slice`
# over that other phase's content. Measured end-to-end as exit 0 / `close-gate PASS` for a phase
# that wrote no journal at all. So a line counts as a boundary only when BOTH hold — not either:
#   (a) it is outside a fenced code block, and
#   (b) it is preceded by a blank line, or is the first line of the file.
# Both are faithful to the writer rather than defensive guesses: `drain_journal` emits
# `printf '\n<!-- fragment: %s -->\n'`, so a genuine sentinel always has a blank line above it and
# is never inside a fence.
#
# THE FENCE TRACKER IS MATCHED, NOT COUNTED. Toggling one flag on `^(```|~~~)` is wrong:
# in markdown a block opened with ``` is closed only by
# ```, and a `~~~` line inside it is literal content. So a single ``` block quoting a `~~~` line
# would invert the flag for the REST OF THE FILE, with both directions reachable on the
# real gate — the phase's own genuine sentinel becoming invisible (`✗ write this phase's FACT
# entry`, and because row 5 runs in task mode, an unpushable branch), and a neighbouring phase
# collecting someone else's FACT fields for a `close-gate PASS`. A parity counter is a claim
# wider than its mechanism; the mechanism has to be delimiter identity.
#
# A delimiter MATCHER — remember the opening run's character and
# length, close only on the same character, at least as long, with nothing but whitespace after it
# — is still a claim wider than its mechanism if it is FILE-scoped, because the
# writer is FRAGMENT-scoped. `drain_journal` concatenates
# independently-authored fragments, so one fragment's unterminated fence is closed by a LATER
# fragment's ordinary opener, and every genuine sentinel in between is marked as fenced.
#
# WHAT THIS PARSER CLAIMS, AND IT IS THE ONLY THING IT CLAIMS: **every ambiguity costs a FAIL,
# never a PASS.** It is not a markdown parser and does not pretend to be one. Three rules, each
# chosen because its error direction is fail-safe:
#
#   1. A boundary is accepted only when the fence state is CLOSED at it. An unterminated fence is
#      therefore NOT discarded — it propagates, and every following boundary in that archive stops
#      being readable. That is a loud, diagnosable false FAIL (exit 2 below names the archive), not
#      a silent misread. The alternative — discarding an open fence at each candidate — is exactly
#      what lets a fence containing TWO quoted sentinels have its second one accepted, which is a
#      false PASS. Between an unreadable archive and a forged one, this gate takes unreadable.
#   2. A slice ENDS at any candidate sentinel line, fenced or not. Ending early can only make the
#      gate demand more; running long is how one phase collects another's FACT fields. This is what
#      kills the second direction outright rather than by parsing correctly.
#   3. A sentinel-shaped line naming this phase that was rejected as fenced is REPORTED (exit 2),
#      not swallowed. The message is neutral about which case it is — a genuinely quoted example,
#      or a real boundary hidden behind an unclosed fence upstream — because the gate cannot tell,
#      and saying which would be the same over-claim again.
#
# DECLARED LIMITS: fences are recognised at column 1 only (no leading-space indent), backticks and
# tildes only; an unterminated fence costs every boundary after it in that archive, loudly.
#
# The FILE SELECTION below runs through this same function, deliberately: a plain `grep -qE`
# would have the identical blind spot one layer up, so a quoted sentinel could point the gate at the wrong
# archive file entirely. Selection succeeds only when the slicer itself reports a genuine boundary
# for this phase (its exit status), NOT when the slice is merely non-empty — a real fragment with
# an empty body must still select its file, so the FACT rows below report the missing entry instead
# of the gate reporting a missing journal.
journal_slice() {
  awk -v pat="phase-$2" '
    # The length of the delimiter run this line opens with, or 0 if it is not a fence line.
    function frun(s) { if (match(s, /^(`+|~+)/) && RLENGTH >= 3) return RLENGTH; return 0 }
    # A closer for an open <ch>-fence of length <ln>: same character, at least as long, and
    # NOTHING but whitespace after it -- a bare delimiter run closes, and a run carrying a language
    # tag after it is content and an opener, not a closer. (The two forms are not spelled out with
    # literal backtick runs on purpose: the adopter-facing reference embeds this program inside a
    # markdown fence, and a triple run here ends that fence early. Measured: one such line cut the
    # extracted gate from 79,554 bytes to 9,504 -- 88% of it -- with nothing reporting a problem.)
    function fclose(s, ch, ln,   r) {
      r = frun(s)
      if (!r || substr(s, 1, 1) != ch || r < ln) return 0
      return (substr(s, r + 1) ~ /^[[:space:]]*$/)
    }
    # The payload of an ACCEPTED sentinel line: what sits between the opener and the ` -->`
    # terminator. Returns "" for the two shapes the grammar calls malformed -- an empty or
    # all-whitespace payload, and a comment with no terminator on its line -- so one return value
    # means "do not use this", and the caller decides how loudly to say so.
    function fpay(s,   t, i) {
      t = substr(s, length(PFX) + 1)
      i = index(t, " -->")
      if (i == 0) return ""
      t = substr(t, 1, i - 1)
      if (t ~ /^[[:space:]]*$/) return ""
      # WHITESPACE INSIDE THE PAYLOAD IS MALFORMED, which the grammar above has always said and
      # this function did not check. A payload names a PATH; a space in it means the line is not
      # the thing it looks like, and scoring it anyway hands the phase-name test a token nobody
      # wrote. Derived from a census of existing markers, the way the rest of this grammar was:
      # none has whitespace in the payload, so enforcing the stated rule refuses
      # nothing that exists. Returning "" routes it to the same loud failure as an empty payload.
      if (t ~ /[[:space:]]/) return ""
      return t
    }
    BEGIN { PFX = "<!-- fragment: "; fopen = 0; prevblank = 1; inb = 0; found = 0; fenced = 0
            printed = 0; malformed = 0 }
    {
      if (prevblank == 1 && $0 ~ /^<!-- fragment: /) {
        k = index($0, pat)
        after = (k > 0) ? substr($0, k + length(pat), 1) : ""
        nm = (k > 0 && (after == "-" || after == ".")) ? 1 : 0
        if (fopen == 0) {
          # ACCEPTED boundary. It both ends the previous slice and opens this one; the sentinel
          # line itself is never body.
          #
          # PAYLOAD MODE, and it is inert unless asked for: with -v emit=payload the caller gets
          # the markers themselves rather than the slice belonging to one phase.
          #
          # THE REASON IS FAIL-LOUD, not reach. A caller can already ask "is there a boundary for
          # this phase" with the exit status above, and measurement says that answer is right for
          # every marker in this archive today. What it CANNOT do is tell a malformed marker from
          # an absent one: a sentinel line with an empty payload exits 1 up there, which a caller
          # reads as "this file holds nothing for you" -- a fail-OPEN reading of the one shape the
          # grammar wants to fail loudly. Code 3 below is where that distinction lives.
          #
          # It also moves the NAME test to the caller, which already owns one, so a payload ending
          # AT the phase name parses -- the substring rule above needs a following `-` or `.`.
          # Stated rather than implied: that form is not load-bearing today. Such lines in
          # this archive sit directly beneath a full-path marker naming the same fragment, with no
          # blank line above them, so none of them is a boundary and the exit status misses
          # nothing. The grammar accepts the form; no archived evidence depends on it.
          #
          # Malformedness is judged HERE and only for accepted boundaries: a sentinel quoted inside
          # a fence is not a marker, so a malformed quoted example must fail no scan.
          if (emit == "payload") {
            p = fpay($0)
            if (p == "") malformed = 1
            else { print p; printed = 1 }
            prevblank = 0
            next
          }
          inb = nm
          if (nm) found = 1
          prevblank = 0
          next
        }
        # REJECTED — sentinel-shaped, but inside a fence. Rule 2: it still ENDS the open slice,
        # so no slice can ever reach into the next fragment. Rule 3: if it names this phase, say
        # so rather than dropping it silently. The line then falls through as ordinary body.
        if (nm) fenced = 1
        inb = 0
      }
      if (fopen == 0) { r = frun($0); if (r) { fopen = 1; fchar = substr($0, 1, 1); flen = r } }
      else if (fclose($0, fchar, flen)) fopen = 0
      if (inb) print
      prevblank = ($0 ~ /^[[:space:]]*$/) ? 1 : 0
    }
    # Slice mode: 0 a boundary for this phase was found, 1 none was, 2 one naming it was rejected
    # as fenced. Payload mode keeps the same error DIRECTION and adds one code rather than reusing
    # a quieter one: 3 means a malformed marker was seen, and it outranks having printed others,
    # because the whole point of the grammar is that fail-loud stays reachable.
    END { if (emit == "payload") exit(malformed ? 3 : (printed ? 0 : 1))
          exit(found ? 0 : (fenced ? 2 : 1)) }
  ' "$1"
}
if [ -z "$J" ]; then
  for _a in "$AD"/journal/*.md; do
    [ -f "$_a" ] || continue
    _js="$(mktemp)" || { echo "✗ mktemp failed"; exit 1; }
    journal_slice "$_a" "$PHASE" > "$_js" && _jrc=0 || _jrc=$?
    if [ "$_jrc" -eq 0 ]; then
      JARCHIVE="$_a"; JSLICE="$_js"; J="$JSLICE"; break
    fi
    # exit 2: a line naming this phase exists in that archive but sits inside a code fence. Kept
    # for the ✗ row below so the operator is told WHERE to look instead of being told the entry
    # does not exist — the two are very different repairs.
    [ "$_jrc" -eq 2 ] && JFENCED="${JFENCED:-$_a}"
    rm -f "$_js"
  done
fi

JFALLBACK=0
# `*phase-*` (no trailing `-*`): a slugless `<date>-phase-<id>.md` still USES the
# convention, and requiring a slug sent it to the fallback the narrowing exists to stop.
#
# This is deliberately the OPPOSITE strictness of close-gate-prepush.sh's branch-name
# check. A journal filename is an ARTIFACT this gate is looking for, not an input it parses —
# being strict here would reject a file that exists and is correct, and push the gate onto the
# cross-phase fallback below, which judges some OTHER phase's fragment. A branch name, by
# contrast, IS an input the gate parses to decide what to check, so an ambiguous one silently
# produces the WRONG check; rejecting it there costs the pusher one `git branch -m` and is
# caught before any work runs.
#
# Strictness is cheap on the input side and expensive on the artifact side.
if [ -z "$J" ] && ! ls "$JD"/*phase-*.md >/dev/null 2>&1; then
  J="$(newest_journal || true)"
  [ -n "$J" ] && JFALLBACK=1
fi
skip_logged() { [ -n "$J" ] && grep -qE '^[[:space:]]*SKIP:' "$J" 2>/dev/null; }

echo "── close-gate $MODE${PHASE:+ $PHASE} (gitignored-docs mode) ──"

# EVERY run says which check-set it ran and why anything was skipped — there is no path
# out of this script that exits 0 in silence. The documented GitHub-Actions pathology is the
# reason: a required check skipped by a filter is indistinguishable from one that passed, and
# the field's fix is to always run and filter INSIDE. Without this, diff mode would reproduce that
# silent-degrade class on exactly the branches it newly covers.
#
# The labels are derived from the SAME RUN_* flags that gate the rows — there is no second list
# to keep in sync.
#
# That only holds while every row branches on those flags: rows gated on
# `[ "$MODE" = phase ]` while only this printer reads RUN_PHASE_DOCS / RUN_ROADMAP would make those
# variables the second list, and a mutant making the printer claim a row ran in a mode where it
# does not would survive the entire suite. The rows
# below branch on the same flags, so a mutation here changes behaviour and gets caught.
# Keep it that way: a row gated on $MODE directly re-creates the divergence.
CS_RAN=""; CS_SKIPPED=""
cs() { if [ "$1" = 1 ]; then CS_RAN="${CS_RAN:+$CS_RAN }$2"; else CS_SKIPPED="${CS_SKIPPED:+$CS_SKIPPED }$2"; fi; }
cs "$RUN_PRODUCT_TREE" "1(product-tree)"
cs "$RUN_CHANGELOG"    "2(CHANGELOG)"
cs "$RUN_PHASE_DOCS"   "3(spec)"
cs "$RUN_PHASE_DOCS"   "4(plan)"
cs "$RUN_JOURNAL"      "5(journal)"
cs "$RUN_ROADMAP"      "6(ROADMAP)"
cs "$RUN_EVIDENCE"     "7(test-evidence)"
cs 1                   "8(invariants:$INV_DECLARED)"
cs "$RUN_EVIDENCE"     "9(rationale)"
# Reads the SAME flag the row branches on. Writing `[ "$MODE" = phase ]` in either place would
# recreate exactly the second list this printer's own header (above) records two mutants escaping
# through.
cs "$RUN_DIVERGENCE"   "9b(divergence-records)"
cs "$RUN_AC"           "10(ac-oracle-binding)"
# Reads the SAME flag the row branches on, for the reason 9b records one line up.
cs "$RUN_CLOSURE_DECL" "11(closure-declaration)"
cs "$RUN_EXPERIMENT_GATE" "12(experiment-gate)"
cs "$RUN_SIDELINES" "13(sidelines)"
cs "$RUN_UI_MOCK"      "14(ui-mock-contract)"
cs "$RUN_STORY_SMOKE"  "15(story-driven-smoke)"
cs "$RUN_EXEC_CONTRACT" "16(exec-contract)"
cs "$RUN_APPROVAL_CARD" "17(approval-card)"
cs "$RUN_PR_EVIDENCE" "18(pr-evidence)"
echo "check-set ($MODE): running ${CS_RAN:-none}"
echo "check-set ($MODE): skipped ${CS_SKIPPED:-none} — $SKIP_WHY"
echo "check-set ($MODE): product_paths declared [${PP_DISPLAY:-<none: unusable product_paths>}] · touched by $RANGE [${PP_MATCHED:-none}]"
# Printed as its OWN line, not folded into the entry name above: a declared entry that covers
# the WHOLE tree is the widest possible enforcement boundary, and a reader must not have to
# infer that from a bare `.` in a bracketed list.
# (an `if`, not `[ … ] && echo`: a trailing false AND-list leaves $? = 1, which the next
# construct to read it would misinterpret — the hazard already written up at EV_SET below.)
if [ -n "$PP_ROOT_NOTES" ]; then
  echo "check-set ($MODE): product_paths entr(y/ies) [$PP_ROOT_NOTES] name the repo root, so each matches EVERY path in the diff (flat-layout declaration)"
fi

# 1. the phase's diff touched the product tree (content check, not commit verb).
#    The old `feat|fix` commit-verb test was a proxy: the deliverable here IS markdown under
#    skills/**, so a legit refactor-only phase (e.g. a skill-content-only phase) had to be mislabeled
#    `feat` to pass. Path-based asks the real question — did this phase change the product — so a
#    meta-only README typo correctly fails while an honest `refactor(skill):` passes. Paths are
#    manifest-driven (.product_paths[]) so an adopter with a different tree sets their own; an
#    absent key falls back to this repo's default, a malformed key fails closed.
#    The list itself, its escaping, and the per-entry match are resolved ABOVE because
#    they are now also the trigger for checks 2/7/9; this row only reports the answer.
#
#    This row is a MODE PRECONDITION (task/phase), not an any-branch obligation — a
#    `chore/` branch is not required to ship a product change, it is only required to declare
#    one properly when it does. Hence the RUN_PRODUCT_TREE gate.
if [ -z "$PP_ENTRIES" ]; then
  # Fail-closed in EVERY mode, `diff` included, and that is not merely tidiness: product_paths
  # is no longer just this row's input, it is the diff TRIGGER. An unusable list would otherwise
  # switch checks 2/7/9 silently OFF on a non-phase branch rather than failing one row loudly —
  # the enforcement boundary disappearing without a sound.
  #
  # The message names the ACTUAL cause ($PP_BAD_WHY) rather than reciting all three possible
  # ones. A sole `"/"` used to land here and be told it was "present but empty or not a JSON
  # array" — three claims, all false, about a manifest that needed no fixing at all; that entry
  # is now a root declaration (pp_is_root) and never reaches this arm.
  bad "product_paths in $M is unusable — $PP_BAD_WHY; it must be a non-empty JSON array of path strings. It is also the diff trigger for checks 2/7/9, so the check-set line above cannot be trusted either."
elif [ "$RUN_PRODUCT_TREE" = 1 ]; then
  if [ "$DIFF_TOUCHES_PRODUCT" = 1 ]; then
    ok "phase diff touches the product tree ($RANGE): $PP_MATCHED" product_diff
  else
    bad "no product-tree change in $RANGE — a phase must ship a product change (paths: ${PP_DISPLAY})" product_diff
  fi
fi

# 2. CHANGELOG.md [Unreleased] touched in range (tracked → git check).
#
# This is a PHASE-CLOSE artifact: one cadence task does not produce it, so `task` mode
# skips it. It has a second trigger — ANY branch whose
# diff touches the declared product tree. Without it, user-visible skill changes could ship
# from a `chore/…` branch with no CHANGELOG entry while a gate that only
# looked at branch NAMES said nothing. What obliges a changelog entry is changing the product, not being
# on a particular branch.
if [ "$RUN_CHANGELOG" = 1 ]; then
if [ "$(g exempt_changelog)" = true ]; then
  # The SKIP: line lives in the phase's journal fragment, so the exemption can only be AUDITED
  # that way where a phase exists. On a non-phase branch there is no fragment to carry one, and
  # demanding one there would turn a deliberate, manifest-declared, PR-reviewed exemption into
  # an unsatisfiable block on every non-phase push. The ✓ therefore says exactly what was
  # checked — the manifest flag, and nothing about a justification — instead of implying an
  # audit that did not happen.
  #
  # This ✓ used to add "no phase journal exists on this branch", which it INFERRED from
  # MODE=diff and never looked for. A phase fragment can perfectly well sit in the journal dir
  # on a non-phase branch, so that clause was a claim the row had no mechanism behind — the
  # same true-but-shallow shape row 7 was repaired for, in the message that was supposed to be
  # the narrow one. Deliberately NOT fixed by adding a journal lookup: the row's job is the
  # manifest flag, and a second mechanism would widen the claim rather than narrow it.
  if [ "$MODE" = diff ]; then
    ok "changelog exempt (manifest exempt_changelog=true) — no justification was checked" changelog
  else
    skip_logged && ok "changelog exempt (SKIP: logged)" || bad "exempt_changelog=true but no 'SKIP:' line in newest journal"
  fi
elif [ "$(printf '%s\n' "$CHANGED_FILES" | grep -cE '^CHANGELOG\.md$' || true)" -gt 0 ]; then
  ok "CHANGELOG.md touched in range" changelog
else bad "CHANGELOG.md not touched in $RANGE (add an [Unreleased] entry, or set exempt_changelog + SKIP:)"; fi
fi  # end check 2

# 3 + 4 are PHASE-CLOSE artifacts: the spec + plan docs. A single cadence task does not
# produce them, and a branch with no phase has no phase for them to describe, so only `phase`
# mode requires them.
#
# Gated on RUN_PHASE_DOCS, NOT on `[ "$MODE" = phase ]`. The two were equivalent by
# coincidence, which made RUN_PHASE_DOCS a printer-only variable — a second list, and the
# mutant that set it in `diff` mode made the check-set line claim rows 3+4 ran while they did
# not, surviving the whole suite. One flag, read by both.
if [ "$RUN_PHASE_DOCS" = 1 ]; then
# 3 + 4. spec + plan docs exist for the phase. They are matched as LOCAL files on disk, by path
# glob, and not from the commit range — which is what lets a task-mode run gate them before they
# are committed. The parenthetical here used to give the reason as:
# > LOCAL files — docs/ is gitignored
# Retired by p39: docs/ is tracked. This gate dialect needs the glob either way.
if [ "$(g exempt_docs)" = true ]; then
  skip_logged && ok "spec/plan exempt (SKIP: logged)" || bad "exempt_docs=true but no 'SKIP:' line in newest journal"
else
  SPEC="$(g phase_docs_glob)"; PLAN="$(g plan_glob)"
  { [ -n "$SPEC" ] && glob_exists "$SPEC"; } && ok "spec doc exists ($SPEC)" || bad "no spec doc matching '$SPEC'"
  { [ -n "$PLAN" ] && glob_exists "$PLAN"; } && ok "plan doc exists ($PLAN)" || bad "no plan doc matching '$PLAN'"
fi
fi  # end phase-only (checks 3-4)

# 5. newest journal.d fragment: exists + fresh-vs-branch-point + FACT fields + Plan-deviations.
#    task AND phase: every pushed task owes a FACT entry. `diff` mode skips it — a branch
#    with no phase has no fragment to look for, and the fallback below would then judge some
#    OTHER phase's fragment, printing ✓ rows for work this branch never did.
if [ "$RUN_JOURNAL" != 1 ]; then
  :
elif [ -z "$J" ]; then
  bad "no journal fragment matching '*phase-$PHASE-*.md' under $JD/, and no archived slice for it under $AD/journal/ — write this phase's FACT entry" journal
  # Two very different repairs share that one ✗, so name the second one when it applies: a line
  # that DOES name this phase was found, inside a code fence. Either it is a quoted example (write
  # the entry) or a real boundary hidden behind an unclosed fence upstream (fix that fragment).
  # The gate cannot tell which, and says so rather than picking one.
  [ -n "${JFENCED:-}" ] && warn "a line naming phase $PHASE exists in $JFENCED but sits inside a code fence, so it is not read as a fragment boundary — either it is a quoted example, or an unterminated fence earlier in that file is hiding a real one"
else
  [ "$JFALLBACK" = 1 ] && warn "no '-phase-<id>-' fragment names exist in $JD/ — falling back to the newest file ($(basename "$J")); its rows below are judged by mtime, not by phase identity"
  if [ -n "$JARCHIVE" ]; then
    # Freshness is deliberately NOT asserted on this path. The archive's mtime belongs to the
    # drain, not to the phase, so an mtime comparison here would be a `✓` about evidence the gate
    # does not have. Say what was read.
    ok "journal FACT entry read from the archived slice in $JARCHIVE (drained; freshness not asserted — the archive's mtime is the drain's, not this phase's)" journal
  else
  fresh "$J" "$BPREF" && ok "journal fragment newer than the branch point, by mtime ($(basename "$J"))" journal \
    || bad "journal fragment $(basename "$J") is older than the branch point — write this phase's FACT entry" journal
  fi
  MISS=""
  for f in Decision Why Backing; do
    grep -qE "^[[:space:]]*[-*][[:space:]]+\*\*${f}:?\*\*" "$J" || MISS="$MISS $f"
  done
  [ -z "$MISS" ] && ok "journal FACT fields present (Decision/Why/Backing)" journal \
                 || bad "journal FACT entry missing field(s):$MISS" journal
  grep -qE '\*\*Plan deviations:?\*\*|^#{1,4}[[:space:]]*Plan deviations' "$J" \
    && ok "journal 'Plan deviations' header present" || bad "journal missing 'Plan deviations' header"
fi

# 6. ROADMAP.md exists + NAMES THIS PHASE (LOCAL file).
# TWO independent facts, both required — content AND recency.
#
#   content: the ceremony this row claims ("the roadmap reflects this phase") is only
#     observable in the file's text, so grep for the phase id.
#   recency: content alone is pre-satisfied by any row written in an EARLIER phase. Every
#     `planned` row in a real roadmap already names a phase that has not started, so a
#     content-only check greens before the work exists. So
#     this row AND-s with the freshness check; it never replaces it.
#
# The match is ANCHORED, not a bare substring: `grep -F` disables regex, it does NOT make a
# match whole-token, so `P9` would match a roadmap containing only `P99`. Collisions in any
# numbered namespace look like this: P3 in P33, P4 in P44..P49. Require a non-identifier
# character (or a line edge) on both sides. `[^0-9A-Za-z._-]` keeps `P48-P50` matchable as a
# whole while rejecting `P4` against `P48`. TWO DELIBERATE CONSEQUENCES, both verified:
# (a) an id ending a sentence (`... see P57.`) does NOT match, because `.` is excluded on
#     purpose — that exclusion is what keeps `1.2` out of `1.2.1`;
# (b) a GROUPED row (`| P51–P56 |`) does not satisfy its members — closing a bundled
#     phase means naming the bundle in the roadmap, which is the honest record anyway.
# grep -E is ERE, so the escape class must cover the ERE metacharacters (`+ ? ( ) { } |`) as well as the BRE ones — an id like `B|C` would otherwise be read as an
# alternation and match an unrelated row. No GNU-only `\b` (BSD grep).
# PHASE-CLOSE artifact: flipping the ROADMAP row is a phase-boundary act, not a per-task one,
# so `task` mode skips it; only `phase` mode requires it.
# Gated on RUN_ROADMAP, not on `[ "$MODE" = phase ]` — see the note at checks 3+4: the
# surviving mutant made the printer claim this row ran in every mode, and nothing reddened
# because the row read a different condition than the label did.
if [ "$RUN_ROADMAP" = 1 ]; then
if [ -f docs/ROADMAP.md ]; then
  if ! grep -qE "(^|[^0-9A-Za-z._-])$(printf '%s' "$PHASE" | sed 's/[][\.*^$/&+?(){}|]/\\&/g')([^0-9A-Za-z._-]|$)" docs/ROADMAP.md; then
    bad "docs/ROADMAP.md never mentions phase $PHASE — add its row and flip ✅/▶" roadmap_row
  elif ! fresh docs/ROADMAP.md "$BPREF"; then
    bad "docs/ROADMAP.md names phase $PHASE but has not been touched since the branch point — the row predates this phase, so it proves nothing about it"
  else
    ok "ROADMAP.md names phase $PHASE and was updated this phase" roadmap_row
  fi
else bad "docs/ROADMAP.md missing"; fi
fi  # end phase-only (check 6)

# 7. non-empty test-evidence that DEMONSTRABLY describes the current tree.
#    The gate does NOT run validate.py itself (jq-only envelope); the runner writes evidence,
#    the gate checks it. Skipped only when the manifest configures no test_evidence.
#
#    ⚠ NOT an mtime compare (evidence mtime vs HEAD's committer-date), deliberately.
#    mtime is not evidence of content, and in many trees it is barely evidence of anything: git
#    does not preserve mtime across checkout, and a file-sync daemon can re-touch files in place.
#    So this row checks CONTENT: the runner
#    stamps a fingerprint of validate.py's inputs into the evidence header (evidence_header,
#    top of file); the gate recomputes it and compares. Do not reintroduce an mtime compare.
#
#    In `diff` mode this row (and check 9 with it) fires only when the diff touches the
#    declared product tree — same trigger as check 2. The check-set line at the top of the run
#    says which way it went, so a skip here is never mistaken for a pass.
if [ "$RUN_EVIDENCE" = 1 ]; then
EV="$(g test_evidence)"
# Two different strings serve two different jobs.
#
#   REMEDIATION_CMD — the thing every failure message below tells the reader to TYPE. Always the
#   safe generator (gen-test-evidence.sh), NEVER the raw declared pipeline: the declared command
#   ends in a bare `{ ...; } | tee {EVIDENCE_FILE}`, and `tee` exits with ITS OWN status — a
#   reader who copy-pastes it gets a pipeline that silently overwrites a good evidence file with
#   a broken one while still exiting 0 (an upstream `evidence-header` hard-fail inside that `{
#   ...; }` group is masked by the `;` before it — bash keeps only the LAST command's status —
#   so even `pipefail` on the outer pipe would not have caught it; this is not the same failure
#   gen-test-evidence.sh's pipefail wrapping closes, it is the one underneath it).
#   gen-test-evidence.sh instead writes to a temp file and only moves it into place on success,
#   so this hazard cannot reach the real evidence file through it. A contract nobody is told how
#   to satisfy SAFELY is a trap, not a gate.
#
#   EVIDENCE_CMD — the declared command itself, shown for CONTEXT ONLY ("this is what the
#   generator runs"), never as an instruction to run directly. Declared in the manifest
#   (test_command, with {EVIDENCE_FILE} and {SET} placeholders — same substitution idiom `g()`
#   already uses for {PHASE}) instead of hardcoded here, so gate and manifest can never disagree
#   about what the runner does. `{SET}` is resolved to the CURRENT $MODE purely for this
#   display; gen-test-evidence.sh does the real resolution when it actually runs the command.
#
#   $MODE is NOT passed straight through: gen-test-evidence.sh takes the evidence header's `set`
#   value, whose domain is task|phase — `diff` is a gate mode, not a set value, and telling the
#   reader to run `gen-test-evidence.sh diff` would hand them a command that exits 1. A non-phase
#   branch's evidence is task-set evidence (row 7 does not compare the recorded set against the
#   mode it is run in — see evidence_header's comment), so `diff` maps to `task`.
#   (Written as an `if`, not `[ … ] && EV_SET=task`: under `set -e` a trailing false `&&` list is
#   the script's exit status and would abort the gate on every non-diff run.)
EV_SET="$MODE"
if [ "$MODE" = diff ]; then EV_SET=task; fi
REMEDIATION_CMD="/bin/bash scripts/gen-test-evidence.sh $EV_SET"
EVCMD_TMPL="$(g test_command)"
if [ -z "$EVCMD_TMPL" ]; then
  EVIDENCE_CMD="<test_command not declared in $M>"
else
  # Bash parameter expansion, not `sed`: sed's delimiter/backreference model makes a
  # `{EVIDENCE_FILE}` substitution unsafe for three character classes a real EVIDENCE_FILE path
  # could contain — a `&` in the replacement is a sed backreference (silently reinserts the whole
  # match, leaking the literal placeholder text into the command shown to the user instead of the
  # path), and a `#` or an embedded newline breaks the `s#...#...#g` delimiter and makes sed exit
  # non-zero, which under `set -e` aborts the whole gate instead of printing its `bad` row.
  # `${var//pat/repl}` has no delimiter and no metacharacter table, so none of the three apply.
  EV_DISPLAY="${EV:-<evidence-file>}"
  EVIDENCE_CMD="${EVCMD_TMPL//\{EVIDENCE_FILE\}/$EV_DISPLAY}"
  EVIDENCE_CMD="${EVIDENCE_CMD//\{SET\}/$EV_SET}"
fi
if [ -z "$EV" ]; then
  warn "no test_evidence configured in manifest — skipping the test-ran check"
elif [ ! -s "$EV" ]; then
  bad "empty/missing test-evidence $EV — run: $REMEDIATION_CMD (this is what it runs: $EVIDENCE_CMD)" test_evidence
else
  # First line must be the fingerprint header. A missing/garbled header is a HARD fail, never a
  # fallback to a weaker check: silently degrading is the defect class this check removes.
  #
  # EVDIG is deliberately LOOSE (captures the digest regardless of what follows it on the line)
  # so a header with a valid digest but a missing/garbled 'set=' field is distinguishable from a
  # header that has no digest at all — EVSET below is the STRICT, whole-line check that carries
  # that distinction ('set=<task|phase>' is on the SAME line and MANDATORY).
  EVDIG="$(sed -n '1s/^# plc-gate-evidence inputs=\([0-9a-f]\{40,64\}\).*$/\1/p' "$EV" 2>/dev/null)"
  # `-E` (ERE) here, not BRE like EVDIG above: `\|` alternation inside `\(...\)` is a GNU sed
  # extension that BSD/macOS sed's BRE mode does NOT support — it matches nothing there, silently
  # (on BSD sed, BRE `\(task\|phase\)` returns empty on a literal "task"). ERE's
  # `(task|phase)` has no backslash-alternation ambiguity and is portable to both sed families.
  EVSET="$(sed -E -n '1s/^# plc-gate-evidence inputs=[0-9a-f]{40,64} set=(task|phase)[[:space:]]*$/\1/p' "$EV" 2>/dev/null)"
  NOWDIG="$(evidence_digest)"
  if [ "${NOWDIG#EMPTY-}" != "$NOWDIG" ]; then
    # evidence_digest signalled that ZERO gate-relevant paths matched. Never a pass — a gate
    # that fingerprints nothing checks nothing. Loud, so a mis-scoped test_evidence_inputs (or a
    # repo restructure that renamed the manifests) surfaces instead of greening vacuously.
    bad "no gate-relevant paths matched in this repo — the manifest's test_evidence_inputs list does not fit this layout, so the test-evidence fingerprint checks nothing. Fix the list before trusting this row."
  elif sed -n '1p' "$EV" 2>/dev/null | grep -q '^# plc-gate-evidence inputs=EMPTY-'; then
    # The header line IS present, but it stores the EMPTY sentinel (this evidence was generated
    # in a tree/manifest state where zero gate-relevant paths matched) rather than a digest. That
    # is a real header the hex-only regex above just doesn't match — routing it into the "no
    # header" branch below would blame the wrong thing (a missing line, not a stale scope).
    bad "test-evidence $EV was generated when no gate-relevant paths matched (its stored header carries the EMPTY sentinel, not a digest) — fix test_evidence_inputs, then regenerate: $REMEDIATION_CMD (this is what it runs: $EVIDENCE_CMD)"
  elif [ -z "$EVDIG" ]; then
    bad "test-evidence $EV has no '# plc-gate-evidence inputs=<digest>' first line — regenerate it: $REMEDIATION_CMD (this is what it runs: $EVIDENCE_CMD)"
  elif [ -z "$EVSET" ]; then
    # A DIFFERENT cause from the branch above: the digest half of the header is fine (EVDIG
    # matched), but 'set=task' or 'set=phase' is missing or malformed on that same line — e.g.
    # evidence generated before 'set' existed, or hand-edited. 'set' is mandatory, so a digest match
    # alone does not satisfy this row; blame THIS, not a missing header (a
    # fourth cause needs a fourth message, not a reuse of one of the first three).
    bad "test-evidence $EV's header has a digest but no well-formed 'set=task' or 'set=phase' on that line — regenerate it: $REMEDIATION_CMD (this is what it runs: $EVIDENCE_CMD)"
  elif [ "$EVDIG" = "$NOWDIG" ]; then
    # This ✓ used to read "its input fingerprint matches the current tree", which a reader
    # takes as "the tests are fresh". The mechanism cannot support that and never claimed to in
    # code: GATE_RELEVANT_PATHS above is exactly validate.py's inputs, and the evidence file is
    # exactly validate.py's output. Nothing here has ever covered `hooks/*.sh`, the test suites,
    # or this script -- so a hooks-only commit recomputes a byte-identical digest and passes on
    # evidence older than the code it is trusted to guarantee (measured).
    # The list was NOT widened to close that. Widening the declaration while the command stays a
    # 0.08s manifest validator moves the lie rather than removing it -- the ✓ would then certify
    # freshness for files whose tests never ran. The hook suites are proven where proof is
    # affordable (CI, per PR) and this row's text now says only what it checks.
    #
    # 'set=$EVSET' is reported because the value is only required to be RECORDED and distinguishable
    # after the fact — it is explicitly NOT compared against the mode this run is gating (that
    # comparison is out of scope; see evidence_header's comment). Say only what was checked.
    ok "test-evidence non-empty; validate.py's declared inputs are unchanged since this file was generated ($EV, set=$EVSET) — NOT proof anything ran, and the recorded set is not checked against how the gate is being run now; hook + test suites are proven in CI, not here" test_evidence
  else
    bad "test-evidence $EV is stale — a path validate.py reads has changed since it was generated (fingerprint $(printf '%.12s' "$EVDIG")… ≠ $(printf '%.12s' "$NOWDIG")…) — re-run: $REMEDIATION_CMD (this is what it runs: $EVIDENCE_CMD)" test_evidence
  fi
fi
fi  # end check 7 (RUN_EVIDENCE)

# 8. declared repo-integrity invariants: the gate does not just check that artifacts
#    exist — it RUNS every invariant the manifest declares. jq reads invariants[]; each
#    .command is executed and a non-zero exit is a FAIL. This is what closes the loop the
#    seeded invariants opened: a mechanism that is declared but never run is a
#    claim, not a gate.
#    Fail-CLOSED at every seam: an unreadable/malformed manifest, a non-array invariants
#    value, or an entry that isn't an object / is missing its name/command, is a ✗ — never
#    a silent skip that would let a broken invariant slip by. Every jq read is guarded with
#    a sentinel fallback so a bad SHAPE produces a graceful ✗ row, not a raw jq trace + a
#    `set -e` abort that truncates the remaining invariants (the crash-under-set-e lesson
#    already learned in scripts/invariants/manifest-version-sync.sh).
#    Envelope stays jq-only: the invariant COMMANDS may use git/grep/etc., but the gate's
#    own iteration is pure jq + bash (no python3).
#    TRUST BOUNDARY: `eval "$CMD"` runs a string straight from the git-tracked manifest, so a
#    manifest edit is arbitrary-code-execution-equivalent — review `.command` changes with the
#    same care as a script change. Deliberate: the manifest is PR-reviewed repo config, same
#    trust tier as scripts/*.sh, and this gate is local dev-time only (never fed untrusted input).
if ! INV_JSON="$(jq -c '.invariants // []' "$M" 2>/dev/null)"; then
  bad "invariants[]: manifest unreadable or malformed JSON — cannot run declared invariants"
else
  # `.invariants` present-but-not-an-array (e.g. a `"invariants": true` typo) would make a bare
  # `jq length` error out under set -e; map any non-array to -1 and report it, don't crash.
  INV_COUNT="$(printf '%s' "$INV_JSON" | jq 'if type=="array" then length else -1 end' 2>/dev/null)" || INV_COUNT=-1
  if [ "${INV_COUNT:--1}" -lt 0 ]; then
    bad "invariants[] is present but not a JSON array — fix the manifest"
  elif [ "$INV_COUNT" -eq 0 ]; then
    warn "no invariants declared in manifest — skipping the invariants run"
  else
    i=0
    while [ "$i" -lt "$INV_COUNT" ]; do
      # an array element that isn't an object (a stray string/number) makes `.[$i].name` error
      # under set -e; the `if (.[i]|type)=="object"` wrapper + `|| __ERR__` fallback turns that
      # into the malformed-entry ✗ row instead of a script abort that skips later invariants.
      NAME="$(printf '%s' "$INV_JSON" | jq -r "if (.[$i]|type)==\"object\" then (.[$i].name // \"\") else \"__ERR__\" end" 2>/dev/null)" || NAME="__ERR__"
      CMD="$(printf  '%s' "$INV_JSON" | jq -r "if (.[$i]|type)==\"object\" then (.[$i].command // \"\") else \"__ERR__\" end" 2>/dev/null)" || CMD="__ERR__"
      if [ "$NAME" = "__ERR__" ] || [ "$CMD" = "__ERR__" ] || [ -z "$NAME" ] || [ -z "$CMD" ]; then
        bad "invariant #$i is malformed (not an object, or missing name/command) — fix the manifest"
      # run the declared command in a subshell so its own `set -e`/cwd can't leak into the
      # gate; suppress its chatter (the ✗ row names the command to re-run for detail).
      elif ( eval "$CMD" ) >/dev/null 2>&1; then
        ok "invariant '$NAME' holds" invariants
      else
        bad "invariant '$NAME' FAILED — \`$CMD\` exited non-zero (run it directly to see why)" invariants
      fi
      i=$((i+1))
    done
  fi
fi

# 9b. divergence-record freshness. The differential harness pins each deliberate-lead row to
#     the blob SHA of the hook it recorded, and `--check-divergences` is what enforces that pin. Where that harness file is absent the row prints that it does not apply.
#
#     WHY THIS IS CONDITIONAL. The check takes minutes -- several times the whole task-mode gate --
#     so wiring it unconditionally makes every push that much slower, and a slow gate is one people
#     route around with `--no-verify`. The pin is keyed on ONE file's blob, so ONLY a diff that
#     touches that file can stale a record; every other push pays nothing.
#
#     THE SKIP IS PRINTED, NOT SILENT. A check that vanishes when it does not apply is
#     indistinguishable from a check that was never wired -- the same reason row 10 announces its
#     own inapplicability instead of disappearing.
#
#     IT READS THE OUTPUT, NOT JUST THE EXIT CODE: the
#     check prints `checked N records` on every non-vacuous run, INCLUDING a failing one, so its
#     ABSENCE means the run did not reach its own summary -- whatever it exited with.
CF_HOOK="skills/project-lifecycle/hooks/context-floor.sh"
DIFF_SUITE="skills/project-lifecycle/hooks/test-context-floor-differential.sh"
if [ "$RUN_DIVERGENCE" != 1 ]; then
  # Announced, never silent — same reason the touched/not-touched skip below is announced. A check
  # that vanishes in the mode people run most is indistinguishable from one that was never wired,
  # and this one is now OFF in exactly the mode that runs on every push.
  ok "divergence-record check not in this mode's set — it runs at \`close-gate.sh phase\` when the differential harness is present in the tree; it is held off the push path because git keeps the connection open for the whole pre-push hook"
elif [ ! -f "$DIFF_SUITE" ] || [ ! -f "$CF_HOOK" ]; then ok "divergence-record check not applicable — $DIFF_SUITE is not in this tree, so there is no recorded pin to check"; else
  if printf '%s\n' "$CHANGED_FILES" | grep -qxF "$CF_HOOK"; then
    _divout="$(/bin/bash "$DIFF_SUITE" --check-divergences 2>&1)" && _divrc=0 || _divrc=$?
    _divcount="$(printf '%s\n' "$_divout" | grep -oE '^checked [0-9]+ records$' | tail -1 || true)"
    if [ -z "$_divcount" ]; then
      bad "divergence records: the check printed no 'checked N records' line, so it did not run to completion — whatever its exit code ($_divrc) says. Run: /bin/bash $DIFF_SUITE --check-divergences"
    elif [ "$_divrc" -ne 0 ]; then
      bad "divergence records are STALE against the current $CF_HOOK ($_divcount). Any edit to that file — comments included — restales every record, because the pin is its blob SHA. Regenerate the census from the check's own output and re-bless: strip the ' (a pinned expectation was missed …)' suffix, pass the names NEWLINE-delimited from a /bin/bash shell (a name may contain spaces, and zsh will not word-split it), then: /bin/bash $DIFF_SUITE --bless-divergences \"\$name\"…"
    else
      ok "divergence records match the current $CF_HOOK blob ($_divcount)"
    fi
  else
    ok "divergence-record check skipped — this diff does not touch $CF_HOOK, whose blob is the only thing the pin is keyed on (the check is slow; skipping it here is what keeps it affordable to run at all)"
  fi
fi

# 10. ac-oracle-binding: every acceptance criterion has a runnable oracle or a still-true
#     written-down exclusion. Named, not numbered, in references/close-gate.md -- that document's
#     checks are unnumbered bullets, and "row 10" is a close-gate.sh-local label.
#
#     Mode split: `task` checks only what this branch's `Closes:` trailers claim,
#     `phase` checks the whole declared set. `diff` and `test-command` do not run it AND SAY SO --
#     a green with no row is indistinguishable from a green with a passing row.
if [ "$RUN_AC" = 1 ]; then
  AC_SH="scripts/ac-evidence.sh"
  AC_BL="scripts/ac-baseline.sh"
  EXEMPT_STORY="$(jq -r '.exempt_user_story // false' "$M" 2>/dev/null || echo false)"
  STORY_GLOB="$(jq -r '.user_story_glob // ""' "$M" 2>/dev/null || echo "")"
  # ORDER IS LOAD-BEARING: asking "is the script here?"
  # before "did this project opt in at all" would give a manifest that declares neither `user_story_glob`
  # nor `exempt_user_story` -- i.e. every manifest predating this check -- a HARD FAILURE about
  # a missing script it never asked for.
  # That is a
  # brick-every-existing-manifest failure, which is why
  # the unconfigured case is a visible `⊘` and not a `bad`.
  if [ "$EXEMPT_STORY" = "true" ]; then
    # Inherits the guard that already exists rather than adding a second one: this document already
    # requires a journal `SKIP:` line when the flag is true, and the skip message names it so the
    # exemption is never silent.
    ok "ac-oracle-binding SKIPPED — manifest sets exempt_user_story:true; the journal must carry the matching \`SKIP: user-story.md — <reason>\` line (that obligation is check 5's, not this one's)"
  elif [ -z "$STORY_GLOB" ]; then
    # Visible, never silent, and never a ✓. Nobody can mistake this for a pass,
    # and it does not brick a manifest that predates the key.
    echo "⊘ user_story_glob not configured in manifest — ac-oracle-binding skipped (declare the glob, or set exempt_user_story:true)"
  elif [ ! -r "$AC_SH" ]; then
    # Only now is a missing script a real failure: the project asked for the check.
    bad "ac-oracle-binding: $AC_SH is missing — the gate declares a check it cannot run"
  else
    AC_STORY_PAT="$(printf '%s' "$STORY_GLOB" | sed "s/{PHASE}/$PHASE/g")"
    # shellcheck disable=SC2086
    set -- $AC_STORY_PAT
    if [ "$#" -gt 1 ]; then
      bad "ac-oracle-binding: \`user_story_glob\` matched $# files for phase $PHASE — exactly one is required, never a silent pick"
    elif [ ! -f "${1:-}" ]; then
      # Deliberately a FAIL, not a pass over an empty set: passing here would hand a green row to
      # every phase that ever logged `SKIP: user-story.md`.
      bad "ac-oracle-binding: no user story resolves for phase $PHASE via \`$AC_STORY_PAT\` — set exempt_user_story:true if this phase legitimately has none"
    else
      AC_STORY="$1"
      AC_ARGS=""
      AC_BASE_FILE="$(jq -r '.ac_baseline // ""' "$M" 2>/dev/null || echo "")"
      [ -n "$AC_BASE_FILE" ] && [ -r "$AC_BASE_FILE" ] && AC_ARGS="--baseline $AC_BASE_FILE"
      if [ "$MODE" = phase ]; then
        # Removal is automatic but happens HERE, at phase close -- never inside the
        # pre-push hook, where a write to a tracked file leaves the pushed commit without it, the
        # remote stale, and the operator holding a dirty tree.
        if [ -n "$AC_BASE_FILE" ] && [ -r "$AC_BASE_FILE" ] && [ -r "$(jq -r '.ac_evidence // ""' "$M")" ]; then
          /bin/bash "$AC_BL" prune --file "$AC_BASE_FILE" --evidence "$(jq -r '.ac_evidence' "$M")" || true
        fi
        AC_IDS=""
      else
        AC_IDS="$(mktemp)"
        # The base is the DEFAULT branch, never `@{u}`. Measured: `@{u}` on a phase branch is that
        # branch's own remote, so merge-base(@{u}, HEAD) is HEAD and the scope came back empty --
        # a green row that had checked nothing at all.
        AC_BASE="$(git symbolic-ref -q --short refs/remotes/origin/HEAD 2>/dev/null || echo origin/main)"
        AC_MB="$(git merge-base "$AC_BASE" HEAD 2>/dev/null || echo unknown)"; export AC_MERGE_BASE="$AC_MB"
        /bin/bash "$AC_SH" scope-from-trailers "$PHASE" --base "$AC_BASE" > "$AC_IDS" 2>/dev/null || : > "$AC_IDS"
      fi
      # shellcheck disable=SC2086
      if AC_OUT="$(/bin/bash "$AC_SH" report "$AC_STORY" "$PHASE" $AC_ARGS ${AC_IDS:+--ids "$AC_IDS"} 2>&1)"; then
        ok "ac-oracle-binding ($MODE): every criterion in scope has an oracle or a still-true exclusion — this proves each HAS one, never that the oracle is correct"
        printf '%s\n' "$AC_OUT" | sed 's/^/    /'
      else
        bad "ac-oracle-binding ($MODE) FAILED — a criterion in scope has neither an oracle nor a still-true exclusion:"
        printf '%s\n' "$AC_OUT" | sed 's/^/    /'
      fi
      [ -n "$AC_IDS" ] && rm -f "$AC_IDS"
    fi
  fi
else
  ok "ac-oracle-binding SKIPPED in $MODE mode — a criterion set is a phase concept and $MODE has no phase context (said out loud: a green with no row reads the same as a green with a passing row)"
fi

# 11. closure-declaration. A phase must say which backlog ids it closed, and the gate
#     refuses to open while that declaration and the closure lines THIS BRANCH ADDED disagree
#     in either direction.
#
#     ARMED BY THE MANIFEST, and that is the whole reason this row can exist at all. With no
#     `closure_declaration` key the row PASSES rather than failing -- an adopter who never
#     configured the feature is never failed by it. a measured defect was a check firing on
#     projects that had never configured the feature, which pushed 95/0 -> 21 red across eleven
#     commits while the gate was structurally unable to see it.
#
#     WHAT UNARMED LOOKS LIKE, corrected. This comment used to say the unarmed
#     row "does not run, prints nothing, and leaves the check-set line untouched". All three were
#     false of the code directly beneath it, and the wrong sentence is quoted rather than deleted
#     because it did real damage: a phase in another session copied it as the design precedent for
#     an `off` policy state and would have shipped a row that failed its own acceptance criterion.
#     What actually happens: `:629` sets RUN_CLOSURE_DECL=1 inside `case "$MODE" in phase)` on the
#     MODE ALONE and never on the key, so `:887` always lists 11 in the check-set line; and the
#     unarmed branch below calls `ok`, which is `echo "✓ $1"`, printing a line indistinguishable
#     from any passing row. The arming is real. Only the description of it was wrong.
#
#     SO: a check that must be ABSENT from the check-set line when disabled cannot be built by
#     copying this row. It has to gate its own `cs()` call. Check 12 does; this one does not, and
#     changing that here would be a behaviour change to a row nobody asked to change.
#
#     --require-steps IS PASSED HERE AND NOWHERE ELSE (the closed-step criterion). A declaration must name
#     the station steps it closed, or say `closed-step: none`; silence must not be able to mean
#     "closed nothing". The rule cannot live in the grammar, because the fourteen declarations
#     already written predate the step format and would all turn red at once -- so the gate, the
#     one caller that knows a declaration is being WRITTEN rather than read from history, is what
#     asks for it. Dropping the flag would disable the rule while every run still looked the same,
#     which is why scripts/test_closed_step.py asserts this call site carries it.
#
#     The failure label reads "was rejected", not "could not be read": the extractor now refuses
#     for reasons other than unreadability, and a label narrower than the mechanism is the defect
#     class this repo keeps filing.
#
#     THREE VERDICTS, and the middle one is why "absent" cannot pass. `closes: none` is a
#     statement a human made at the moment they knew; an absent block is a step nobody
#     performed, which is the entire defect this check exists to fix. If both passed they would
#     be the same verdict, and the criterion asks for three.
if [ "$RUN_CLOSURE_DECL" = 1 ]; then
  CD_LEDGER="$(jq -r '.closure_declaration.ledger // empty' "$M")"
  CD_DERIVER="$(jq -r '.closure_declaration.deriver // empty' "$M")"
  if [ -z "$CD_LEDGER" ] || [ -z "$CD_DERIVER" ]; then
    ok "closure-declaration NOT ARMED — no \`closure_declaration\` key in $M, so this phase is not asked to declare what it closed (an adopter who has not configured it is not failed by it)"
  else
    CD_DOCS=""
    for _g in "$(g phase_docs_glob)" "$(g plan_glob)"; do
      [ -n "$_g" ] || continue
      glob_exists "$_g" && CD_DOCS="$CD_DOCS $_g"
    done
    # shellcheck disable=SC2086
    if [ -z "$CD_DOCS" ]; then
      bad "closure-declaration: no phase documents matched \`phase_docs_glob\` or \`plan_glob\` for phase $PHASE, so there is nowhere for the declaration to live" closure_declaration
    elif ! CD_OUT="$(/bin/bash scripts/closure-declaration.sh extract --require-steps $CD_DOCS 2>&1)"; then
      bad "closure-declaration: the declaration was rejected — $CD_OUT" closure_declaration
    elif [ -z "$CD_OUT" ]; then
      bad "closure-declaration: no \`plc-closes\` block in any phase document for $PHASE. Declare what this phase closed, or declare \`closes: none\` — forgetting and deciding must not look the same" closure_declaration
    elif ! CD_REC="$(/bin/bash scripts/closure-declaration.sh reconcile --ledger "$CD_LEDGER" --deriver "$CD_DERIVER" $CD_DOCS 2>&1)"; then
      bad "closure-declaration: the declaration and $CD_LEDGER disagree:
$(printf '%s\n' "$CD_REC" | sed 's/^/      /')" closure_declaration
    else
      ok "closure-declaration: every id this phase declares closed has a ledger event, and every closure this branch added is declared — NOT proof the declaration is true, only that it is consistent with the ledger" closure_declaration
    fi
  fi
fi

# 12. experiment-gate (p41). A phase that moves a measurable behaviour must have said, BEFORE the
#     code existed, what it expected to improve and how we would know. This row does not check
#     that. It cannot: a gate is code and cannot read a hypothesis and tell you it is any good.
#
#     WHAT IT CHECKS IS EXISTENCE AND STRUCTURE, AND IT SAYS SO IN ITS OWN OUTPUT. That sentence
#     is the row, not a caveat attached to it. The upstream discipline this came from names the
#     failure exactly: many systems' evidence validation checks only EXISTENCE and reports it as
#     "evidence verified", and a citation that exists but does not support the conclusion is an
#     entirely different failure. A pass here read as "this experiment is well designed" is that
#     failure, committed by the mechanism built to teach the lesson.
#
#     THREE SATISFIER STATES, and the middle one is the point. `ask` accepts a proposal file OR a
#     categorised skip line. Without the second, a deliberate "considered, does not apply" and a
#     "nobody thought about it" leave IDENTICAL repository state and nothing can tell them apart
#     later. Same argument as row 11's `closes: none`, reached independently by two sessions.
#
#     `off` IS LISTED AS SKIPPED, NOT MADE INVISIBLE -- a deliberate deviation from this phase's
#     own AC11, recorded in the plan's Plan-deviations. AC11 said "absent from the check-set
#     line", wording inherited from row 11's comment, which the jq-only envelope filed as false. This file's own
#     rule (see the check-set printer above) is that a required check skipped by a filter is
#     indistinguishable from one that passed -- so making 12 vanish would satisfy the AC's letter
#     by breaking the principle the AC exists to serve. Listed-as-skipped is distinguishable from
#     passing, which is what AC11 actually asks for.
if [ "$RUN_EXPERIMENT_GATE" = 1 ]; then
  EG_SECTIONS="Hypothesis|Baseline|Dataset|Ground Truth|Metrics|Procedure|Variance|Decision Rule|Cost"
  # The six skip categories. A LITERAL here on purpose: an adopter has no copy of
  # references/experiment-gate.md, so the gate cannot parse the list out of it. In THIS repo the
  # two copies are pinned by the experiment-gate-tokens-match-doc invariant.
  EG_CATS="rename|docs|formatting|dependency-bump|equivalent-rewrite|no-measurable-behaviour"
  EG_GLOB="docs/experiments/*-phase-${PHASE}-*.md"
  EG_BOUND="bound:structure-only — this row checked EXISTENCE and STRUCTURE. It did not read the hypothesis and cannot tell you whether the experiment is well designed"

  if glob_exists "$EG_GLOB"; then
    # shellcheck disable=SC2086
    set -- $EG_GLOB
    if [ "$#" -gt 1 ]; then
      # Two proposals for one phase is a real state -- a first draft left beside its rewrite --
      # and picking the alphabetically first would validate or reject the wrong file while never
      # naming the other. A gate that silently chooses is worse than one that refuses.
      bad "experiment-gate: $# files match '$EG_GLOB' and this row will not choose between them: $* — delete or rename the ones that are not this phase's proposal. $EG_BOUND" experiment_gate
      EG_FILE=""
    else
      EG_FILE="$1"
    fi
    if [ -n "$EG_FILE" ]; then
    EG_MISSING=""
    OLDIFS="$IFS"; IFS='|'
    for _sec in $EG_SECTIONS; do
      grep -qE "^[[:space:]]*\*\*${_sec}\*\*" "$EG_FILE" 2>/dev/null || EG_MISSING="${EG_MISSING:+$EG_MISSING, }$_sec"
    done
    IFS="$OLDIFS"
    if [ -n "$EG_MISSING" ]; then
      bad "experiment-gate: $EG_FILE is missing required section(s): $EG_MISSING — the nine are $EG_SECTIONS. $EG_BOUND" experiment_gate
    else
      ok "experiment-gate: $EG_FILE carries all nine sections. $EG_BOUND" experiment_gate
    fi
    fi

  elif [ "$EG_POLICY" = required ]; then
    bad "experiment-gate: no proposal matching '$EG_GLOB', and experiment_gate is \`required\` — a \`SKIP:\` line does not satisfy \`required\`; write the proposal or change the policy to \`ask\`. $EG_BOUND" experiment_gate

  else
    # `ask`: the skip line. Three outcomes and they are deliberately THREE, not two -- a human who
    # tried and mistyped must not receive the sentence written for someone who never considered it.
    EG_SKIP_RE="^[[:space:]]*SKIP:[[:space:]]*experiment-proposal[[:space:]]*[—–-]"
    # `|| true` is load-bearing under this script's `set -euo pipefail`: grep exits 1 when it
    # finds nothing, which is the NORMAL case this branch exists to handle, and an unguarded
    # assignment killed the whole gate mid-run -- silently, with no summary line, so the run read
    # as a failing gate rather than as a gate that stopped existing. Checks 9 and everything after
    # it never ran. Found by the fixture for "no skip line at all", which is the one input where
    # grep returns empty.
    EG_LINE="$([ -n "$J" ] && grep -m1 -E "$EG_SKIP_RE" "$J" 2>/dev/null || true)"
    if [ -z "$EG_LINE" ]; then
      bad "experiment-gate: no proposal matching '$EG_GLOB' and no \`SKIP: experiment-proposal — <category>\` line in ${J:-the newest journal fragment}. Deciding this phase needs no experiment and never considering it must not leave the same repository state. $EG_BOUND" experiment_gate
    else
      # The category is the first whitespace-delimited token after the delimiter -- NOT
      # everything up to the next dash. Splitting on the dash was the first implementation and
      # the first fixture killed it: `no-measurable-behaviour` CONTAINS the delimiter character,
      # so it parsed as `no`. A separator that also occurs inside the data is not a separator.
      # No category contains whitespace, which is what makes the token rule total.
      # Trailing punctuation is stripped before the compare. `SKIP: experiment-proposal — docs.`
      # is a correct skip written in this repo's own prose style, and reporting it as MALFORMED
      # would be a shape criterion rejecting a correct statement -- the shape-criterion defect, in a row added
      # by the change that quotes it. Found by an independent reviewer running the pipeline.
      EG_CAT="$(printf '%s' "$EG_LINE" | sed -E "s/$EG_SKIP_RE[[:space:]]*//" | awk '{print $1}' | sed -E 's/[.,;:!?]+$//')"
      if ! printf '%s' "$EG_CAT" | grep -qE "^($EG_CATS)$"; then
        bad "experiment-gate: the SKIP line names \`${EG_CAT:-<nothing>}\`, which is not one of the six categories ($EG_CATS). This is a MALFORMED skip, not a missing one — the line is there and its category is not. bound:enforcement-site — the category was asserted by this gate, not left to the reference doc" experiment_gate
      elif [ "$EG_CAT" = no-measurable-behaviour ] && ! printf '%s' "$EG_LINE" | grep -qE "no-measurable-behaviour[[:space:]]*[—–-][[:space:]]*[^[:space:]]"; then
        bad "experiment-gate: \`no-measurable-behaviour\` is the one category that requires a clause, and this line has none ON THE SAME LINE — the row reads one physical line, so a clause wrapped after the dash is not seen; keep the first words of the clause on the token's line. The other five are checkable against the diff; this one is a judgement with nothing behind it but the claim, so the claim gets written down. bound:clause-present — a clause is checked for PRESENCE, never for whether it is any good" experiment_gate
      else
        ok "experiment-gate: no proposal, and the skip is recorded as \`$EG_CAT\` in $J. $EG_BOUND. bound:enforcement-site — the category was asserted by this gate against a six-token list, not left to the reference doc. bound:clause-present — where a clause was required it was checked for PRESENCE only" experiment_gate
      fi
    fi
  fi
fi

# 16. exec-contract. The phase's plan document must carry the six-field execution
#     contract (references/exec-contract.md): risk / careful / decide-solo / ask-first / tests /
#     no-regress. A token counts only as a FIELD LINE -- `- \`token\`:` at line start -- and only
#     OUTSIDE a ``` code fence, so a prose word `risk` and a quoted example block both fail to
#     satisfy it. Armed by `exec_contract: required`, read at the check-set (see above).
#     bound:presence-only -- it proves the labels exist, never that the author read or did them.
if [ "$RUN_EXEC_CONTRACT" = 1 ]; then
  EC_TOKENS="risk careful decide-solo ask-first tests no-regress"
  EC_BOUND="bound:presence-only — this row checked that the six field labels EXIST as field lines outside a code fence. It cannot tell whether the author read them, meant them, or did what they say"
  EC_GLOB="$(g plan_glob)"
  EC_FILE=""
  if [ -z "$EC_GLOB" ]; then
    bad "exec-contract: no \`plan_glob\` in the manifest, so there is no plan document to read the contract from. $EC_BOUND" exec_contract
  elif glob_exists "$EC_GLOB"; then
    # shellcheck disable=SC2086
    set -- $EC_GLOB
    if [ "$#" -gt 1 ]; then
      bad "exec-contract: $# files match '$EC_GLOB' and this row will not choose between them: $* — delete or rename the ones that are not this phase's plan. $EC_BOUND" exec_contract
    else
      EC_FILE="$1"
    fi
  else
    bad "exec-contract: no plan document matching '$EC_GLOB', and exec_contract is \`required\`. $EC_BOUND" exec_contract
  fi
  if [ -n "$EC_FILE" ]; then
    # Strip fenced regions first (a fence line toggles; its own line is dropped), then match the
    # anchored field shape per token. awk and grep both exit 0/1 benignly here, but the grep
    # no-match (exit 1) is the NORMAL case for a missing token, so each is guarded with `|| true`.
    EC_BODY="$(awk '/^[[:space:]]*(```|~~~)/ { f = !f; next } !f { print }' "$EC_FILE" 2>/dev/null || true)"
    EC_MISSING=""
    for _tok in $EC_TOKENS; do
      if ! printf '%s\n' "$EC_BODY" | grep -qE "^[[:space:]]*[-*][[:space:]]+\`${_tok}\`[[:space:]]*:" 2>/dev/null; then
        EC_MISSING="${EC_MISSING:+$EC_MISSING, }$_tok"
      fi
    done
    if [ -n "$EC_MISSING" ]; then
      bad "exec-contract: $EC_FILE is missing field(s): $EC_MISSING — the six are risk/careful/decide-solo/ask-first/tests/no-regress, each as a list line opening with the backticked token and a colon, outside a code fence. $EC_BOUND" exec_contract
    else
      ok "exec-contract: $EC_FILE carries all six fields. $EC_BOUND" exec_contract
    fi
  fi
fi

# 17. approval-card. The spec/plan sign-off cadence must have emitted an approval card into
#     the evidence-spine store (docs/spine/cards/, scripts/spine/cards.py) for THIS phase's spec
#     document. The handle is the spec doc's YYYY-MM-DD-<slug> filename stem -- derived the same way
#     check 3 locates the spec (the `phase_docs_glob`), basename minus `.md`. A card qualifies iff
#     kind == "approval" and its refs carry {"rel":"approves","id":"<handle>"}, matched STRING-EQUAL
#     on the id (never interpreted as a path). Reads go THROUGH the index (index.json names each
#     card's location), opening exactly one card file per id -- the archive is never bulk-scanned.
#     Armed by `decision_cards: required`, read at the check-set (see above). bound:presence-only --
#     the card is `ai-recorded`; it records that a sign-off checkpoint fired, never that a human
#     cryptographically signed off (references/decision-cards.md).
if [ "$RUN_APPROVAL_CARD" = 1 ]; then
  AC_BOUND="bound:presence-only — this row checked that an \`ai-recorded\` approval card exists for this phase's spec handle. It is NOT proof a human signed off (references/decision-cards.md)"
  AC_SPEC_GLOB="$(g phase_docs_glob)"
  AC_HANDLE=""
  if [ -z "$AC_SPEC_GLOB" ]; then
    bad "approval-card: no \`phase_docs_glob\` in the manifest, so there is no spec document to derive the approval handle from. $AC_BOUND" approval_card
  elif glob_exists "$AC_SPEC_GLOB"; then
    # shellcheck disable=SC2086
    set -- $AC_SPEC_GLOB
    if [ "$#" -gt 1 ]; then
      bad "approval-card: $# files match '$AC_SPEC_GLOB' and this row will not choose a handle between them: $* — delete or rename the ones that are not this phase's spec. $AC_BOUND" approval_card
    else
      AC_HANDLE="$(basename "$1" .md)"
    fi
  else
    bad "approval-card: no spec document matching '$AC_SPEC_GLOB', and decision_cards is \`required\`. $AC_BOUND" approval_card
  fi
  if [ -n "$AC_HANDLE" ]; then
    AC_ROOT="docs/spine/cards"
    AC_INDEX="$AC_ROOT/index.json"
    if [ ! -f "$AC_INDEX" ]; then
      bad "approval-card: no card store index at $AC_INDEX — the spec/plan sign-off cadence must emit a card (scripts/spine/cards.py approve) for handle '$AC_HANDLE'. $AC_BOUND" approval_card
    else
      # Enumerate the card files THROUGH the index -- jq prints one `<root>/<location>/<id>.json` per
      # row -- and keep only those that exist on disk. A malformed index yields no lines (guarded by
      # `|| true`), which falls through to the no-card `bad` below rather than a crash.
      AC_FILES=""
      while IFS= read -r _cf; do
        [ -n "$_cf" ] && [ -f "$_cf" ] && AC_FILES="${AC_FILES:+$AC_FILES }$_cf"
      done <<EOF
$(jq -r --arg root "$AC_ROOT" 'to_entries[] | "\($root)/\(.value.location)/\(.key).json"' "$AC_INDEX" 2>/dev/null || true)
EOF
      AC_HIT=0
      if [ -n "$AC_FILES" ]; then
        # One jq pass over every card file: an `approval` card whose refs string-equal the handle on
        # an `approves` rel. A no-match (or a malformed card making jq exit non-zero) is the NORMAL
        # negative case, so the non-zero exit is benign and simply leaves AC_HIT at 0.
        # shellcheck disable=SC2086
        if jq -e -n --arg h "$AC_HANDLE" '
             any(inputs;
                 .kind == "approval"
                 and ((.refs // []) | any(.rel == "approves" and .id == $h)))
           ' $AC_FILES >/dev/null 2>&1; then
          AC_HIT=1
        fi
      fi
      if [ "$AC_HIT" = 1 ]; then
        ok "approval-card: an approval card under $AC_ROOT approves spec handle '$AC_HANDLE'. $AC_BOUND" approval_card
      else
        bad "approval-card: no \`approval\` card under $AC_ROOT whose refs approve '$AC_HANDLE' — the spec/plan sign-off cadence must emit one (scripts/spine/cards.py approve). $AC_BOUND" approval_card
      fi
    fi
  fi
fi

# 18. pr-evidence. Armed by the `pr_evidence` manifest key (read at the check-set above). The
#     phase must carry docs/evidence/<phase>.md (before/expected/after per declared surface) and a
#     pr-evidence.tsv record whose recorded sources AND source SET still match the current tree.
#     The logic lives in scripts/invariants/pr-evidence-carriers.sh (called here, NOT registered in
#     .invariants: that runner discards stdout and prints a pass-looking line, so an unarmed repo
#     could not show SKIPPED). Exit map: 0 ok / 1 bad (obligation unmet) / 3 bad (CANNOT-RUN).
#     bound:presence-only -- never that the evidence is true; the `run`-string axis is the python
#     `check`'s job (CI), not this gate's.
if [ "$RUN_PR_EVIDENCE" = 1 ]; then
  PE_BOUND="bound:presence-only — evidence existence, structure, source content and source SET are checked; never that the evidence is true. The run-string axis is checked in CI, not here"
  # `|| PE_RC=$?`, not a bare `X="$(...)"; PE_RC=$?`: the bare form aborts the whole gate under set -e
  # on exit 1/3, so the red would never be printed (caught by the gate-level pr_evidence test).
  PE_RC=0
  PE_OUT="$(/bin/bash scripts/invariants/pr-evidence-carriers.sh 2>&1)" || PE_RC=$?
  PE_OUT1="$(printf '%s' "$PE_OUT" | tr '\n' ' ')"
  case "$PE_RC" in
    0) ok "pr-evidence: ${PE_OUT1}. $PE_BOUND" pr_evidence ;;
    1) bad "pr-evidence: obligation unmet — ${PE_OUT1}. $PE_BOUND" pr_evidence ;;
    *) bad "pr-evidence: CANNOT RUN (exit $PE_RC, distinct from a violation) — ${PE_OUT1}. $PE_BOUND" pr_evidence ;;
  esac
fi

# 13. sidelines. A side discovery -- something real that surfaced mid-phase and is not
#     this phase's subject -- must not reach phase close without a recorded landing.
#
#     WHAT THIS ROW CAN AND CANNOT DO, and the bound is in its own output rather than only here.
#     It reads DECLARATIONS. It cannot detect a discovery nobody wrote down, and `[none]` is
#     therefore unfalsifiable: a phase that captured nothing and a phase that forgot to capture
#     leave the same file. That is the same bound row 11 carries, and it is why the claim this
#     phase makes is "a side discovery can no longer be lost SILENTLY" and never a loss rate.
#     Capture is the one unenforced act in the design, deliberately, because no surface here can
#     enforce it: a PreToolUse hook is handed one tool call and never the phase's theme, and the
#     Stop hook cannot block at all.
#
#     TWO MODES, TWO DIFFERENT QUESTIONS, and the split is load-bearing. `task` -- what the
#     pre-push hook runs on EVERY push -- checks only that each item line opens with a recognised
#     state token, and treats a MISSING FILE as fine. `phase` requires the file, requires the
#     untriaged set to be empty or `[none]` to be present, and requires each conditional field.
#     If `phase`'s empty-untriaged rule also ran on the push path, capturing a single line would
#     block the next push until it was routed -- and a capture step that costs a push is one
#     nobody performs, which would make the whole mechanism equal to nothing.
#
#     AN ABSENT FILE IS NOT AN EMPTY ONE, in phase mode. A gitignored queue does not exist in a
#     fresh clone, in CI, or in a different worktree, so reading absent as empty would make this
#     row pass precisely when the queue was lost. That is the `SKIP and PASS are both green` shape
#     this repository has already filed; phase mode says the queue is MISSING rather than clean.
if [ "$RUN_SIDELINES" = 1 ]; then
  SL_BOUND="bound:declarations-only — this row read what was DECLARED. It cannot see a discovery nobody wrote down, so \`[none]\` is a statement, not a verified fact"
  # One regex, used by both modes. Anchored at the line start so a queue line QUOTING another
  # state token in its prose cannot satisfy or break the check.
  SL_OK_RE='^- \[(untriaged|refused|declined|none|landed:fix [0-9a-f]{7,40}|landed:backlog [A-Z][0-9.]+|landed:mainline-proposed)\]'
  SL_ITEM_RE='^- \['
  # A line that is SHAPED like a capture but is not anchored at column 0 is invisible to every
  # check below -- not counted as an item, and not reported as malformed. Measured on a real gate: a queue
  # holding `- [none] ...` plus `  - [untriaged] real discovery` printed
  # `zero untriaged (and the explicit [none] verdict is present)` and the gate exited 0. An
  # unrouted discovery reached phase close, which is the one thing this row exists to stop.
  # The pattern deliberately matches any bullet character and any leading whitespace, and
  # deliberately does NOT match a mid-sentence mention: the anchor on SL_OK_RE exists so prose
  # QUOTING a state token cannot satisfy or break the check, and a stray detector that fired on
  # `- [none]` written inside a backtick would take that property away.
  # Runs in BOTH modes on purpose. A stray line is a WELL-FORMEDNESS failure, which is task mode's
  # job, and the remedy is to remove the indent -- it asks for no routing decision, so it does not
  # make capture cost a push.
  SL_STRAY_RE='^[[:space:]]*[-*+][[:space:]]*\['
  # The queue is keyed by the PHASE id, so the row carries a second bound -- printed with the
  # verdict rather than left in prose, because a limit a verdict-reader never meets is the shape
  # this repository has already filed.
  # Whether the queue is keyed AT ALL depends on the manifest value carrying `{PHASE}`, so the
  # bound is computed, not asserted. An independent reviewer caught the first version printing
  # `bound:keyed-by-phase` unconditionally: an adopter still pointing `sidelines` at one fixed path
  # keeps the per-directory defect, and telling them the queue is keyed by phase would be this row
  # claiming a property of THEIR repository that it does not have.
  SL_QUEUE_RAW="$(jq -r '.sidelines // empty' "$M" 2>/dev/null || true)"
  SL_KEYED=0
  case "$SL_QUEUE_RAW" in *'{PHASE}'*) SL_KEYED=1 ;; esac
  if [ "$SL_KEYED" = 1 ]; then
    SL_BOUND_PHASE="bound:keyed-by-phase — the queue path carries the phase id, so two branches sharing one phase id in one checkout share one queue, and a previous cut's drained queue would still vouch for a re-cut under the same id (separate worktrees have separate files, since the queue is untracked)"
  else
    SL_BOUND_PHASE="bound:NOT-keyed — the manifest's \`sidelines\` value (\`$SL_QUEUE_RAW\`) carries no \`{PHASE}\`, so this repository has ONE queue for every phase and the next phase inherits whatever this one leaves behind. That is the defect that keying the queue by phase closes, and it is live here until the value is changed"
  fi
  SL_BOUND_HEADING="bound:outcome-by-heading — the outcome section is recognised by its HEADING, so a heading that merely mentions side discoveries satisfies it, including one inside a fenced code block; reading the section's CONTENT would need either a machine-written fenced block (which would red every fragment written before this check existed, including the golden control) or semantic judgement, and neither is taken"
  # The token that becomes this queue's path is validated at the TOP of this script, right
  # after it is read, because a token containing `/` kills `g()`'s sed before any row runs -- a
  # guard placed here was measured UNREACHABLE for both cases that justified it (`a/b` died in the
  # accessor; an empty token is refused per-mode above, with a better message). Writing that down
  # rather than leaving an unreachable guard in place: a check that cannot fire is indistinguishable
  # from one that passes, which is this row's own subject.
  if [ ! -f "$SL_QUEUE" ] && [ -e "$SL_QUEUE" ]; then
    # From an independent reviewer: `[ ! -f ]` is true for a DIRECTORY and for a dangling
    # symlink, so task mode printed "absent, which is fine" for a path that exists and cannot be
    # read as a queue, and phase mode said "does not exist" about something that does. Both modes
    # now say what is actually there.
    bad "sidelines: \`$SL_QUEUE\` exists but is not a regular file, so nothing can read it as a queue. A directory, a dangling symlink or a device at this path is a configuration error, and it must not print the same line as an empty queue or an absent one. $SL_BOUND" sidelines
  elif [ ! -f "$SL_QUEUE" ]; then
    if [ "$MODE" = phase ]; then
      # An absent queue has two very different causes, and reporting them identically is what
      # let the PREVIOUS phase's drained queue vouch for the next one: with the queue at the fixed
      # path, the row printed `N item line(s) ... zero untriaged` for a phase that had recorded
      # nothing. So when the queue
      # is absent, say whether a queue belonging to ANOTHER phase is sitting beside it -- and say how
      # many items it holds, because the legacy file can be present and EMPTY (it is, on the worktree
      # where this was written), and "belongs to another phase" with no count sends the reader to
      # rescue nothing. Filesystem globbing only: no pathspec reaches git here, which is a different
      # question from the invariant's refusal of globs (it hands its value to git).
      SL_LEFT=""
      # The family is only a family when the path is keyed. For an UNKEYED adopter, `dirname` is
      # whatever directory their single queue sits in, and globbing it would list every unrelated
      # `.md` there as "a queue belonging to ANOTHER phase" -- a reviewer measured that against
      # `.claude/*.md`. So the family scan runs only when the manifest value is keyed; the legacy
      # path is checked either way.
      #
      # `.claude/sidelines.md` is the earlier fixed path: MIGRATION SCAFFOLDING, not a correctness
      # check, and its removal is filed with a Trigger and an Exit rather than left as a comment.
      # Same `set -e` hazard as SL_WHERE below: a bare `[ … ] && VAR=…` is a standalone command,
      # and a false test aborts the script.
      SL_SCAN=".claude/sidelines.md"
      if [ "$SL_KEYED" = 1 ]; then
        SL_SCAN="$SL_SCAN $(dirname "$SL_QUEUE")/*.md"
      fi
      for _slf in $SL_SCAN; do
        # `-f` also skips a directory named `x.md` and a dangling symlink, both of which a glob can
        # return. The equality test this loop used to carry against `$SL_QUEUE` was DEAD CODE -- it
        # only runs when that path is absent -- and was removed rather than left as a guard that
        # cannot fire, which is this row's own subject.
        [ -f "$_slf" ] || continue
        _sln="$(grep -cE "$SL_ITEM_RE" "$_slf" 2>/dev/null || true)"
        SL_LEFT="${SL_LEFT}
      ${_slf} — ${_sln:-0} item line(s)"
      done
      if [ -n "$SL_LEFT" ]; then
        bad "sidelines: this phase's queue \`$SL_QUEUE\` does not exist, and a queue belonging to ANOTHER phase is sitting beside it:$SL_LEFT
      A drained queue from another phase cannot vouch for this one — its items were routed by that phase, and this phase's own discoveries were never in it. Write \`$SL_QUEUE\`, with \`- [none] <reason>\` if nothing out-of-theme surfaced. $SL_BOUND_PHASE" sidelines
      else
        bad "sidelines: \`$SL_QUEUE\` does not exist. An absent queue is NOT an empty one — it is gitignored, so it is absent in a fresh clone, in CI, and in another worktree, and reading absent as clean would pass this row exactly when the queue was lost. Write the file, with \`- [none] <reason>\` if nothing out-of-theme surfaced. $SL_BOUND" sidelines
      fi
    else
      ok "sidelines: \`$SL_QUEUE\` absent, which is fine in task mode — a task that has captured nothing has no file to show. Phase mode requires it. $SL_BOUND" sidelines
    fi
  else
    # Malformed item lines: anything opening like an item whose state token is not recognised.
    # Counted with grep rather than an awk range: an interval counter whose end condition does not
    # match the real document counts to the end of the file, which this repository has measured.
    # Checked BEFORE the token check, because a stray line is why the other checks did not see it:
    # reporting `unrecognised token` for an indented line would send the reader to the grammar when
    # the defect is the indent. `grep -n` prefixes `N:`, so the negative match carries that prefix.
    SL_STRAY="$(grep -nE "$SL_STRAY_RE" "$SL_QUEUE" 2>/dev/null | grep -vE '^[0-9]+:- \[' | head -5 || true)"
    SL_BAD="$(grep -nE "$SL_ITEM_RE" "$SL_QUEUE" 2>/dev/null | grep -vE ":$(printf '%s' "$SL_OK_RE" | sed 's/^\^//')" | head -5 || true)"
    if [ -n "$SL_STRAY" ]; then
      bad "sidelines: \`$SL_QUEUE\` has line(s) shaped like a capture but not anchored at column 0, so every other check in this row is BLIND to them — an \`untriaged\` line written this way reaches phase close while this row reports zero untriaged. An item line is exactly \`- [\` with one space, no indent and no other bullet character:
$(printf '%s\n' "$SL_STRAY" | sed 's/^/      /')
      $SL_BOUND" sidelines
    elif [ -n "$SL_BAD" ]; then
      bad "sidelines: \`$SL_QUEUE\` has item line(s) whose state token is not recognised. The seven are untriaged | landed:fix <sha> | landed:backlog <id> | landed:mainline-proposed | refused | declined | none (grammar: skills/project-lifecycle/references/where-does-this-go.md):
$(printf '%s\n' "$SL_BAD" | sed 's/^/      /')
      $SL_BOUND" sidelines
    elif [ "$MODE" != phase ]; then
      SL_N="$(grep -cE "$SL_ITEM_RE" "$SL_QUEUE" 2>/dev/null || true)"
      ok "sidelines: all ${SL_N:-0} item line(s) in \`$SL_QUEUE\` carry a recognised state token. Task mode checks WELL-FORMEDNESS ONLY — it does not ask whether anything was routed, because requiring that on the push path would make capturing a line block the next push. $SL_BOUND" sidelines
    else
      # Phase mode: the drain must have happened, and the conditional fields must be present.
      SL_UNTRIAGED="$(grep -cE '^- \[untriaged\]' "$SL_QUEUE" 2>/dev/null || true)"
      SL_NONE="$(grep -cE '^- \[none\]' "$SL_QUEUE" 2>/dev/null || true)"
      SL_ITEMS="$(grep -cE "$SL_ITEM_RE" "$SL_QUEUE" 2>/dev/null || true)"
      SL_REFUSED_BAD="$(grep -nE '^- \[refused\]' "$SL_QUEUE" 2>/dev/null | grep -vE '\| *class: *[1-4]' | head -3 || true)"
      SL_DECLINED_BAD="$(grep -nE '^- \[declined\]' "$SL_QUEUE" 2>/dev/null | grep -vE '\| *why: *[^ ]' | head -3 || true)"
      if [ "${SL_UNTRIAGED:-0}" -gt 0 ]; then
        bad "sidelines: ${SL_UNTRIAGED} line(s) in \`$SL_QUEUE\` are still \`untriaged\` at phase close. Every captured discovery needs a landing — fix now, a backlog entry, a main-line candidate PROPOSED to the human, or \`refused\` with its class. The criterion is skills/project-lifecycle/references/where-does-this-go.md. $SL_BOUND" sidelines
      elif [ "${SL_ITEMS:-0}" = 0 ]; then
        bad "sidelines: \`$SL_QUEUE\` exists but declares nothing — not one item line and not \`- [none] <reason>\`. An empty file and a phase that genuinely tripped over nothing must not look the same; say which it was. $SL_BOUND" sidelines
      elif [ -n "$SL_REFUSED_BAD" ]; then
        bad "sidelines: a \`refused\` line carries no \`class:\` naming which of the four refusal classes applies, so a rising refusal rate could not be read by class:
$(printf '%s\n' "$SL_REFUSED_BAD" | sed 's/^/      /')
      $SL_BOUND" sidelines
      elif [ -n "$SL_DECLINED_BAD" ]; then
        bad "sidelines: a \`declined\` line carries no \`why:\`, and a refusal with no reason is indistinguishable from forgetting — which is the one distinction this file exists to preserve:
$(printf '%s\n' "$SL_DECLINED_BAD" | sed 's/^/      /')
      $SL_BOUND" sidelines
      else
        # THE OUTCOME MUST HAVE REACHED THE PERMANENT RECORD, and until this existed that was
        # discipline wearing a check's clothes. The design's mode table promised phase mode
        # verified "the outcome is in the journal fragment"; `journal` occurred ZERO times in this
        # row: a drained queue with no untriaged items and NO journal fragment for the phase at all
        # still printed `✓ sidelines: N item line(s) ... zero untriaged`. The half the whole design leans on --
        # `.gitignore` and `sidelines_rationale` both say the queue is disposable BECAUSE the outcome
        # survives in the journal -- was the unguarded half.
        #
        # Reads `$J`, which this gate ALREADY resolved before any row ran (archived-slice aware), so
        # there is no second resolution to drift. Precedent: `skip_logged` greps `$J`.
        # $1 = an ERE, $2 = `i` for case-insensitive. True if ANY fragment of this phase matches.
        # `$J` is ONE file (`ls … | tail -1`) and a phase can have several fragments --
        # so an outcome split across them is a correct record and must not red. The SAME
        # search is used for the heading and for the ids: an independent reviewer pointed out that
        # checking the heading against `$J` alone, while ids were searched across every fragment,
        # would red a phase that wrote its outcome section in an earlier fragment.
        sl_in_journal() {
          # An explicit `if`, not `[ … ] && VAR=…`: both call sites are condition contexts, which
          # disables `set -e` inside a function body, so a bare `&&` would work HERE and break the
          # moment this function is called as a plain statement. A guard that depends on its
          # caller's context is the shape this row exists to refuse.
          _slgi=""
          if [ "${2:-}" = i ]; then _slgi="-i"; fi
          [ -n "${J:-}" ] && [ -f "$J" ] && grep -qE $_slgi "$1" "$J" 2>/dev/null && return 0
          for _sljf in "$JD"/*phase-"$PHASE"-*.md; do
            [ -f "$_sljf" ] || continue
            grep -qE $_slgi "$1" "$_sljf" 2>/dev/null && return 0
          done
          [ -n "${JSLICE:-}" ] && [ -f "$JSLICE" ] && grep -qE $_slgi "$1" "$JSLICE" 2>/dev/null && return 0
          return 1
        }
        # Where the row actually looked, named in both the red and the green so neither claims a
        # file it did not read.
        # Built with explicit `if`s, NOT with `$(cond && printf …)`. This script runs under
        # `set -euo pipefail`, and an ASSIGNMENT takes the exit status of its command substitution
        # -- so `SL_WHERE="$(… && printf …)"` with a false condition KILLS THE GATE. Measured: the
        # first version of this line aborted every run where `$JSLICE` was empty (i.e. nearly all of
        # them) after row 12, printing neither row 13 nor the final PASS/FAIL summary. The same
        # construct is safe inside an `ok "…"` argument, which is why it appears there -- the status
        # of a substitution inside a command's argument is not the command's status.
        SL_WHERE="\`$J\`"
        if ls "$JD"/*phase-"$PHASE"-*.md >/dev/null 2>&1; then
          SL_WHERE="$SL_WHERE plus every \`$JD/*phase-$PHASE-*.md\`"
        fi
        if [ -n "${JSLICE:-}" ]; then
          SL_WHERE="$SL_WHERE plus the archived slice"
        fi
        SL_JBAD=0
        if [ -z "${J:-}" ]; then
          # Row 5 reds on this too, with its own reason. This row still refuses to print a green it
          # cannot support: without this branch, "no journal at all" is the ONE input for which the
          # outcome check would pass by having nothing to read.
          bad "sidelines: the drain cannot be verified — there is no journal fragment for phase ${PHASE}, so this row has nothing to read the outcome from. The queue is disposable BECAUSE the outcome is permanent; with no fragment, nothing is permanent. (Row 5 reds on the same cause with its own message.) $SL_BOUND_PHASE" sidelines
          SL_JBAD=1
        else
          # The outcome section. Recognised by its HEADING, and the separator is tolerated because a
          # space-only pattern was MEASURED to miss the real thing: the real fragment writes
          # `side-discovery`, so `side discover` scored 0 hits on it and would have reddened a
          # correct, already-merged record. That near-miss was caught by an independent cross-check
          # before it shipped, not after.
          if ! sl_in_journal '^#{1,6}[[:space:]].*side[ -]?discover' i; then
            bad "sidelines: no side-discovery outcome section in this phase's journal — searched $SL_WHERE. The queue is working state and is thrown away; the phase's OUTCOME is what survives, and this row now requires it to exist rather than trusting that someone wrote it. Add a heading naming side discoveries, with what each item's landing was. $SL_BOUND_PHASE" sidelines
            SL_JBAD=1
          fi
          # Every landing id must appear in the record. TWO matchers, and the difference is measured:
          #   backlog id -- needs a RIGHT boundary. A plain substring search for `B7012` returned 3
          #     hits on the real fragment, every one of them inside `B7126`, so `B7126` would have
          #     vouched for an id nobody recorded.
          #   fix sha -- LEFT boundary only, matched on the first 7 characters. The journal routinely
          #     writes the short form while the queue may carry the long one; a right boundary would
          #     red a correct record whenever the next character of a full sha happened to be a
          #     digit. The cost is that two shas sharing 7 characters satisfy each other, which is
          #     the same abbreviation git itself prints here.
          SL_MISS=""
          for _slid in $(grep -oE '^- \[landed:backlog [A-Z][0-9.]+\]' "$SL_QUEUE" 2>/dev/null | sed -E 's/^- \[landed:backlog //; s/\]$//'); do
            # The id's own `.` is a regex wildcard if it reaches the pattern raw: `B7012.1` would then
            # match `B1231`. Escaped before use.
            _slide="$(printf '%s' "$_slid" | sed 's/\./\\./g')"
            # The RIGHT boundary rejects a digit, and rejects `.` only when a digit follows it.
            # Found by an independent reviewer and confirmed by probe: the first version used
            # `([^0-9.]|$)`, under which `landed as B7389.` -- an id at the end of a sentence --
            # scored 0, so a CORRECT journal would have been reddened. The golden control passed
            # only because none of its ids sits at a sentence end, i.e. the check was shipped green
            # by luck. The dotted form still cannot be satisfied by a longer id: `B7012` scores 0
            # against a line holding only `B7126`, `B1234` and `B7012.1`, while `B7012.1` scores 1
            # against itself.
            sl_in_journal "(^|[^A-Za-z0-9])${_slide}(\$|[^0-9.]|\.\$|\.[^0-9])" || SL_MISS="$SL_MISS ${_slid}"
          done
          for _slsha in $(grep -oE '^- \[landed:fix [0-9a-f]{7,40}\]' "$SL_QUEUE" 2>/dev/null | sed -E 's/^- \[landed:fix //; s/\]$//'); do
            # Bash substring, not `cut -c1-7`: that form is banned by shape (scripts/utf8-text.sh)
            # B7146) because it counts bytes under GNU coreutils and characters on BSD. The value is
            # `[0-9a-f]{7,40}` by the grep that produced it, so this needs no exemption -- and an
            # exemption would be a hole where a plain expansion does the job with no subprocess.
            _slp="${_slsha:0:7}"
            sl_in_journal "(^|[^0-9a-f])${_slp}" || SL_MISS="$SL_MISS ${_slp}"
          done
          if [ -n "$SL_MISS" ]; then
            bad "sidelines: this phase's journal does not name these landing id(s), so the queue says they were routed and the permanent record does not:${SL_MISS}
      Searched $SL_WHERE. An id counts bare, at the end of a sentence, in a table cell, in a link, or as \`[[id]]\`. $SL_BOUND_PHASE" sidelines
            SL_JBAD=1
          fi
        fi
        # NOT an elif chain on purpose: a run that is missing BOTH the section and an id prints both,
        # because "fix the first thing" costs another full gate run to discover the second.
        if [ "$SL_JBAD" = 0 ]; then
          ok "sidelines: ${SL_ITEMS} item line(s) in \`$SL_QUEUE\`, zero untriaged$([ "${SL_NONE:-0}" -gt 0 ] && printf ' (and the explicit \`[none]\` verdict is present)'), every \`refused\` carries its class and every \`declined\` its reason, and the outcome reached this phase's journal — a side-discovery section exists and every landing id appears, somewhere in $SL_WHERE. $SL_BOUND. $SL_BOUND_PHASE. $SL_BOUND_HEADING" sidelines
        fi
      fi
    fi
  fi
fi

# 14. ui-mock-contract. A UI-changing phase must carry a user-CONFIRMED mock as the UI
#     contract -- a mock artifact LINK embedded in the story/spec plus a CHECKED confirmation
#     marker -- so the builder and the acceptance verifier diff against the mock, not prose.
#     ARMED BY `ui_change:true`, read at the check-set so a non-UI phase prints SKIPPED and never
#     vanishes. WHAT IT VERIFIES IS PRESENCE, AND THE ✓ SAYS SO: a mock link + a checked `- [x]`
#     box are present. It CANNOT verify the user actually confirmed -- that half is a human marker,
#     the same surface as every human-approval marker in this skill. A pass read as "the user
#     signed off on this exact mock" is the claim-wider-than-mechanism failure this repo files
#     against itself.
if [ "$RUN_UI_MOCK" = 1 ]; then
  UIM_FILES=""
  for _uig in "$(g user_story_glob)" "$(g phase_docs_glob)"; do
    [ -n "$_uig" ] || continue
    # shellcheck disable=SC2086
    set -- $_uig
    for _uif in "$@"; do [ -f "$_uif" ] && UIM_FILES="$UIM_FILES $_uif"; done
  done
  if [ -z "${UIM_FILES# }" ]; then
    bad "ui-mock-contract: \`ui_change:true\` is declared but no story or spec file resolves via \`user_story_glob\`/\`phase_docs_glob\` for phase $PHASE -- there is nowhere for the UI contract to live"
  else
    # shellcheck disable=SC2086
    UIM_LINK="$(grep -hiE '(mock|ui contract).*\]\([^)]+\)' $UIM_FILES 2>/dev/null | head -1 || true)"
    # shellcheck disable=SC2086
    # Require BOTH "confirm" and "mock" on the checked line, in either order. An earlier pattern
    # accepted `(confirm|signed).*(mock|ui)`, and the `ui` alternative matched the letters inside
    # "build"/"guide"/"quick", so `- [x] Reviewer confirmed the build passes` -- a checked box with
    # nothing to do with the mock -- greened this check (caught in review). "mock" is mandatory now.
    UIM_CONFIRM="$(grep -hiE '^[[:space:]]*- \[x\].*confirm.*mock|^[[:space:]]*- \[x\].*mock.*confirm' $UIM_FILES 2>/dev/null | head -1 || true)"
    if [ -z "$UIM_LINK" ]; then
      bad "ui-mock-contract: no confirmed-mock artifact LINK in the story/spec for phase $PHASE (a \`[label](path-or-url)\` on a Mock / UI Contract line). A prose description of the UI is exactly what this check rejects -- build the mock, embed its link"
    elif [ -z "$UIM_CONFIRM" ]; then
      bad "ui-mock-contract: a mock link is present but no CHECKED user-confirmation marker (\`- [x] … confirmed … mock\`) -- \"approved-in-concept\" words are not confirmation. The machine verifies the box is checked; it cannot verify the user truly confirmed"
    else
      # the approved visual must land INLINE in the spec/story (references/output-format.md
      # Artifact 1), not only be linked. EXISTENCE of a Markdown image `![alt](src)` or an HTML
      # `<img` tag -- never that it is the right image (human marker, same boundary as above).
      # shellcheck disable=SC2086
      UIM_IMG="$(grep -hE '!\[[^]]*\]\([^)]+\)|<img[[:space:]]' $UIM_FILES 2>/dev/null | head -1 || true)"
      if [ -z "$UIM_IMG" ]; then
        bad "ui-mock-contract: no inline image embed (\`![alt](path-or-url)\`) in the story/spec for phase $PHASE -- the approved mock/screenshot must be embedded in the final spec, a link alone is not the visual landing in the spec. EXISTENCE is what is checked; whether it is the right image stays a human call"
      else
        ok "ui-mock-contract: a mock artifact link, a checked user-confirmation marker AND an inline image embed are present for phase $PHASE -- PRESENCE/EXISTENCE only, NOT proof the user confirmed this exact mock or that the embedded image is the approved one (that half is a human marker, by design)"
      fi
    fi
  fi
fi

# 15. story-driven-smoke. A Track A manual smoke must WALK THE USER STORY -- every
#     acceptance-criterion id in the story appears in the Track A checklist -- so "smoke passed"
#     means the promises were walked, not that some steps ran. ARMED BY `smoke_a_glob` (a project
#     that configures a Track A smoke). It verifies each AC id is NAMED in Track A; it CANNOT verify
#     the step walked the UI correctly -- the human smoke run does that. Presence, not proof. When
#     armed but there is no story to drive it (exempt_user_story or no user_story_glob), it prints a
#     visible ⊘ skip rather than a pass -- "off" and "nothing to check" must not look the same.
if [ "$RUN_STORY_SMOKE" = 1 ]; then
  SDS_STORY_GLOB="$(g user_story_glob)"
  SDS_SMOKE_GLOB="$(g smoke_a_glob)"
  SDS_EXEMPT="$(jq -r '.exempt_user_story // false' "$M" 2>/dev/null || echo false)"
  if [ "$SDS_EXEMPT" = "true" ] || [ -z "$SDS_STORY_GLOB" ]; then
    echo "⊘ story-driven-smoke: \`smoke_a_glob\` is declared but there is no user story to drive it (exempt_user_story:true or no \`user_story_glob\`) -- skipped, not a pass"
  else
    # shellcheck disable=SC2086
    set -- $SDS_STORY_GLOB
    SDS_STORY_N=$#
    SDS_STORY="${1:-}"
    # shellcheck disable=SC2086
    set -- $SDS_SMOKE_GLOB
    SDS_SMOKE="${1:-}"
    if [ "$SDS_STORY_N" -gt 1 ]; then
      bad "story-driven-smoke: \`user_story_glob\` matched $SDS_STORY_N files for phase $PHASE -- exactly one is required, never a silent pick (check 10 also guards this; kept here so check 15 is correct in isolation)"
    elif [ "$#" -gt 1 ]; then
      bad "story-driven-smoke: \`smoke_a_glob\` matched $# Track A files for phase $PHASE -- exactly one is required, never a silent pick"
    elif [ ! -f "$SDS_STORY" ]; then
      bad "story-driven-smoke: no user story resolves for phase $PHASE via \`$SDS_STORY_GLOB\` -- a Track A smoke is armed but there is no story to walk (set exempt_user_story:true if this phase legitimately has none)"
    elif [ ! -f "$SDS_SMOKE" ]; then
      bad "story-driven-smoke: no Track A smoke file resolves for phase $PHASE via \`$SDS_SMOKE_GLOB\` -- the user-visible phase has not written its manual smoke"
    else
      SDS_ACS="$(grep -oE '\*\*AC[0-9]+' "$SDS_STORY" 2>/dev/null | grep -oE 'AC[0-9]+' | sort -u || true)"
      if [ -z "$SDS_ACS" ]; then
        bad "story-driven-smoke: no acceptance-criterion ids (\`**AC1**\`, …) found in the user story \`$SDS_STORY\` -- a story with no numbered ACs cannot drive a smoke"
      else
        SDS_MISSING=""
        for _sdsac in $SDS_ACS; do
          # Explicit boundary, not `grep -qw`: -w treats `.` as a word edge, so a sub-id `AC1.2`
          # would satisfy the parent `AC1`. The id must not be followed by a digit, letter or `_`, nor by `.`+digit (a sub-id); a sentence-final `AC1.` still matches.
          grep -Eq -- "(^|[^[:alnum:]_])${_sdsac}($|[^[:alnum:]_.]|[.]([^[:digit:]]|$))" "$SDS_SMOKE" 2>/dev/null || SDS_MISSING="$SDS_MISSING $_sdsac"
        done
        if [ -n "${SDS_MISSING# }" ]; then
          bad "story-driven-smoke: Track A \`$SDS_SMOKE\` does not name these user-story AC id(s):${SDS_MISSING} -- the smoke does not walk the whole story, so those promises ship unwalked. Add a step per AC"
        else
          ok "story-driven-smoke: Track A \`$SDS_SMOKE\` names every user-story AC id ($(printf '%s' "$SDS_ACS" | tr '\n' ' ' | sed 's/ $//')) -- NAMED, not proof each step walked the UI correctly (the human smoke run does that)"
        fi
      fi
    fi
  fi
fi

# 9. validator_input_paths_rationale: the manifest must carry the load-bearing argument
#    for why test_evidence_inputs stays narrow (tracked-only). Content-checked, not just
#    presence: a placeholder string must not satisfy this row.
#
#    SHAPE-checked, not VALUE-checked. Requiring the literal digits
#    of one particular measurement, with a proximity window between them, would be wrong twice:
#    an honest rewording that moves the words further apart would be REJECTED, and
#    keying on literal numbers means the next honest RE-measurement (a tree grows;
#    the counts will change) is GUARANTEED to fail unless the stale digits are kept forever — the
#    check would punish updating and reward staleness. So this row asserts only the SHAPE of a
#    measurement argument (at least two numbers, plus the tracked-surface word "track...", with
#    no proximity requirement), not that any particular numbers appear, and not that the
#    measurement is still current or true — the ✓/✗ text says exactly that and no more.
#
#    This row rides with check 7 (RUN_EVIDENCE), not with check 8. It is the
#    declared argument for check 7's OWN input list, so on a run where check 7 does not fire it
#    would be asserting the shape of a rationale for a fingerprint nobody computed.
#
#    Also in the same design: the row is ALSO gated on a present, NON-EMPTY `test_evidence_inputs`. Until
#    p37 it fired on RUN_EVIDENCE alone, so a manifest that narrowed nothing was still required
#    to argue for a narrowing it had not made. The conformance suite reached that independently
#    on its first run, which is the first thing an independently-authored requirement caught that
#    a comparison between the two gates could not. The four edges are RESOLVED here rather than
#    left to judgement, and each has its own assertion in scripts/test_gate_conformance.py:
#
#      absent / null  -> DOES NOT FIRE. Nothing was narrowed, so there is nothing to argue for.
#      []             -> DOES NOT FIRE. An empty array is not a narrowing.
#      non-array      -> DOES NOT FIRE from this row, and the reason is NOT "nothing was
#                        narrowed" -- somebody who writes `"test_evidence_inputs": "src/**"` is
#                        plainly trying to narrow. It does not fire because the VALUE itself is
#                        rejected as malformed, which names the actual problem; a second row
#                        demanding a rationale on top would name a fix that does not fix it.
#                        MEASURED SEQUENCING, because it reads as silence and is not: that
#                        rejection sits AFTER the evidence-file check, so a repo with no evidence
#                        file yet is told about the missing evidence first and about the malformed
#                        value on its next run. The gate is red either way. Surfaced by a blind
#                        cross-family review that called it a silent pass; it is a DEFERRED report,
#                        and the difference was settled by running both cases, not by argument.
#      ["  "]         -> FIRES. This IS a declared narrowing, merely a broken one — and that is
#                        how the freshness check already treats it rather than a second answer
#                        invented here: `evidence_digest` word-splits the glob list, gets zero
#                        pathspecs, and returns the EMPTY- sentinel, which check 7 rejects as a
#                        declared-but-matching-nothing narrowing. Declared-and-broken is not
#                        undeclared.
# p30: echo a manifest value back to the author, safely, using nothing but jq.
#
# WHY jq AND NOT `cut`/`head`. This repository shipped `scripts/utf8-text.sh` because `cut -c`
# truncates by BYTES and sliced a CJK title mid-character. The gates cannot source that
# file -- the canonical one is a self-contained script an adopter copies, and reaching outside it
# would make the gate depend on this repository. jq is already in the dependency envelope and
# slices strings by CODEPOINT, so it solves both halves with no new dependency.
#
# WHY `\p{Cc}` AND NOT A PATTERN FOR ANSI SEQUENCES, measured rather than assumed. Printing
# untrusted text containing escape sequences to a terminal is CWE-150, with live CVEs. On a fixture
# whose escape sequence straddles the truncation point:
#
#     strip then truncate, this class-based stripper       -> 0 ESC bytes
#     truncate then strip, this class-based stripper       -> 0 ESC bytes
#     truncate then strip, a whole-CSI-pattern stripper    -> 1 ESC byte   <- the real failure
#
# So the load-bearing property is that the stripper matches the CHARACTER, not the sequence: a bare
# ESC left behind by a cut is still removed. Strip-first is kept because it is easier to reason
# about, but the order is not what makes this safe and this comment must not be read as saying so.
#
# `\p{Cc}` is Unicode category Control -- both the C0 range and C1. An earlier attempt spelled the
# same class as a bracket range written with backslash-u escapes. It LOOKS right and silently
# destroyed the text: Oniguruma does not accept `\uXXXX`, so the class degenerated into ASCII
# ranges and ate the digits and letters this echo exists to show. It was caught by reading the
# output, not by the expression failing -- it never failed.
rationale_echo() {
  jq -r --argjson n 100 '
      .validator_input_paths_rationale
    | ( if   type == "object" then (.why // "") | (if type == "array" then map(tostring) | join(" ") else tostring end)
        elif type == "array"  then map(tostring) | join(" ")
        else tostring end )
    | gsub("\\p{Cc}"; "")
    | if length > $n then .[0:$n] + " [truncated]" else . end
  ' "$M" 2>/dev/null || printf '<unreadable>'
}
if [ "$RUN_EVIDENCE" = 1 ] \
   && [ "$(jq -r '.test_evidence_inputs | type' "$M" 2>/dev/null || echo null)" = array ] \
   && [ "$(jq -r '.test_evidence_inputs | length' "$M" 2>/dev/null || echo 0)" -gt 0 ]; then
RAT_TYPE="$(jq -r '.validator_input_paths_rationale | type' "$M" 2>/dev/null || echo null)"
# p30: the dispatch below is the SAME logic as the canonical gate's, duplicated because the
# two gates are separate artifacts that cannot share source. What must never differ is the
# BEHAVIOUR, and scripts/test_gate_conformance.py authors each requirement once and runs it
# against each home alone -- a change landing here and not there goes red, which is how this
# port was driven rather than eyeballed.
# p30 (review): the help/note tail below was written out in full in EACH of check 9's three
# refusal rows, in both gate homes -- six copies of the same ~500 characters. It had already
# drifted once: two copies carried the "(here: N files)" parenthetical and the third did not,
# and nothing distinguishes the three branches' tails from each other, so a reviewer found the
# drift rather than a test. Built once here instead. This is INTRA-file only; the two homes stay
# separate artifacts, and cross-home agreement is what test_gate_conformance.py holds.
RAT_SHAPE='"validator_input_paths_rationale": {"surface_total": <number greater than 0>, "basis": "tracked-files"|"all-files"|"glob-set"|"explicit-path-list", "why": ["<free prose, any language>"]}'
RAT_TAIL="help: paste this and edit the numbers -- $RAT_SHAPE -- and do NOT write surface_kept, this gate derives it (here: $(evidence_kept_count) files) | note: deleting test_evidence_inputs silences this row, and it ALSO drops the freshness check back to the legacy mtime comparison, which false-PASSES by construction in a fresh clone or CI. NOTE: this gate no longer requires Arabic numerals or the English word \"tracked\" anywhere -- that rule was removed in p30 because it refused honest arguments written in other languages, and because it was measured to pass strings that say nothing. Write why in whatever language you think in; this gate reads none of it."
case "$RAT_TYPE" in
  object)
    # The declared members, each read by name. Every jq read is guarded: a read that exits
    # non-zero under `set -euo pipefail` would abort the whole gate with a raw trace instead of
    # printing this row, which is the class the legacy branch's `|| RAT_JOINED="__ERR__"` guards.
    RAT_TOTAL_TYPE="$(jq -r '.validator_input_paths_rationale.surface_total | type' "$M" 2>/dev/null || echo null)"
    RAT_TOTAL="$(jq -r '.validator_input_paths_rationale.surface_total // 0' "$M" 2>/dev/null || echo 0)"
    RAT_BASIS="$(jq -r '.validator_input_paths_rationale.basis // ""' "$M" 2>/dev/null || echo "")"
    # "an array of strings, at least one of which says something" -- in ONE jq expression, so the
    # sub-conditions cannot drift apart across three shell reads.
    #
    # NOT "every element non-empty", and the difference was found in use rather than by
    # design: this repository's own `why` is a multi-line prose block that uses empty strings as
    # PARAGRAPH SEPARATORS, and the first version of this rule refused it. The property that
    # actually matters is that the value says something, so `["", "", "x"]` passes and
    # `["", "  "]` does not. Elements must still all be strings -- a number in there is a
    # malformed value, not a formatting choice.
    RAT_WHY_OK="$(jq -r '.validator_input_paths_rationale.why | if type=="array" and length>0 and (all(.[]; type=="string")) and (any(.[]; gsub("\\s";"")|length>0)) then "yes" else "no" end' "$M" 2>/dev/null || echo no)"
    RAT_HAS_KEPT="$(jq -r 'if (.validator_input_paths_rationale|has("surface_kept")) then "yes" else "no" end' "$M" 2>/dev/null || echo no)"
    RAT_MISSING=""
    # A declared surface_kept is REFUSED rather than ignored. Accepting-and-ignoring it would let
    # a stale copied number sit in the manifest looking authoritative while nothing reads it --
    # which is exactly the stale-count shape this change exists to remove.
    [ "$RAT_HAS_KEPT" = yes ] && RAT_MISSING="$RAT_MISSING surface_kept-is-derived-remove-it"
    [ "$RAT_TOTAL_TYPE" = number ] || RAT_MISSING="$RAT_MISSING surface_total-must-be-a-json-number"
    if [ "$RAT_TOTAL_TYPE" = number ]; then
      # `jq` may print a float; compare in jq rather than in `[ ]`, which is integer-only.
      [ "$(jq -r '.validator_input_paths_rationale.surface_total | if . > 0 then "yes" else "no" end' "$M" 2>/dev/null || echo no)" = yes ] \
        || RAT_MISSING="$RAT_MISSING surface_total-must-be-greater-than-zero"
    fi
    case "$RAT_BASIS" in
      tracked-files|all-files|glob-set|explicit-path-list) ;;
      *) RAT_MISSING="$RAT_MISSING basis-must-be-one-of-tracked-files|all-files|glob-set|explicit-path-list" ;;
    esac
    [ "$RAT_WHY_OK" = yes ] || RAT_MISSING="$RAT_MISSING why-must-be-a-non-empty-array-of-non-empty-strings"
    if [ -z "$RAT_MISSING" ]; then
      ok "validator_input_paths_rationale: surface_kept=$(evidence_kept_count) files, DERIVED by this gate from the declared pathspecs; surface_total=$RAT_TOTAL and basis=$RAT_BASIS are DECLARED figures this gate only type-checked, not audited; why is free prose in any language and is checked for presence only"
    else
      bad "validator_input_paths_rationale [check9-object] declares a narrowing, so it must carry the argument for it | what this manifest has: $(rationale_echo) | what is missing:$RAT_MISSING | $RAT_TAIL"
    fi
    ;;
  array)
    # LEGACY SHAPE. Still accepted, deliberately and for a stated window: this repository is the
    # only KNOWN runner of this check, but the canonical gate is copied by adopters nobody can
    # enumerate -- unknown population, not zero population. The window's end condition is filed
    # separately, because "for a window" with no trigger is an open-ended commitment dressed as a
    # bounded one.
    #
    # `|| RAT_JOINED="__ERR__"`: `jq join` EXITS NON-ZERO (not just empty) when the array holds a
    # non-string element -- `echo '{"r":[1,{"a":1}]}' | jq -r '.r|join(" ")'` exits 5 -- and under
    # `set -euo pipefail` a bare assignment would abort the whole gate with a raw jq trace instead
    # of printing this row. The sentinel routes it into the shape check, where zero numbers and no
    # "track" fail closed.
    RAT_JOINED="$(jq -r '.validator_input_paths_rationale | join(" ")' "$M" 2>/dev/null)" || RAT_JOINED="__ERR__"
    RAT_NUM_COUNT="$(printf '%s' "$RAT_JOINED" | grep -oE '[0-9]+' 2>/dev/null | wc -l | tr -d ' ')" || RAT_NUM_COUNT=0
    if [ "$RAT_JOINED" != "__ERR__" ] && [ "${RAT_NUM_COUNT:-0}" -ge 2 ] && printf '%s' "$RAT_JOINED" | grep -qiE 'track'; then
      # DEPRECATION, NOT REMOVAL: this must never touch $fail. A warning that fails the build is
      # a removal wearing a warning's words. `warn` is warn-only by construction (see its
      # definition), and the test for this row asserts on the row's TYPE, not on the substring --
      # this repository has measured an entire suite staying green while a row flipped from bad
      # to warn, because every assertion keyed on whether the line appeared.
      warn "[p30-deprecated-array-shape] validator_input_paths_rationale is the DEPRECATED array-of-strings shape. It still passes, and its old rule still applies to it (at least two ASCII digits plus the English word \"track\") -- which is the rule p30 replaced because it refuses honest arguments written in other languages. Migrate to the object shape -- paste this and edit the numbers: \"validator_input_paths_rationale\": {\"surface_total\": <number>, \"basis\": \"tracked-files\", \"why\": [\"<your existing prose, unchanged, in any language>\"]}. Do not add surface_kept; this gate derives it (here: $(evidence_kept_count) files)"
    else
      bad "validator_input_paths_rationale [check9-legacy] is the deprecated array shape and does not satisfy even that shape own rule | what this manifest has: $(rationale_echo) | what is missing: at-least-two-ascii-digits-and-the-english-word-track -- which is precisely the language-bound rule you should stop trying to satisfy | $RAT_TAIL"
    fi
    ;;
  *)
    # Neither object nor array -- including absent (jq prints "null"). Named as malformed rather
    # than silently treated as "no narrowing to argue for": the manifest DID declare a narrowing
    # (this branch is gated on that), so the argument is owed.
    bad "validator_input_paths_rationale [check9-type] declares a narrowing but the value is $RAT_TYPE | what this manifest has: $(rationale_echo) | what is missing: the-value-must-be-an-object -- an array of strings is the deprecated shape and still works | $RAT_TAIL"
    ;;
esac
fi  # end check 9 (RUN_EVIDENCE)

# context-floor arming row — WARN-ONLY, three states (not wired · wired · wired but inert: jq
# missing). Defined with the helpers above, where its rationale, the PATH blind spot the ✓ must
# not outrun, and the byte-identity contract with references/close-gate.md are written out.
#
# Called unconditionally, in EVERY gating mode — not gated on a RUN_* flag. The check-set table
# above selects the rows that are properties of a PHASE's artifacts; this one is a property of
# the machine the gate is running on, which is the same fact in task, phase and diff mode. The
# pre-push hook runs `task` on every push, so this is also the only placement in which the
# warning reaches the human more than once per milestone.
floor_arming_row

# ---------------------------------------------------------------------------------------------
# retention hot-cap rows — THESE FAIL THE GATE. That is the one deliberate difference
# from the canonical variant, and it is written here rather than left to a reader to measure.
# ---------------------------------------------------------------------------------------------
#
# WHY THESE ROWS EXIST AT ALL. `retention.hot_caps` is documented in `references/retention.md`
# §"Policy keys" and declared in `.claude/close-gate.json` -- and until recently this file
# contained the string `hot_caps` ZERO times. Every declared entry was inert in this variant: a config
# that looked configured and a cap that looked enforced.
#
# The cost was paid, not predicted. When the journal/qa-log drain stopped running, the hot
# documents grew far past their caps while EVERY close-gate run printed green. The
# drain script itself worked; what was missing is the only mechanism that could notice nobody
# ran it. Clearing the backlog by hand is stop-the-bleeding; without these rows it recurs.
#
# WHY THEY FAIL INSTEAD OF WARNING, and why that is not a silent divergence from canonical.
# The canonical gate embedded in `references/close-gate.md` says `WARN-ONLY (never flips $fail)`
# and its own self-test asserts "over-cap doc warns without failing". This repo refuses that
# reading: "the gate can read hot_caps" tests a parser, not a guarantee. The failure path must
# be exercised: push a hot document over budget and the gate must go RED. A check downgraded to
# warn-only is a check that never reds.
#
# So a straight port would NOT have made the two variants stop disagreeing; it would have moved
# the disagreement from "does the row exist" to "how severe is it" — the original complaint, one
# level up. There are two acceptable resolutions (mark every key with the gate
# variant that reads it, OR make the variants stop disagreeing) and this phase does BOTH: the rows fail
# here, and `references/retention.md` §"Policy keys" states the severity difference with its
# reason. A documented divergence is a different object from an undocumented one.
#
# ENVELOPE: jq + coreutils only. No python3 (CLAUDE.md), and `cap_val`/`cap_none` are kept
# byte-comparable with canonical's so the two variants stay diff-able rather than merely similar.
#
# cap_val: read retention.hot_caps.<key>[0|1], default when absent. jq's null-safe chaining means
# a missing `retention` block never errors — the rows run with zero configuration.
cap_val()  { jq -r "(.retention.hot_caps.$1[$2])? // $3" "$M" 2>/dev/null; }
cap_none() { [ "$(jq -r ".retention.hot_caps.$1 // empty" "$M" 2>/dev/null)" = "none" ]; }

# ONE path for every over-cap verdict, so a subject cannot be added later with a different
# severity by accident. `bad` (not `warn`) is the whole point of this block.
cap_over() { # $1=label $2=over-description
  bad "$1 over hot cap ($2) — drain at milestone close, or declare retention.hot_caps.<key>: \"none\" with a written reason"
}

# A FILE's cap: lines and KB, either dimension, 0 means unlimited for that dimension.
cap_file() { # $1=path $2=hot_caps-key $3=default-lines $4=default-kb $5=label
  [ -f "$1" ] || return 0
  if cap_none "$2"; then ok "$5 exempt (retention.hot_caps: none)"; return 0; fi
  _ml="$(cap_val "$2" 0 "$3")"; _mk="$(cap_val "$2" 1 "$4")"
  _l=$(wc -l < "$1" | tr -d ' '); _k=$(( $(wc -c < "$1") / 1024 )); _over=""
  [ "$_ml" -gt 0 ] && [ "$_l" -gt "$_ml" ] && _over="lines $_l>$_ml"
  [ "$_mk" -gt 0 ] && [ "$_k" -gt "$_mk" ] && _over="${_over:+$_over, }size ${_k}K>${_mk}K"
  if [ -n "$_over" ]; then cap_over "$5" "$_over"; else ok "$5 under hot cap"; fi
}

# A DIRECTORY's cap: KB of CONTENT only. The lines dimension is meaningless for a directory total.
#
# MEASURES CONTENT BYTES, not `du` allocated blocks. `du -sk` reports blocks: a directory of
# many tiny fragments rounds each file up to a filesystem block (4 K here) and reports a size far
# above the bytes it holds. Measured on phase skill-diet-baseline: 10 qa-log fragments,
# 31 K of content, reported 52 K by `du` — a 50 K cap refused a phase whose content was well under
# it, on a feature branch where a drain is banned and the other fragments belong to merged phases.
# The cap measured the wrong number. `find -type f -exec cat {} + | wc -c` sums the real content, so
# the cap polices bytes — matching cap_file above and the file cap's own evidence (`find | cat | wc -c`).
# `-exec cat {} +` invokes cat only when files exist, so an empty directory yields a clean 0 (cat is
# never run against a terminal). Canonical (references/close-gate.md) measures the same way as of
# This cap; the two variants stay comparable in MEASUREMENT and differ only in SEVERITY — this one fails
# the gate, canonical warns (references/retention.md §"Which gate variant reads each key").
cap_dir() { # $1=path $2=hot_caps-key $3=default-kb $4=label
  [ -d "$1" ] || return 0
  if cap_none "$2"; then ok "$4 exempt (retention.hot_caps: none)"; return 0; fi
  _mk="$(cap_val "$2" 1 "$3")"
  # FAIL-CLOSED read (flagged in review): if any fragment cannot be read, cat exits non-zero and
  # `find -exec … +` propagates it, so we RED rather than silently undercount. A swallowed read
  # error would count the unreadable file as 0 bytes and let a real overflow pass — the fail-open a
  # gate must never have, and one `du -sk` did not have (it reads block allocation, not content).
  # stderr stays quiet; the VERDICT is what goes loud. `</dev/null` keeps cat off the terminal.
  _szt="$(mktemp)"
  if find "$1" -type f -exec cat {} + </dev/null >"$_szt" 2>/dev/null; then
    _k=$(( $(wc -c < "$_szt") / 1024 )); rm -f "$_szt"
  else
    rm -f "$_szt"
    bad "$4 cannot be measured — a file under \`$1\` could not be read; a content-byte cap that silenced that would undercount and pass a real overflow"
    return 0
  fi
  if [ "$_mk" -gt 0 ] && [ "$_k" -gt "$_mk" ]; then cap_over "$4" "size ${_k}K>${_mk}K"
  else ok "$4 under hot cap"; fi
}

# The subjects. RESUME.md and the status doc are FILES (lines + KB); the journal, qa-log and
# changelog hot zones are DIRECTORY totals. `$JD` was resolved above at the journal check.
#
# RESUME.md: absent in a worktree by construction — it is gitignored and lives in the main
# checkout only. `cap_file` returns early on a missing file, so this row is simply silent
# there rather than failing, and that is stated because "absent" and "under cap" are different
# facts and only one of them is being asserted.
cap_file "RESUME.md" resume 200 25 "RESUME.md"
_sd="$(g status_doc 2>/dev/null)"; _sd="${_sd:-docs/STATUS.md}"
cap_file "$_sd" status 300 30 "status doc"
#
# TWO SUBJECTS DIFFER FROM CANONICAL, and both differences are deliberate rather than drift.
# They are written here because the next person to diff the two variants will find them, and a
# difference nobody wrote down reads as a port that went wrong.
#
#   ADDED — `CHANGELOG.md` the FILE. Canonical caps only `changelog.d/` (the fragment dir). This
#   repo's policy declares a `changelog` cap and means the monolith by it; leaving the monolith
#   uncapped would make the declared key inert, which is the whole defect
#   this row exists to close. It SHARES the `changelog_hot` key with the dir row below, so one
#   `changelog_hot: "none"` exempts file and dir together — the same shared-key behaviour
#   canonical already gives qa-log's monolith and dir, kept rather than invented.
#
#   RESTORED — `docs/brainstorming-qa-log.md`, the qa-log monolith. The first draft of this port
#   capped only the qa-log DIRECTORY and dropped this row; the omission was caught by diffing the
#   subject lists against canonical, not by a test, and it is listed as a finding rather than
#   quietly fixed because "the port is complete" was asserted once before it was true. It is
#   small here, far under cap, so the restored row is green and proves nothing on its own —
#   which is exactly why the omission was invisible.
cap_file "CHANGELOG.md" changelog_hot 0 50 "CHANGELOG.md"
cap_file "docs/brainstorming-qa-log.md" qa_log_hot 0 50 "qa-log monolith"
cap_dir "$JD" journal_hot 100 "journal hot zone"
_qd="$(g retention.qa_log_dir 2>/dev/null)"; _qd="${_qd:-docs/qa-log.d}"
cap_dir "$_qd" qa_log_hot 50 "qa-log hot zone"
_cd="$(g retention.changelog_dir 2>/dev/null)"; _cd="${_cd:-changelog.d}"
cap_dir "$_cd" changelog_hot 50 "changelog hot zone"

echo "──"
# THE ONLY PLACE THIS IS SET. Everything above it counts as "the gate did not finish", and the
# EXIT trap turns that into 90. Do not hoist it earlier to "simplify" -- its entire value is that it
# sits AFTER the last row and BEFORE the verdict, so a check added later cannot land between the two
# and inherit a mark it did not earn.
GATE_VERDICT_REACHED=1

# AFTER the last row and after the verdict is decided, BEFORE it is printed -- so the
# ledger can never change what the gate says, and `|| true` means it can never change whether the
# gate says anything at all.
ledger_flush || true

[ $fail -eq 0 ] && { echo "✓ close-gate PASS ($MODE${PHASE:+ $PHASE})"; exit 0; } \
                || { echo "✗ close-gate FAIL ($MODE${PHASE:+ $PHASE}) — fix the ✗ rows above, then re-run"; exit 1; }
