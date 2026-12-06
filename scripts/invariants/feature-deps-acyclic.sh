#!/usr/bin/env bash
# Invariant: the FEATURE dependency graph in a format-2 docs/ROADMAP.md
# resolves and has no cycle.
#
# Contract: skills/project-lifecycle/references/roadmap-format.md  ("Format 2")
#
# Mirrors station-deps-acyclic.sh (same envelope, same transitive reachability walk) with ONE
# deliberate difference in grammar, because it must match the reader, not the sibling:
#   * the reader (session_card.py `_parse_roadmap_v2`) splits deps on commas and drops empty
#     tokens and the literal em dash `—`. There is NO `none` sentinel at the feature layer.
#     So `deps: none` names a feature called "none". No such feature is declared, so it is a
#     dangling reference and is flagged. Accepting it here would be an encoder divergence: the
#     checker would call it "no dependencies" while the reader keeps a dep id `none`.
#
# MARKER GATE FIRST: only a whole-line `<!-- roadmap-format: 2 -->` in the document head
# (before the first `## `) arms this. A format-1 doc, or a `## 🌲` inside a code fence in a
# format-1 doc, is never parsed. Same rule as the reader.
#
# Reports ONE id on a cycle, not the path: the mirrored walk does not track parents.
#
# Envelope: bash + jq + coreutils. No python3 (CLAUDE.md).
set -euo pipefail
set -f  # no pathname globbing: an unquoted `for d in $deps` on `deps: *` must NOT expand to filenames

ROADMAP="${ROADMAP_PATH:-docs/ROADMAP.md}"
fail=0
bad() { printf '✗ %s\n' "$*" >&2; fail=1; }

[ -f "$ROADMAP" ] || { printf '✗ %s is not a regular file\n' "$ROADMAP" >&2; exit 1; }

# Marker gate: first whole-line marker in the head must say 2.
# Match the Python reader (_head_marker): strip CR + surrounding whitespace, accept any digits,
# compare NUMERICALLY (so an indented marker, a CRLF file, or `02` are read the same both sides —
# otherwise the gate reports "not format 2" on a doc the card renders as format 2, which is the
# encoder divergence this invariant exists to prevent).
fmt=$(awk '
  substr($0, 1, 3) == "## " { exit }
  { line = $0; sub(/\r$/, "", line); gsub(/^[ \t]+|[ \t]+$/, "", line) }
  line ~ /^<!--[ \t]*roadmap-format:[ \t]*[0-9]+[ \t]*-->$/ {
    s = line; sub(/^<!--[ \t]*roadmap-format:[ \t]*/, "", s); sub(/[ \t]*-->$/, "", s)
    print s + 0; exit
  }
' "$ROADMAP")
if [ "$fmt" != "2" ]; then
  printf '⊘ %s is not format 2 — no feature layer to check\n' "$ROADMAP"
  exit 0
fi

# id<TAB>comma-separated-deps, one line per `## 🌲 F<n> <name> — <goal>` header.
edges=$(
  awk '
    function trim(s) { gsub(/^[ \t]+|[ \t]+$/, "", s); return s }
    function flush(   n, a, i, t, fid, fdeps) {
      if (hid == "") return
      fid = hid; fdeps = ""
      if (meta != "") {
        fid = meta_id
        n = split(meta_deps, a, ",")
        for (i = 1; i <= n; i++) {
          t = trim(a[i])
          if (t != "" && t != "—") fdeps = (fdeps == "" ? t : fdeps "," t)
        }
      }
      printf "%s\t%s\n", fid, fdeps
      hid = ""; meta = ""
    }
    substr($0, 1, 3) == "## " {
      flush()
      if (index($0, "## 🌲") == 1) {
        h = $0; sub(/^## 🌲[ \t]+/, "", h)
        if (h ~ /^F[0-9]+[ \t]/ && index(h, "—") > 0) { hid = h; sub(/[ \t].*$/, "", hid) }
      }
      next
    }
    hid != "" && meta == "" && match($0, /<!--[ \t]*id:.*;[ \t]*deps:.*-->/) {
      m = substr($0, RSTART, RLENGTH)
      sub(/^<!--[ \t]*id:[ \t]*/, "", m)
      p = index(m, ";")
      meta_id = trim(substr(m, 1, p - 1))
      r = substr(m, p + 1); sub(/^[ \t]*deps:/, "", r); sub(/-->.*$/, "", r)
      meta_deps = r; meta = 1
    }
    END { flush() }
  ' "$ROADMAP"
)

if [ -z "$edges" ]; then
  printf '⊘ no feature blocks in %s — no dependency graph to check\n' "$ROADMAP"
  exit 0
fi

all_ids=$(printf '%s\n' "$edges" | cut -f1)

# --- resolution ----------------------------------------------------------------------------
while IFS=$'\t' read -r id deps; do
  [ -n "$id" ] || continue
  [ -n "$deps" ] || continue
  oldifs=$IFS; IFS=','
  for d in $deps; do
    IFS=$oldifs
    if ! printf '%s\n' "$all_ids" | grep -Fxq -- "$d"; then
      bad "feature $id depends on $d which is not a declared feature"
    fi
  done
  IFS=$oldifs
done <<EOF
$edges
EOF

# --- transitive cycle detection --------------------------------------------------------------
deps_of() {
  printf '%s\n' "$edges" | awk -F'\t' -v k="$1" '$1==k{print $2}'
}

while IFS= read -r start; do
  [ -n "$start" ] || continue
  frontier="$(deps_of "$start")"
  seen_nodes=","
  depth=0
  while [ -n "$frontier" ]; do
    depth=$((depth + 1))
    if [ "$depth" -gt 64 ]; then
      bad "feature dependency walk from $start exceeded 64 hops — refusing to loop forever"
      break
    fi
    next=""
    oldifs=$IFS; IFS=','
    for n in $frontier; do
      IFS=$oldifs
      [ -n "$n" ] || continue
      if [ "$n" = "$start" ]; then
        bad "feature dependency cycle reaches $start from itself"
        frontier=""; next=""
        break 2
      fi
      case "$seen_nodes" in *",$n,"*) continue ;; esac
      seen_nodes="$seen_nodes$n,"
      d=$(deps_of "$n")
      [ -n "$d" ] && next="${next:+$next,}$d"
    done
    IFS=$oldifs
    frontier="$next"
  done
done <<EOF
$all_ids
EOF

n=$(printf '%s\n' "$all_ids" | grep -c '^..*$' || true)
if [ "$fail" -ne 0 ]; then
  printf '✗ feature-deps-acyclic: FAILED\n' >&2
  exit 1
fi
printf '✓ feature-deps-acyclic (%s feature(s), no cycle, all edges resolve)\n' "$n"
