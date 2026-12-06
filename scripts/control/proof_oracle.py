"""Control layer: enough-proof oracle (report-only).

verdict(root, handle) resolves the LIVE requirement and LIVE proof card, then
asks cards.can_close (which reads `outcome` only, never the body). main prints
the verdict and exits 0 ALWAYS: proven or not-yet, it never blocks.
"""
from __future__ import annotations

import sys
from pathlib import Path

_SPINE = str(Path(__file__).resolve().parent.parent / "spine")
if _SPINE not in sys.path:
    sys.path.insert(0, _SPINE)
_CONTROL = str(Path(__file__).resolve().parent)
if _CONTROL not in sys.path:
    sys.path.insert(0, _CONTROL)

import ac_rows  # noqa: E402
import cards  # noqa: E402


def verdict(root, handle):
    """Per-phase (slice 1): Return ("proven" | "not-yet", reason)."""
    req = cards.latest_live(root, f"REQ-{handle}-", "requirement-of", handle)
    if req is None:
        return ("not-yet", "no requirement card")
    prf = cards.latest_live(root, f"PRF-{handle}-", "proves", req[0])
    if prf is None:
        return ("not-yet", "no proof card")
    prf_id = prf[0]
    if cards.can_close(root, prf_id):
        return ("proven", prf_id)
    return ("not-yet", f"proof {prf_id} not passing")


def verdict_per_ac(root, handle, ac_evidence_path):
    """Per-AC: drive off the CURRENT ac-evidence rows, not off whatever cards exist.

    Returns ("proven", [(ac_id, prf_id)...]) only when every current oracle-AC has a passing
    live proof whose recorded `run` still matches the CURRENT run; else
    ("not-yet", [(ac_id, reason)...]). Three not-yet shapes guard against a stale pass:
      - a row whose `run` was removed (finding 2) -- never runnable, never proven;
      - a passing proof whose recorded `run` differs from the current run -- the
        command was edited after the proof, so the pass is stale;
      - a passing proof with no recorded `run` at all -- a card emitted before freshness binding;
        `card.get("run")` is None, the current run is a real string, so they differ and it reads
        stale. The oracle never reports proven for an AC it cannot currently re-derive.
    The binding is to the command STRING; "same command, changed code" is NOT caught here
    (deferred to the gate-promotion stage).
    """
    proven = []
    not_yet = []
    for ac_id, k, run in ac_rows.oracle_rows(ac_evidence_path):
        if run is None:
            not_yet.append((ac_id, "no run command"))
            continue
        req = cards.latest_live(root, f"REQ-{handle}-AC{k}-", "requirement-of", ac_id)
        if req is None:
            not_yet.append((ac_id, "no requirement card"))
            continue
        prf = cards.latest_live(root, f"PRF-{handle}-AC{k}-", "proves", req[0])
        if prf is None:
            not_yet.append((ac_id, "no proof card"))
            continue
        if not cards.can_close(root, prf[0]):
            not_yet.append((ac_id, f"proof {prf[0]} not passing"))
            continue
        proved_run = cards.fetch_by_id(root, prf[0]).get("run")
        if proved_run != run:
            not_yet.append((ac_id, f"proof {prf[0]} stale (run changed since proof)"))
            continue
        proven.append((ac_id, prf[0]))
    if not_yet:
        return ("not-yet", not_yet)
    return ("proven", proven)


def _parse(argv):
    """Return (root, handle, ac_evidence) or None on a usage error."""
    ac_evidence = ".claude/ac-evidence.json"
    pos = []
    i = 0
    while i < len(argv):
        if argv[i] == "--ac-evidence":
            if i + 1 >= len(argv):
                return None
            ac_evidence = argv[i + 1]
            i += 2
            continue
        pos.append(argv[i])
        i += 1
    if len(pos) != 2:
        return None
    return (pos[0], pos[1], ac_evidence)


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    parsed = _parse(argv)
    if parsed is None:
        print("usage: proof_oracle.py <root> <handle> [--ac-evidence <path>]", file=sys.stderr)
        return 2
    root, handle, ac_evidence = parsed
    try:
        # Auto-dispatch (shared predicate with the emitter): per-AC when ac-evidence has oracle
        # rows, else slice-1 per-phase.
        if ac_rows.has_oracle_rows(ac_evidence):
            word, items = verdict_per_ac(root, handle, ac_evidence)
            if word == "proven":
                print("proven: " + " ".join(prf for _ac, prf in items))
            else:
                print("not-yet: " + "; ".join(f"{ac} ({reason})" for ac, reason in items))
        else:
            word, reason = verdict(root, handle)
            print(f"{word}: {reason}")
    except Exception as exc:  # fail-safe: a broken store reads as not-yet, never proven
        print(f"not-yet: oracle error {type(exc).__name__}: {exc}")
        return 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
