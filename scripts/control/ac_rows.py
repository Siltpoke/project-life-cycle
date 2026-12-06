"""Control layer: the single reader of ac-evidence.json's oracle rows.

Both proof_emit and proof_oracle read their per-AC work list HERE, so they can never
dispatch differently on the same input (cross-check finding 6). The reader validates each
oracle row's id against the file's `phase` field and raises loudly on a malformed id --
guessing a phase token would be exactly the "claim wider than mechanism" shape this layer
exists to refuse.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

# An ac-evidence id is "<phase>:AC<k>" -- the phase token then AC then a positive ordinal with
# NO leading zero, so `AC01` and `AC1` cannot both map to k=1 and collide on one card id.
_AC_ID_RE = re.compile(r"^(?P<phase>[^:]+):AC(?P<k>[1-9][0-9]*)$")


class AcRowError(Exception):
    """ac-evidence.json is unreadable or carries a malformed oracle row."""


def _load_criteria(path):
    """Read ac-evidence.json and return (criteria_list, file_phase).

    Raises AcRowError when the file is unreadable, its top level is not an object, or
    `criteria` is not a list. The caller handles a missing file (that is the empty / fall-back
    signal, not an error) before calling this. Split out of oracle_rows so the three whole-file
    failure modes are each exercised by their own unit test.
    """
    p = Path(path)
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (ValueError, OSError) as exc:
        raise AcRowError(f"ac-evidence unreadable: {p}: {exc}") from exc
    if not isinstance(data, dict):
        raise AcRowError(f"ac-evidence top level is not an object: {p}")
    criteria = data.get("criteria", [])
    if not isinstance(criteria, list):
        raise AcRowError(f"ac-evidence `criteria` is not a list: {p}")
    return criteria, data.get("phase")


def _parse_oracle_row(row, file_phase):
    """Validate ONE criterion row against `file_phase`.

    Returns (ac_id, k, run_or_None) for a `status: oracle` row, or None for any other status
    (so the caller skips it). Raises AcRowError on a non-object row or a malformed oracle row.
    Each branch is one check so it can be unit-tested in isolation ([B]); the behaviour is
    identical to the inline loop it replaced -- no row that passed before fails now and vice versa.
    """
    if not isinstance(row, dict):
        raise AcRowError(f"ac-evidence criterion is not an object: {row!r}")
    if row.get("status") != "oracle":
        return None
    ac_id = row.get("id", "")
    m = _AC_ID_RE.match(ac_id)
    if not m:
        raise AcRowError(f"malformed oracle AC id: {ac_id!r} (want '<phase>:AC<k>')")
    if file_phase is not None and m.group("phase") != file_phase:
        raise AcRowError(f"AC id {ac_id!r} phase prefix != file phase {file_phase!r}")
    run = row.get("run")
    if run is not None and not isinstance(run, str):
        raise AcRowError(f"AC {ac_id!r} run is not a string: {run!r}")
    return (ac_id, int(m.group("k")), run)


def oracle_rows(path):
    """Return ordered [(ac_id, k, run_or_None)] for every `status: oracle` row.

    A missing file is an empty list (the fallback-to-per-phase signal), never an error.
    `status: excluded` rows are never returned. A row whose id is not `<phase>:AC<k>` shaped,
    or whose phase prefix disagrees with the file's top-level `phase`, raises AcRowError.
    """
    p = Path(path)
    if not p.is_file():
        return []
    criteria, file_phase = _load_criteria(p)
    out = []
    for row in criteria:
        parsed = _parse_oracle_row(row, file_phase)
        if parsed is not None:
            out.append(parsed)
    return out


def oracle_rows_v2(path):
    """Superset of oracle_rows: [(ac_id, k, run_or_None, carrier_or_None, class_or_None)].

    Same rows, same order, same errors as oracle_rows (it reuses _parse_oracle_row, so the legacy
    contract is untouched); each row additionally surfaces its `carrier` and `class` so a proof
    command can be derived from the test the criterion already names. A non-string carrier/class
    raises AcRowError. A missing file is an empty list.
    """
    p = Path(path)
    if not p.is_file():
        return []
    criteria, file_phase = _load_criteria(p)
    out = []
    for row in criteria:
        parsed = _parse_oracle_row(row, file_phase)
        if parsed is None:
            continue
        ac_id, k, run = parsed
        carrier, klass = row.get("carrier"), row.get("class")
        for name, val in (("carrier", carrier), ("class", klass)):
            if val is not None and not isinstance(val, str):
                raise AcRowError(f"AC {ac_id!r} {name} is not a string: {val!r}")
        out.append((ac_id, k, run, carrier, klass))
    return out


# Same rationale as proof_emit._SHELL_META_RE: a carrier carrying a shell metachar or control
# char is never turned into a command -- it falls back, it is never run.
_SHELL_META_RE = re.compile(r"[&|;<>`]|\$\(|[\x00-\x1f]")
_PYTEST_CLASSES = ("tracked-suite", "mutant-killed")
_PYTEST_CARRIER_RE = re.compile(r"^[^\s:]+\.py(::\S+)?$")


def derive_command(carrier, klass, run):
    """Return (cmd_or_None, kind) with kind in {"explicit","pytest","fallback"}.

    An explicit `run` wins. Else a pytest node id (class tracked-suite/mutant-killed and a
    carrier that is `path.py` or `path.py::sym`, no shell metachar) derives
    `python -m pytest <carrier>`. Anything else is (None, "fallback").
    """
    if run:
        return (run, "explicit")
    if (klass in _PYTEST_CLASSES and isinstance(carrier, str)
            and not _SHELL_META_RE.search(carrier)
            and _PYTEST_CARRIER_RE.match(carrier)):
        return (f"python -m pytest {carrier}", "pytest")
    return (None, "fallback")


def has_oracle_rows(path):
    """True iff ac-evidence.json has at least one `status: oracle` row -- the shared
    per-AC-vs-per-phase dispatch predicate for both emit and oracle."""
    return bool(oracle_rows(path))
