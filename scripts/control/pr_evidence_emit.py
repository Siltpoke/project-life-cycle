"""Control layer: emit-time freshness recorder for the PR evidence gate.

Fingerprints a phase's evidence file against the source files it documents
(`evidence_sources` front-matter) and records it as one line in
`.claude/pr-evidence.tsv`: `phase<TAB>run<TAB>{"run":..., "sources":{path:sha256}}`.
The close-gate only READS that tsv (bash/jq); this python recorder runs outside it.
Reuses freshness.digest / revisions / is_fresh; deliberately NOT freshness.covered_paths
(hardcoded to a different key and file).

  pr_evidence_emit.py record <evidence-file> --phase <id> --run <string> [--root DIR]
  pr_evidence_emit.py check  <evidence-file> --phase <id> [--root DIR]   # fresh | stale <why>

An empty `evidence_sources` is refused: an empty source set would be false-fresh.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

_CONTROL = str(Path(__file__).resolve().parent)
if _CONTROL not in sys.path:
    sys.path.insert(0, _CONTROL)

import freshness  # noqa: E402

TSV = ".claude/pr-evidence.tsv"


def evidence_sources(text):
    """Parse the `evidence_sources` list from front-matter (block `- x` or inline `[a, b]`)."""
    # front-matter only: everything before the first `## ` heading
    lines = [] if text.startswith("## ") else text.split("\n## ")[0].splitlines()
    for i, line in enumerate(lines):
        m = re.match(r"^evidence_sources:\s*(.*)$", line)
        if not m:
            continue
        rest = m.group(1).strip()
        if rest.startswith("["):
            inner = rest.split("#")[0].strip().strip("[]")
            return [s.strip().strip("'\"") for s in inner.split(",") if s.strip()]
        out = []
        for nxt in lines[i + 1:]:
            mi = re.match(r"^\s+-\s+(.+?)\s*$", nxt)
            if not mi:
                break
            out.append(mi.group(1).split(" #")[0].strip().strip("'\""))
        return out
    return []


def declared_run(text):
    """The evidence file's front-matter `run:` value (None if absent)."""
    head = "" if text.startswith("## ") else text.split("\n## ")[0]
    m = re.search(r"^run:\s*(.*?)\s*$", head, re.M)
    if not m:
        return None
    v = m.group(1)
    if len(v) >= 2 and v[0] == v[-1] and v[0] in "\"'":
        v = v[1:-1]
    return v


def _read_covered(evidence_file):
    text = Path(evidence_file).read_text(encoding="utf-8")
    return sorted(set(evidence_sources(text)))


def _load_lines(tsv):
    if not tsv.exists():
        return []
    return [ln for ln in tsv.read_text(encoding="utf-8").splitlines() if ln.strip()]


def _covered_or_none(evidence_file):
    """Sources list, or None (message on stderr, no traceback) if the evidence file is missing/unreadable."""
    try:
        return _read_covered(evidence_file)
    except (OSError, UnicodeDecodeError) as e:
        print(f"evidence file not found or unreadable: {evidence_file} ({type(e).__name__})", file=sys.stderr)
        return None


def cmd_record(args):
    covered = _covered_or_none(args.evidence_file)
    if covered is None:
        return 2
    if not covered:
        print("refused: evidence_sources is empty (would be false-fresh)", file=sys.stderr)
        return 2
    if re.search(r"[\t\r\n]", args.phase + args.run):
        print("refused: --phase/--run must not contain tab or newline", file=sys.stderr)
        return 2
    declared = declared_run(Path(args.evidence_file).read_text(encoding="utf-8"))
    if args.run != declared:
        print(f"refused: --run {args.run!r} != evidence front-matter run {declared!r} (would be born stale)",
              file=sys.stderr)
        return 2
    root = Path(args.root)
    revs = freshness.revisions(root, covered)
    missing = sorted(p for p, d in revs.items() if d == "(absent)")
    if missing:
        print(f"refused: evidence_sources not found: {', '.join(missing)}", file=sys.stderr)
        return 2
    card = {"run": args.run, "sources": revs}
    line = "\t".join([args.phase, args.run, json.dumps(card, sort_keys=True, separators=(",", ":"))])
    tsv = root / TSV
    kept = [ln for ln in _load_lines(tsv) if ln.split("\t", 1)[0] != args.phase]
    tsv.parent.mkdir(parents=True, exist_ok=True)
    tsv.write_text("\n".join(kept + [line]) + "\n", encoding="utf-8")
    return 0


def cmd_check(args):
    covered = _covered_or_none(args.evidence_file)
    if covered is None:
        return 1  # a missing evidence file is the obligation-unmet case
    if not covered:
        print("stale evidence_sources is empty")
        return 1
    root = Path(args.root)
    rec = [ln for ln in _load_lines(root / TSV) if ln.split("\t", 1)[0] == args.phase]
    if not rec:
        print("stale no record for phase")
        return 1
    try:
        card = json.loads(rec[-1].split("\t", 2)[2])
    except (IndexError, ValueError):
        print("stale malformed record")
        return 1
    current_run = declared_run(Path(args.evidence_file).read_text(encoding="utf-8"))
    fresh, _depth = freshness.is_fresh(card, current_run, covered, freshness.revisions(root, covered))
    if fresh:
        print("fresh")
        return 0
    print("stale source set or content changed since record")
    return 1


def main(argv=None):
    ap = argparse.ArgumentParser(prog="pr_evidence_emit")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("record", "check"):
        p = sub.add_parser(name)
        p.add_argument("evidence_file")
        p.add_argument("--phase", required=True)
        p.add_argument("--root", default=".")
        if name == "record":
            p.add_argument("--run", required=True)
    args = ap.parse_args(argv)
    return cmd_record(args) if args.cmd == "record" else cmd_check(args)


if __name__ == "__main__":
    sys.exit(main())
