#!/usr/bin/env bash
# Invariant `proof-gate-shadow` (gate-promotion, SHADOW stage): REPORT-ONLY, phase-mode.
# It READS the shadow ledger .claude/proof-shadow.tsv -- written at EMIT time by
# scripts/control/proof_shadow.py (outside the gate) -- and prints per-class counts and how many
# ACs WOULD be blocked by a fail-closed proof gate. It blocks nothing: ALWAYS exit 0 this phase.
# Emit writes, the gate reads; the gate never runs the classifier (jq-only envelope, no python).
#
# Ledger columns (tab-separated; '#' lines are the header):
#   1 phase 2 ac_id 3 carrier 4 derived_cmd 5 revision 6 inputs_digest 7 runner
#   8 outcome_class 9 would_block (True|False)
#
# Test seams:
#   PLC_SHADOW_LEDGER    ledger path                      (default .claude/proof-shadow.tsv)
#   PLC_SHADOW_MANIFEST  manifest holding exempt_user_story (default .claude/close-gate.json)
#   PLC_SHADOW_JOURNAL   file scanned for the waiver       (default: newest docs/journal.d/*.md)
#   PLC_SHADOW_PHASE     only count rows of this phase     (default: all rows)
#   PLC_GATE_MODE        task|diff -> no-op; phase or unset -> runs (close-gate.sh exports it)

set -uo pipefail

NAME="proof-gate-shadow"
LEDGER="${PLC_SHADOW_LEDGER:-.claude/proof-shadow.tsv}"
MANIFEST="${PLC_SHADOW_MANIFEST:-.claude/close-gate.json}"

note() { printf 'note %s: %s\n' "$NAME" "$1"; exit 0; }

case "${PLC_GATE_MODE:-phase}" in
  phase) ;;
  *) note "phase-mode only; skipped in ${PLC_GATE_MODE} mode" ;;
esac

if [ -n "${PLC_SHADOW_JOURNAL:-}" ]; then
  JOURNAL="$PLC_SHADOW_JOURNAL"
else
  JOURNAL="$(ls -1 docs/journal.d/*.md 2>/dev/null | sort | tail -1)"
fi

# rows = non-comment, non-blank ledger lines (optionally for one phase)
rows="$(awk -F'\t' -v ph="${PLC_SHADOW_PHASE:-}" \
  '/^#/ || NF==0 {next} ph=="" || $1==ph {print}' "$LEDGER" 2>/dev/null)"
if [ -z "$rows" ]; then
  note "no shadow ledger (emit not run)"
fi

if [ -f "$MANIFEST" ] && command -v jq >/dev/null 2>&1; then
  if [ "$(jq -r '.exempt_user_story // false' "$MANIFEST" 2>/dev/null)" = "true" ]; then
    note "phase exempt (exempt_user_story:true); shadow ledger not evaluated"
  fi
fi

counts="$(printf '%s\n' "$rows" | awk -F'\t' \
  '{c[$8]++; if ($9=="True") wb++; n++}
   END {s=""; for (k in c) s = s (s==""?"":" ") k "=" c[k]; print s; print wb+0; print n}')"
classes="$(printf '%s\n' "$counts" | sed -n 1p)"
wb="$(printf '%s\n' "$counts" | sed -n 2p)"
total="$(printf '%s\n' "$counts" | sed -n 3p)"

waived=""
if [ -n "$JOURNAL" ] && [ -f "$JOURNAL" ] && grep -qE '^SKIP: proof-gate' "$JOURNAL"; then
  waived=" (waived by a SKIP: proof-gate line in $JOURNAL)"
fi

printf 'note %s: %s AC row(s) [%s] -- would-block %s, report-only, not enforced (depth-b: carrier + declared sources only; transitive deps NOT checked)%s\n' \
  "$NAME" "$total" "$classes" "$wb" "$waived"
exit 0
