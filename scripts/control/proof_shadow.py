"""Control layer: shadow classifier for the (future) fail-closed proof gate.

Reads each AC's live proof card and LABELS whether the AC would block at a fail-closed gate.
It blocks nothing: classify never raises out of a row (a per-row failure becomes an `invalid`
row) and never gates; exit-code behavior belongs to the caller. Outcome classes:
valid / stale / failed / missing / invalid / waived / exempt.

Waiver: a line `SKIP: proof-gate -- <reason>` in the journal fragment.
"""
from __future__ import annotations

import hashlib
import json
import re
import subprocess
import sys
from collections import namedtuple
from pathlib import Path

_SPINE = str(Path(__file__).resolve().parent.parent / "spine")
if _SPINE not in sys.path:
    sys.path.insert(0, _SPINE)
_CONTROL = str(Path(__file__).resolve().parent)
if _CONTROL not in sys.path:
    sys.path.insert(0, _CONTROL)

import ac_rows  # noqa: E402
import cards  # noqa: E402
import freshness  # noqa: E402
import proof_emit  # noqa: E402

Row = namedtuple(
    "Row",
    "phase ac_id carrier derived_cmd revision inputs_digest runner outcome_class would_block",
)
HEADER = "# plc-proof-shadow\t" + "\t".join(Row._fields)
_WAIVER_RE = re.compile(r"^\s*SKIP:\s*proof-gate\b", re.M)
_NONE = "-"


def _revision(repo_root):
    try:
        res = subprocess.run(
            ["git", "-C", str(repo_root), "rev-parse", "--short", "HEAD"],
            capture_output=True, text=True, timeout=10,
        )
        out = res.stdout.strip()
        return out if res.returncode == 0 and out else "(unknown)"
    except (OSError, subprocess.SubprocessError):
        return "(unknown)"


def _runner_version():
    try:
        from importlib.metadata import version

        return f"python -m pytest {version('pytest')}"
    except Exception:  # noqa: BLE001 - telemetry label only
        return "python -m pytest (unknown)"


def _inputs_digest(revs):
    blob = json.dumps(revs, sort_keys=True).encode()
    return hashlib.sha256(blob).hexdigest()


def _has_waiver(journal):
    if journal is None:
        return False
    try:
        return bool(_WAIVER_RE.search(Path(journal).read_text(encoding="utf-8")))
    except (OSError, ValueError):  # ValueError covers UnicodeDecodeError (binary journal)
        return False


def _classify_row(root, repo_root, handle, ac_evidence, row, base):
    ac_id, k, explicit_run, carrier, klass = row
    cmd, _kind = ac_rows.derive_command(carrier, klass, explicit_run)
    covered = proof_emit.covered_for(ac_evidence, carrier)
    revs = freshness.revisions(repo_root, covered)
    mk = lambda cls, blocks: Row(  # noqa: E731
        handle, ac_id, carrier, cmd, base["revision"], _inputs_digest(revs),
        base["runner"], cls, blocks,
    )
    req = cards.latest_live(root, f"REQ-{handle}-AC{k}-", "requirement-of", ac_id)
    prf = cards.latest_live(root, f"PRF-{handle}-AC{k}-", "proves", req[0]) if req else None
    if prf is None:
        return mk("missing", True)
    if not cards.can_close(root, prf[0]):
        return mk("failed", True)
    if cmd is None:  # defensive, near-unreachable: a card is only written when a command was derivable
        return mk("stale", True)  # a card exists but no command is derivable to compare against
    fresh, _depth = freshness.is_fresh(cards.fetch_by_id(root, prf[0]), cmd, covered, revs)
    return mk("valid", False) if fresh else mk("stale", True)


def classify(root, handle, ac_evidence, journal, exempt, repo_root=None):
    """Return [Row] for every oracle AC. Never raises; shadow only labels.

    `root` is the card store; `repo_root` (default `root`) is where carrier paths resolve.
    """
    repo_root = root if repo_root is None else repo_root
    base = {"revision": _revision(repo_root), "runner": _runner_version()}

    def whole_file_invalid(exc):
        return [Row(handle, "(ac-evidence)", None, None, base["revision"], _NONE,
                    base["runner"], "invalid", True)]

    try:
        rows = ac_rows.oracle_rows_v2(ac_evidence)
    except Exception as exc:  # noqa: BLE001 - fail-safe: recorded, not raised
        return whole_file_invalid(exc)
    waived = _has_waiver(journal)
    out = []
    for row in rows:
        ac_id, _k, run, carrier, klass = row
        try:
            if exempt or waived:
                cmd, _ = ac_rows.derive_command(carrier, klass, run)
                out.append(Row(handle, ac_id, carrier, cmd, base["revision"], _NONE,
                               base["runner"], "exempt" if exempt else "waived", False))
                continue
            out.append(_classify_row(root, repo_root, handle, ac_evidence, row, base))
        except Exception:  # noqa: BLE001 - fail-safe: a broken row is invalid, not a crash
            out.append(Row(handle, ac_id, carrier, None, base["revision"], _NONE,
                           base["runner"], "invalid", True))
    return out


def _cell(v):
    if v is None:
        return _NONE
    return re.sub(r"[\t\r\n]", " ", str(v))


def append_ledger(path, rows):
    """Append one TSV line per Row; write the header only when the file is new/empty."""
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    need_header = not p.is_file() or p.stat().st_size == 0
    with open(p, "a", encoding="utf-8") as fh:
        if need_header:
            fh.write(HEADER + "\n")
        for r in rows:
            fh.write("\t".join(_cell(v) for v in r) + "\n")


def summary(rows):
    per_phase, per_ac, total = {}, {}, 0
    for r in rows:
        ph = per_phase.setdefault(r.phase, {})
        ph[r.outcome_class] = ph.get(r.outcome_class, 0) + 1
        ac = per_ac.setdefault(r.ac_id, {})
        ac[r.outcome_class] = ac.get(r.outcome_class, 0) + 1
        total += bool(r.would_block)
    return {"per_phase": per_phase, "per_ac": per_ac, "would_block_total": total}


def main(argv=None):
    import argparse

    ap = argparse.ArgumentParser(description="EMIT-time shadow recorder (blocks nothing).")
    ap.add_argument("--root", required=True)
    ap.add_argument("--handle", required=True)
    ap.add_argument("--ac-evidence", required=True)
    ap.add_argument("--journal")
    ap.add_argument("--exempt", action="store_true")
    a = ap.parse_args(argv)
    cards.init(a.root)  # idempotent, same as the emitter
    rows = classify(a.root, a.handle, a.ac_evidence, a.journal, a.exempt)
    append_ledger(Path(a.root) / ".claude" / "proof-shadow.tsv", rows)
    print(json.dumps(summary(rows), sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
