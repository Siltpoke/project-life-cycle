"""Control layer: depth-(b) freshness of a proof card.

A proof is "fresh" when the things it depends on have not changed. Depth (b) covers a FLOOR
(the carrier file, the path left of `::`) plus a per-phase declared set of source paths
(`freshness_sources`, top-level list in ac-evidence.json). Transitive dependencies are NOT
checked, and the depth string says so rather than implying wider coverage.

Card shape expected: {"run": <str>, "sources": {<path>: <sha256 hex | "(absent)">}}.
A card with no `sources` (emitted before this phase) is NOT fresh -- never false-fresh.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

ABSENT = "(absent)"
DEPTH_SUFFIX = "; transitive deps NOT checked"


def covered_paths(ac_evidence_path, carrier):
    data = json.loads(Path(ac_evidence_path).read_text())
    declared = data.get("freshness_sources") or []
    if not isinstance(declared, list) or not all(isinstance(x, str) for x in declared):
        raise ValueError("freshness_sources must be a list of path strings")
    floor = carrier.split("::", 1)[0]
    return sorted({floor, *declared})


def digest(path):
    p = Path(path)
    if not p.is_file():
        return ABSENT
    return hashlib.sha256(p.read_bytes()).hexdigest()


def revisions(root, covered):
    return {c: digest(Path(root) / c) for c in covered}


def is_fresh(proof_card, current_run, covered, revisions):
    depth = ", ".join(sorted(covered)) + DEPTH_SUFFIX
    if proof_card.get("run") != current_run:
        return False, depth
    sources = proof_card.get("sources")
    if not isinstance(sources, dict):
        return False, depth
    for path in covered:
        if path not in sources or sources[path] != revisions.get(path):
            return False, depth
    return True, depth
