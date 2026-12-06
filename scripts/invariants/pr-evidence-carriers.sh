#!/usr/bin/env bash
# `pr-evidence-carriers` (the PR evidence gate): phase-mode, HARD-FAIL (exit 1). Called by
# NUMBERED check 18 of scripts/close-gate.sh, NOT registered in close-gate.json `.invariants` (that
# runner discards stdout and prints a pass-looking line on exit 0, so an unarmed repo could never
# show SKIPPED). When the manifest ARMS it (a `pr_evidence` string), the phase must carry its evidence file with every
# declared `## <surface>` section holding before / expected / after, AND the freshness record
# .claude/pr-evidence.tsv (written at EMIT time by scripts/control/pr_evidence_emit.py) must still
# match the CURRENT tree. Emit writes, the gate reads; no python here (jq-only envelope).
#
# Verdicts: 0 pass / skipped / waived / no-op   1 violation (incl. no record for the phase)
#           3 CANNOT-RUN: corrupt/unreadable tsv or evidence, no hasher, bad manifest (never a silent pass)
#
# SOURCE SET: the evidence file's CURRENT `evidence_sources` must equal the recorded `sources` keys
# (added OR removed => stale). The `run`-string axis is NOT checked here; that is the python `check`
# (Task 5 CI). So the bash gate checks source CONTENT + the source SET, not the run string.
#
# FRESHNESS is computed HERE, at gate time, against the current tree -- not trusted from emit time,
# because the whole point is catching a source edited AFTER the record. Each recorded source path is
# re-hashed with sha256sum (else shasum -a 256): that is hashlib.sha256(bytes).hexdigest(), the same
# digest freshness.py recorded. NOT git hash-object (sha1). A recorded path now absent = deleted after
# record (the recorder refuses to record an absent path) = stale.
#
# SCOPE (v1): armed + phase mode => the phase owes evidence. Deriving "which surfaces this diff
# implies" is v2. HONEST BOUNDARY: proves PRESENCE and content-freshness, never that the evidence is
# true; the SKIP enum is held back only by review; the local gate is advisory (--no-verify skips it).
#
# Waiver: `SKIP: pr-evidence -- <category>` in THIS PHASE's journal fragment (basename contains
# `phase-<phase>-`) that this branch touched (vs the merge-base with origin/main, never the lagging
# local main). The merge-base is needed ONLY for that scoping: on a shallow clone without one the
# evidence+freshness check still runs and the waiver degrades to every fragment of this phase (said
# in the output). Category in {security-embargo, hotfix,
# no-observable-surface}. Any other category is a violation, even if a valid one sits beside it.
#
# Test seams: PLC_GATE_MODE (task|diff => no-op), PLC_GATE_PHASE (close-gate.sh exports it),
#   PLC_PR_EVIDENCE_MANIFEST (default .claude/close-gate.json), PLC_PR_EVIDENCE_TSV (default
#   .claude/pr-evidence.tsv). Runs from the repo root.

set -uo pipefail

NAME="pr-evidence-carriers"
MANIFEST="${PLC_PR_EVIDENCE_MANIFEST:-.claude/close-gate.json}"
TSV="${PLC_PR_EVIDENCE_TSV:-.claude/pr-evidence.tsv}"

note()   { printf 'note %s: %s\n' "$NAME" "$1"; exit 0; }
pass()   { printf 'PASS %s: %s\n' "$NAME" "$1"; exit 0; }
cannot() { printf 'CANNOT-RUN %s: %s\n' "$NAME" "$1"; exit 3; }

case "${PLC_GATE_MODE:-phase}" in
  phase) ;;
  *) note "phase-mode only; skipped in ${PLC_GATE_MODE} mode" ;;
esac

# Arming: PRESENCE of the key, read here so an unarmed repo says SKIPPED -- never a pass.
if [ ! -f "$MANIFEST" ]; then
  printf 'SKIPPED %s: no manifest at %s, so the check is not armed; this is NOT a pass\n' "$NAME" "$MANIFEST"
  exit 0
fi
command -v jq >/dev/null 2>&1 || cannot "jq not found; cannot read the arming key"
arm="$(jq -r 'if (.pr_evidence == null or .pr_evidence == false) then "off" elif ((.pr_evidence|type)=="string" and .pr_evidence != "") then "str" else "bad" end' "$MANIFEST" 2>/dev/null)" \
  || cannot "manifest $MANIFEST unreadable or malformed JSON"
if [ "$arm" = off ]; then
  printf 'SKIPPED %s: manifest has no usable pr_evidence value (absent/null/false) -- not armed; this is NOT a pass\n' "$NAME"
  exit 0
fi
[ "$arm" = str ] || cannot "pr_evidence must be a non-empty string path template containing {PHASE} (only null/false disarm it)"
TEMPLATE="$(jq -r '.pr_evidence' "$MANIFEST" 2>/dev/null)"
case "$TEMPLATE" in
  *'{PHASE}'*) ;;
  *) cannot "pr_evidence must be a path template containing {PHASE} (got: ${TEMPLATE:-<non-string>})" ;;
esac

PHASE="${PLC_GATE_PHASE:-}"
[ -n "$PHASE" ] || cannot "no PLC_GATE_PHASE; armed but cannot tell which phase owes evidence"
EVFILE="${TEMPLATE//\{PHASE\}/$PHASE}"

# Branch-scoped journal lookup: merge-base is origin/main, never local main. Only the WAIVER needs
# it; without one (shallow clone) the evidence check below still runs and the waiver degrades, loudly.
WAIVER_NOTE=""
base="$(git merge-base HEAD origin/main 2>/dev/null)" || base=""
if [ -n "$base" ]; then
  touched="$( { git diff --name-only --diff-filter=AM "$base" -- docs/journal.d 2>/dev/null
                git ls-files -o --exclude-standard -- docs/journal.d 2>/dev/null; } | sort -u)"
else
  touched="$(ls -1 docs/journal.d/*.md 2>/dev/null)"
  WAIVER_NOTE=" [no merge-base with origin/main (shallow clone?): waiver scan not branch-scoped, read from every fragment of this phase]"
fi

skip_lines=""
if [ -n "$touched" ]; then
  while IFS= read -r jf; do
    [ -f "$jf" ] || continue
    # only THIS phase's fragment: <date>-phase-<phase>-<slug>.md
    case "$(basename "$jf")" in *"phase-${PHASE}-"*|*"phase-${PHASE}.md") ;; *) continue ;; esac
    skip_lines="$skip_lines$(grep -hE '^SKIP: pr-evidence' "$jf" 2>/dev/null)
"
  done <<EOF
$touched
EOF
fi

valid_cat=""
rc=0
while IFS= read -r sl; do
  [ -n "$sl" ] || continue
  cat="$(printf '%s' "$sl" | sed -E 's/^SKIP: pr-evidence[[:space:]]*--[[:space:]]*//; s/[[:space:]]+$//')"
  case "$cat" in
    security-embargo|hotfix|no-observable-surface) valid_cat="$cat" ;;
    *) printf 'FAIL %s: unknown SKIP category "%s" (allowed: security-embargo, hotfix, no-observable-surface; free text is not accepted)\n' "$NAME" "$cat"; rc=1 ;;
  esac
done <<EOF
$skip_lines
EOF
[ "$rc" -eq 0 ] || exit 1
[ -z "$valid_cat" ] || pass "waived by SKIP: pr-evidence -- $valid_cat in this phase's journal (presence of the waiver only; not a claim the phase owes nothing)${WAIVER_NOTE}"

# ---- evidence file: exists, >=1 surface, each section has before/expected/after -------------
if [ ! -f "$EVFILE" ]; then
  printf 'FAIL %s: armed and phase %s owes evidence, but %s does not exist\n' "$NAME" "$PHASE" "$EVFILE"
  exit 1
fi
[ -r "$EVFILE" ] || cannot "$EVFILE exists but is unreadable"

surfaces="$(awk '
  /^## / {exit}
  /^surfaces:/ {
    v=$0; sub(/^surfaces:[ \t]*/, "", v); sub(/[ \t]+#.*$/, "", v)
    if (v ~ /^\[/) { gsub(/[\[\]'\''"]/, "", v); n=split(v, a, ","); for (i=1;i<=n;i++) { gsub(/^[ \t]+|[ \t]+$/, "", a[i]); if (a[i]!="") print a[i] } ; inblk=0 }
    else inblk=1
    next
  }
  inblk && /^[ \t]+-[ \t]+/ { v=$0; sub(/^[ \t]+-[ \t]+/, "", v); sub(/[ \t]+#.*$/, "", v); gsub(/['\''"]/, "", v); gsub(/[ \t]+$/, "", v); print v; next }
  { inblk=0 }
' "$EVFILE")"
if [ -z "$surfaces" ]; then
  printf 'FAIL %s: %s declares no surfaces (front-matter `surfaces:` is empty or missing)\n' "$NAME" "$EVFILE"
  exit 1
fi

rc=0
while IFS= read -r s; do
  [ -n "$s" ] || continue
  missing="$(awk -v s="$s" '
    /^## / { insec = ($0 == "## " s); sub_=""; next }
    !insec { next }
    /^### / { sub_=$0; sub(/^### /, "", sub_); sub(/[ \t]+$/, "", sub_); next }
    /[^ \t]/ { if (sub_!="") body[sub_]=1 }
    END {
      m=""; split("before expected after", w, " ")
      for (i=1;i<=3;i++) if (!(w[i] in body)) m = m (m==""?"":",") w[i]
      print m
    }' "$EVFILE")"
  if ! grep -qxF -- "## $s" "$EVFILE"; then
    printf 'FAIL %s: declared surface "%s" has no "## %s" section in %s\n' "$NAME" "$s" "$s" "$EVFILE"; rc=1
  elif [ -n "$missing" ]; then
    printf 'FAIL %s: section "## %s" in %s is missing or empty for: %s\n' "$NAME" "$s" "$EVFILE" "$missing"; rc=1
  fi
done <<EOF
$surfaces
EOF
[ "$rc" -eq 0 ] || exit 1

# ---- freshness record, recomputed against the current tree ----------------------------------
# No tsv file, or no row for this phase: a determinable unmet obligation => exit 1 (never recorded).
# A tsv that EXISTS but cannot be read / parsed => exit 3.
if [ -e "$TSV" ]; then
  [ -r "$TSV" ] || cannot "$TSV exists but is unreadable"
  rec="$(awk -F'\t' -v ph="$PHASE" '$1==ph {l=$0} END {print l}' "$TSV")" || cannot "could not read $TSV"
else
  rec=""
fi
if [ -z "$rec" ]; then
  printf 'FAIL %s: stale -- no record for phase %s in %s (evidence never recorded; run pr_evidence_emit.py record)\n' "$NAME" "$PHASE" "$TSV"
  exit 1
fi

if command -v sha256sum >/dev/null 2>&1; then HASHER="sha256sum"
elif command -v shasum >/dev/null 2>&1; then HASHER="shasum -a 256"
else cannot "no sha256 hasher (sha256sum / shasum) on PATH"; fi

card="${rec#*$'\t'}"; card="${card#*$'\t'}"
printf '%s' "$card" | jq -e '(.sources|type)=="object"' >/dev/null 2>&1 \
  || cannot "the record for phase $PHASE in $TSV is corrupt (not JSON with a sources object)"
rec_keys="$(printf '%s' "$card" | jq -r '.sources | keys[]' 2>/dev/null | LC_ALL=C sort -u)"
if [ -z "$rec_keys" ]; then
  printf 'FAIL %s: stale -- the record for phase %s has an empty source set (would be false-fresh)\n' "$NAME" "$PHASE"
  exit 1
fi

# source SET drift: the evidence file's CURRENT evidence_sources vs the recorded keys
cur_keys="$(awk '
  /^## / {exit}
  /^evidence_sources:/ {
    v=$0; sub(/^evidence_sources:[ \t]*/, "", v)
    if (v ~ /^\[/) { sub(/[ \t]+#.*$/, "", v); gsub(/[\[\]'\''"]/, "", v); n=split(v, a, ","); for (i=1;i<=n;i++) { gsub(/^[ \t]+|[ \t]+$/, "", a[i]); if (a[i]!="") print a[i] }; blk=0 }
    else blk=1
    next
  }
  blk && /^[ \t]+-[ \t]+/ { v=$0; sub(/^[ \t]+-[ \t]+/, "", v); sub(/[ \t]+#.*$/, "", v); gsub(/['\''"]/, "", v); gsub(/[ \t]+$/, "", v); print v; next }
  { blk=0 }
' "$EVFILE" | LC_ALL=C sort -u)"
if [ "$cur_keys" != "$rec_keys" ]; then
  added="$(LC_ALL=C comm -13 <(printf '%s\n' "$rec_keys") <(printf '%s\n' "$cur_keys") | tr '\n' ' ')"
  removed="$(LC_ALL=C comm -23 <(printf '%s\n' "$rec_keys") <(printf '%s\n' "$cur_keys") | tr '\n' ' ')"
  printf 'FAIL %s: stale -- evidence_sources set changed since record (added: [%s] removed: [%s]); re-record\n' "$NAME" "$added" "$removed"
  exit 1
fi

rc=0; n=0
while IFS= read -r path; do
  [ -n "$path" ] || continue
  n=$((n + 1))
  want="$(printf '%s' "$card" | jq -r --arg p "$path" '.sources[$p]')"
  if [ ! -f "$path" ]; then
    printf 'FAIL %s: stale -- recorded source %s is absent now (deleted after record)\n' "$NAME" "$path"; rc=1; continue
  fi
  got="$($HASHER -- "$path" 2>/dev/null | awk '{print $1}')"
  [ -n "$got" ] || cannot "could not hash $path"
  if [ "$got" != "$want" ]; then
    printf 'FAIL %s: stale -- %s changed since record (re-capture evidence, then re-run pr_evidence_emit.py record)\n' "$NAME" "$path"; rc=1
  fi
done <<EOF
$rec_keys
EOF
[ "$rc" -eq 0 ] || exit 1
pass "phase $PHASE: $EVFILE complete for its declared surfaces; $n recorded source(s) and the source set match the current tree (presence + content-freshness only, not truth; run-string is checked in CI, not here)"
