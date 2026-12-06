"""Control layer: proof-card emitter.

Writes a `PRF-<handle>-<n>` proof card for a handle's live requirement card.
`outcome` is derived HERE from the real test-evidence file and is never taken
from a caller -- emit_proof has no `outcome` parameter by design (observed vs
verified). It refuses (ProofRefused, no card written) when the evidence file is
absent, stale against the current evidence-header digest, or when the handle has
no live requirement card.
"""
from __future__ import annotations

import re
import shlex
import subprocess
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
import freshness  # noqa: E402

_INPUTS_RE = re.compile(r"\binputs=(\S+)")
_SET_RE = re.compile(r"\bset=(\S+)")


class ProofRefused(Exception):
    """The proof emitter must not write a pass card."""


def _shell_header_cmd(mode):
    """Real freshness source: bash scripts/close-gate.sh evidence-header <mode>."""
    script = Path(__file__).resolve().parent.parent / "close-gate.sh"
    res = subprocess.run(
        ["bash", str(script), "evidence-header", mode],
        capture_output=True, text=True,
    )
    if res.returncode != 0:
        raise ProofRefused(
            f"evidence-header {mode} failed (exit {res.returncode}): {res.stderr.strip()}"
        )
    return res.stdout


def emit_proof(root, handle, evidence_path, header_cmd=None):
    """Write or supersede the proof card for `handle`; return its id.

    header_cmd defaults (None) to the real close-gate shell-out, resolved at call time.
    """
    if header_cmd is None:
        header_cmd = _shell_header_cmd
    path = Path(evidence_path)
    if not path.is_file():
        raise ProofRefused(f"evidence file absent: {path}")
    with open(path, "r", encoding="utf-8") as fh:
        first = fh.readline()
    m_in = _INPUTS_RE.search(first)
    m_set = _SET_RE.search(first)
    if not first.startswith("# plc-gate-evidence") or not m_in or not m_set:
        raise ProofRefused(f"evidence header unparseable: {first.strip()!r}")
    recorded_fp, mode = m_in.group(1), m_set.group(1)

    current = header_cmd(mode)
    m_cur = _INPUTS_RE.search(current or "")
    if not m_cur:
        raise ProofRefused(f"current evidence-header unparseable: {current!r}")
    if m_cur.group(1) != recorded_fp:
        raise ProofRefused(
            f"evidence stale: recorded inputs={recorded_fp}, current inputs={m_cur.group(1)}"
        )

    req = cards.latest_live(root, f"REQ-{handle}-", "requirement-of", handle)
    if req is None:
        raise ProofRefused(f"no live requirement card for handle {handle!r}")
    req_id = req[0]

    prior = cards.latest_live(root, f"PRF-{handle}-", "proves", req_id)
    n = prior[1] + 1 if prior else 1
    refs = [{"rel": "proves", "id": req_id}]
    if prior:
        refs.append({"rel": "supersedes", "id": prior[0]})
    card = {
        "id": f"PRF-{handle}-{n}",
        "kind": "proof",
        "body": f"proof: {handle}",
        "refs": refs,
        "outcome": "pass",
        "provenance": "ai-recorded",
    }
    if prior:
        return cards.supersede(root, prior[0], card)
    return cards.write_card(root, card)


# Shell operators would let `cmd` chain commands; with shell=False they become literal argv,
# so `cd dir && pytest` would run only `cd` (exit 0) and mask a real failure -- the same exit-code
# masking the bare-`tee` lesson warns about, in a different shape. Refuse any string carrying one.
# A control character (newline above all) is refused too: `shlex.split` is posix and eats a newline
# as whitespace, so `"echo ok\nfalse"` would split to `echo ok false` and the second command would
# never run -- the identical masking, reached through whitespace instead of an operator. A `run` is
# one clean command line; it never legitimately carries a control character.
_SHELL_META_RE = re.compile(r"[&|;<>`]|\$\(|[\x00-\x1f]")


def _run_check(cmd, timeout=300):
    """Run one AC check command; return its exit code.

    shell=False via shlex.split: a check is a SINGLE command, never a pipeline or a chain. A
    string with a shell operator (`&& || ; | > < ` backtick `$(`) is refused (returns non-zero)
    rather than run with the operator as a literal arg -- running only the first token would mask
    the real exit code. A pipeline must be wrapped in a script named in `run`. A command
    that outlives `timeout`, has unbalanced quotes, or is empty/unlaunchable also reads non-zero
    (fail); the emitter never hangs and never reads any of these as pass.
    """
    if _SHELL_META_RE.search(cmd):
        return 126
    try:
        parts = shlex.split(cmd)
    except ValueError:
        return 126
    if not parts:
        return 126
    try:
        res = subprocess.run(parts, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return 124
    except (OSError, ValueError):
        return 126
    return res.returncode


def emit_requirement_ac(root, handle, ac_id, k):
    """Write a per-AC requirement card REQ-<handle>-AC<k>-<n>, ref target the RAW ac id."""
    prefix = f"REQ-{handle}-AC{k}-"
    prior = cards.latest_live(root, prefix, "requirement-of", ac_id)
    n = prior[1] + 1 if prior else 1
    refs = [{"rel": "requirement-of", "id": ac_id}]
    if prior:
        refs.append({"rel": "supersedes", "id": prior[0]})
    card = {
        "id": f"REQ-{handle}-AC{k}-{n}",
        "kind": "requirement",
        "body": f"requirement: {handle} {ac_id}",
        "refs": refs,
        "provenance": "ai-recorded",
    }
    if prior:
        return cards.supersede(root, prior[0], card)
    return cards.write_card(root, card)


def covered_for(ac_evidence_path, carrier):
    """Paths whose digests bind a proof: carrier floor + declared `freshness_sources`.

    A row with no carrier has no floor (an empty-string floor would digest a directory and read
    "(absent)" forever); only the declared sources then apply.
    """
    return [p for p in freshness.covered_paths(ac_evidence_path, carrier or "") if p]


def emit_proof_per_ac(root, handle, ac_evidence_path, runner=None, repo_root=None):
    """Emit one proof card per runnable oracle AC; return [(ac_id, prf_id_or_None, outcome)].

    `runner(cmd) -> exit_code` defaults to the real bounded executor and is injectable ONLY for
    tests; no non-test caller passes it. There is deliberately NO `outcome` parameter -- the
    outcome is derived HERE from the exit code, never accepted from a caller (observed vs
    verified). A row with no `run` command writes NO proof card (returns outcome None); the
    oracle reports that AC not-yet.
    """
    if runner is None:
        runner = _run_check
    repo_root = root if repo_root is None else repo_root
    result = []
    for ac_id, k, explicit_run, carrier, klass in ac_rows.oracle_rows_v2(ac_evidence_path):
        run, _kind = ac_rows.derive_command(carrier, klass, explicit_run)
        req = cards.latest_live(root, f"REQ-{handle}-AC{k}-", "requirement-of", ac_id)
        req_id = req[0] if req else emit_requirement_ac(root, handle, ac_id, k)
        if run is None:
            result.append((ac_id, None, None))
            continue
        outcome = "pass" if runner(run) == 0 else "fail"
        prior = cards.latest_live(root, f"PRF-{handle}-AC{k}-", "proves", req_id)
        n = prior[1] + 1 if prior else 1
        refs = [{"rel": "proves", "id": req_id}]
        if prior:
            refs.append({"rel": "supersedes", "id": prior[0]})
        card = {
            "id": f"PRF-{handle}-AC{k}-{n}",
            "kind": "proof",
            "body": f"proof: {handle} {ac_id}",
            "refs": refs,
            "outcome": outcome,
            # Freshness anchor: the exact `run` this outcome was derived from. The
            # oracle re-reads the CURRENT run and reads this card not-yet when they differ, so a
            # pass card no longer outlives the command it proved. This binds to the command STRING
            # only -- it does NOT catch "same command, changed code under test"; that deeper close
            # (rerun or tested-object hash) is deferred with the gate-promotion stage.
            "run": run,
            # Depth-(b) freshness: digests of the covered paths (carrier
            # floor + declared freshness_sources) AT EMIT TIME; freshness.is_fresh compares them
            # to the current tree. A card without this field reads stale. Transitive deps are NOT
            # covered.
            "sources": freshness.revisions(repo_root, covered_for(ac_evidence_path, carrier)),
            "provenance": "ai-recorded",
        }
        prf_id = cards.supersede(root, prior[0], card) if prior else cards.write_card(root, card)
        result.append((ac_id, prf_id, outcome))
    return result


def main(argv=None):
    import argparse

    ap = argparse.ArgumentParser(prog="proof_emit.py")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("proof", help="record a proof card from real test-evidence")
    p.add_argument("handle")
    p.add_argument("--root", required=True)
    p.add_argument("--evidence", default=".claude/.last-test-run")
    p.add_argument("--ac-evidence", default=".claude/ac-evidence.json")
    args = ap.parse_args(argv)
    cards.init(args.root)
    # Auto-dispatch (shared predicate with the oracle): per-AC when ac-evidence has oracle
    # rows, else slice-1 per-phase. No --per-ac flag. A malformed ac-evidence is refused loudly
    # (exit 2, no card) -- never silently treated as "no oracle rows" (parity with the oracle's
    # loud fail-safe, so a corrupt file cannot downgrade into a per-phase pass).
    try:
        per_ac = ac_rows.has_oracle_rows(args.ac_evidence)
    except ac_rows.AcRowError as exc:
        print(f"proof refused: {exc}", file=sys.stderr)
        return 2
    if per_ac:
        for ac_id, prf_id, outcome in emit_proof_per_ac(args.root, args.handle, args.ac_evidence):
            print(f"{ac_id} {prf_id} {outcome}")
        return 0
    try:
        print(emit_proof(args.root, args.handle, args.evidence))
    except ProofRefused as exc:
        print(f"proof refused: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
