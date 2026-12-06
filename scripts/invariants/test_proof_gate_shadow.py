"""Tests for the SHADOW close-gate invariant (scripts/invariants/proof-gate-shadow.sh), shadow stage of the
gate-promotion. Report-only: it READS .claude/proof-shadow.tsv (written at emit time) and always
exits 0. No python3 in the invariant itself (gate-jq-only-envelope)."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent.parent
INV = REPO / "scripts" / "invariants" / "proof-gate-shadow.sh"
HDR = (
    "# plc-proof-shadow\tphase\tac_id\tcarrier\tderived_cmd\trevision\tinputs_digest\trunner"
    "\toutcome_class\twould_block\n"
)


def row(ac, cls, blocks):
    return f"p\t{ac}\tt.py\tcmd\tabc\tdead\trun\t{cls}\t{blocks}\n"


def run(tmp_path, tsv=None, journal_text="ordinary\n", exempt=False, mode=None):
    env = dict(os.environ)
    led = tmp_path / "proof-shadow.tsv"
    if tsv is not None:
        led.write_text(tsv)
    man = tmp_path / "man.json"
    man.write_text(json.dumps({"exempt_user_story": exempt}))
    jr = tmp_path / "journal.md"
    jr.write_text(journal_text)
    env.update(PLC_SHADOW_LEDGER=str(led), PLC_SHADOW_MANIFEST=str(man), PLC_SHADOW_JOURNAL=str(jr))
    env.pop("PLC_GATE_MODE", None)
    if mode:
        env["PLC_GATE_MODE"] = mode
    return subprocess.run(
        ["/bin/bash", str(INV)], cwd=str(REPO), capture_output=True, text=True, env=env
    )


def test_shadow_invariant_exits_zero_even_with_would_block(tmp_path):
    cp = run(tmp_path, HDR + row("p:AC1", "missing", "True") + row("p:AC2", "valid", "False"))
    assert cp.returncode == 0, cp.stdout + cp.stderr
    assert "would-block 1" in cp.stdout and "missing=1" in cp.stdout and "valid=1" in cp.stdout


def test_shadow_note_carries_depth_caveat(tmp_path):
    cp = run(tmp_path, HDR + row("p:AC1", "valid", "False"))
    assert cp.returncode == 0
    assert "transitive deps NOT checked" in cp.stdout
    assert len(cp.stdout.strip().splitlines()) == 1


def test_shadow_invariant_absent_ledger_is_noop(tmp_path):
    cp = run(tmp_path)
    assert cp.returncode == 0
    assert "emit not run" in cp.stdout


def test_shadow_header_only_ledger_is_noop(tmp_path):
    cp = run(tmp_path, HDR)
    assert cp.returncode == 0 and "emit not run" in cp.stdout


def test_shadow_skips_exempt_user_story(tmp_path):
    cp = run(tmp_path, HDR + row("p:AC1", "missing", "True"), exempt=True)
    assert cp.returncode == 0 and "exempt" in cp.stdout and "would-block" not in cp.stdout


def test_shadow_waiver_line_recorded(tmp_path):
    cp = run(
        tmp_path,
        HDR + row("p:AC1", "missing", "True"),
        journal_text="SKIP: proof-gate -- shadow phase\n",
    )
    assert cp.returncode == 0 and "waived" in cp.stdout


def test_shadow_phase_mode_only(tmp_path):
    tsv = HDR + row("p:AC1", "missing", "True")
    for m in ("task", "diff"):
        cp = run(tmp_path, tsv, mode=m)
        assert cp.returncode == 0 and "phase-mode only" in cp.stdout
        assert "would-block" not in cp.stdout
    cp = run(tmp_path, tsv, mode="phase")
    assert "would-block 1" in cp.stdout


def test_shadow_invariant_has_no_python3_token():
    code = [ln.split("#", 1)[0] for ln in INV.read_text().splitlines()]
    assert not any("python3" in ln for ln in code)


def test_shadow_registered_in_manifest():
    cg = json.loads((REPO / ".claude" / "close-gate.json").read_text())
    assert "proof-gate-shadow" in [i["name"] for i in cg["invariants"]]
    env_sh = (REPO / "scripts" / "invariants" / "gate-jq-only-envelope.sh").read_text()
    assert "scripts/invariants/proof-gate-shadow.sh" in env_sh


def test_shadow_cli_writes_ledger(tmp_path):
    (tmp_path / "t.py").write_text("def test_x(): pass\n")
    ev = tmp_path / "ac-evidence.json"
    ev.write_text(
        json.dumps(
            {
                "phase": "p",
                "criteria": [
                    {"id": "p:AC1", "status": "oracle", "run": "cmd1", "carrier": "t.py",
                     "class": "tracked-suite"}
                ],
            }
        )
    )
    cp = subprocess.run(
        [sys.executable, str(REPO / "scripts" / "control" / "proof_shadow.py"),
         "--root", str(tmp_path), "--handle", "h", "--ac-evidence", str(ev)],
        capture_output=True, text=True,
    )
    assert cp.returncode == 0, cp.stdout + cp.stderr
    led = (tmp_path / ".claude" / "proof-shadow.tsv").read_text().splitlines()
    assert led[0].startswith("# plc-proof-shadow\tphase\tac_id")
    cols = led[1].split("\t")
    assert cols[0] == "h" and cols[1] == "p:AC1" and cols[7] == "missing" and cols[8] == "True"
    assert "would_block_total" in cp.stdout
