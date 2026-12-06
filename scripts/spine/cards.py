"""Evidence-spine thin slice (contract v4).

Two layers:
  - cards  (immutable, append-only): hot/<id>.json | cold/<id>.json
                                      {id, kind, body, refs, [outcome]}
  - index  (mutable navigation):     index.json  {id: {location, distill, superseded_by}}

Retirement = move, never delete, never edit the body. Reads always go through
the index and open exactly one card file -- the archive is never scanned.

Consumers: the approval CLI below (`approve`) writes sign-off cards that the
close-gate reads.
"""
from __future__ import annotations

import contextlib
import fcntl
import json
import os
from pathlib import Path

CARD_FIELDS = ("id", "kind", "body", "refs")


def _load_json(path):
    """Single choke point for every read -- AC4 counts card-file loads through here."""
    with open(path, "r", encoding="utf-8") as fh:
        return json.load(fh)


def _dump_json(path, obj):
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(obj, fh, ensure_ascii=False, indent=2)


def _index_path(root) -> Path:
    return Path(root) / "index.json"


def _lock_path(root) -> Path:
    return _index_path(root).with_name("index.lock")


@contextlib.contextmanager
def _index_lock(root):
    """Serialize the index read-modify-write across threads AND processes.

    The mutators below each do read_index -> mutate -> write_index in separate
    steps. Two concurrent writers could both read, both write, and the second
    os.replace would silently drop the first's index row -- while the first's
    card file stays in hot/, so the index and the files diverge with no error
. An advisory flock on a sibling lock file, held across the WHOLE
    operation, closes that window.

    Each acquisition opens its own fd, so a second acquirer -- even inside this
    process -- blocks until the holder releases (flock attaches to the open
    file description, not to the process). That is also why the public mutators
    call the *_nolock cores while holding the lock: re-entering _index_lock on a
    fresh fd in the same thread would deadlock. POSIX only (flock); this repo's
    gates are POSIX-only already. The lock file is created on demand and left in
    place (a 0-byte sentinel); it is not a card and consumers ignore it.
    """
    lp = _lock_path(root)
    lp.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(lp, os.O_CREAT | os.O_RDWR, 0o644)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)


def init(root):
    root = Path(root)
    (root / "hot").mkdir(parents=True, exist_ok=True)
    (root / "cold").mkdir(parents=True, exist_ok=True)
    if not _index_path(root).exists():
        _dump_json(_index_path(root), {})


def _read_index(root):
    return _load_json(_index_path(root))


def _write_index(root, index):
    # Atomic: write a sibling temp file, then os.replace over index.json, so an
    # interrupted write never leaves a half-written index. On success the
    # replace renames the temp away; on FAILURE (a raise in the dump or the
    # replace) the finally removes any temp left behind, so a later write starts
    # clean instead of inheriting a stale sibling.
    #
    # SCOPE: this atomicity covers THIS one index write only, and crash-atomicity
    # only -- it is not the concurrency guard. Concurrent writers are serialized
    # one level up by _index_lock, which the public mutators hold across their
    # whole read-modify-write. The multi-step operations below (write_card /
    # archive / supersede) are still NOT crash-atomic as a unit: a crash between
    # steps can leave a card file whose index row is stale or absent (e.g.
    # supersede may leave the old card un-tombstoned). Every such partial state
    # is loud (the next read or gate run shows it) and recoverable by re-running.
    path = _index_path(root)
    tmp = path.with_name(path.name + ".tmp")
    try:
        _dump_json(tmp, index)
        os.replace(tmp, path)
    finally:
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass


def _write_card_nolock(root, card):
    """write_card body, assuming the caller already holds _index_lock."""
    missing = [f for f in CARD_FIELDS if f not in card]
    if missing:
        raise ValueError(f"card missing fields: {missing}")
    root = Path(root)
    cid = card["id"]
    if cid in _read_index(root):
        raise ValueError(f"card id already exists: {cid}")
    _dump_json(root / "hot" / f"{cid}.json", card)
    index = _read_index(root)
    index[cid] = {"location": "hot", "distill": None, "superseded_by": None}
    _write_index(root, index)
    return cid


def write_card(root, card):
    """Write a card into the hot tier (append-only) and add its index row."""
    with _index_lock(root):
        return _write_card_nolock(root, card)


def _distill(body):
    """Thin-slice distill = first line of the body. Full body stays in cold/."""
    return body.splitlines()[0] if body else ""


def _archive_nolock(root, cid):
    """archive body, assuming the caller already holds _index_lock."""
    root = Path(root)
    index = _read_index(root)
    if cid not in index:
        raise KeyError(cid)
    src = root / "hot" / f"{cid}.json"
    dst = root / "cold" / f"{cid}.json"
    card = _load_json(src)
    # move the file verbatim -- body is preserved, never collapsed to the distill
    dst.write_text(src.read_text(encoding="utf-8"), encoding="utf-8")
    src.unlink()
    index[cid]["location"] = "cold"
    index[cid]["distill"] = _distill(card["body"])
    _write_index(root, index)


def archive(root, cid):
    """Move a card hot -> cold. Body file is NOT rewritten; index gains a distill."""
    with _index_lock(root):
        _archive_nolock(root, cid)


def supersede(root, old_id, new_card):
    """Write the replacement card, archive the old one, and tombstone it.

    The whole three-step sequence runs under ONE _index_lock so a concurrent
    writer cannot interleave and drop a row -- which is why it calls the *_nolock
    cores, not the public mutators (re-acquiring the lock would deadlock). Still
    NOT crash-atomic as a unit (see _write_index SCOPE note): a crash mid-way
    leaves the new card hot and the old one un-tombstoned. This does NOT corrupt
    approval selection: _prior_approval picks the highest-n card, so the newest
    approval still wins and the gate still reads correctly; the only residue is a
    stale old card. Re-running supersede repairs it.
    """
    with _index_lock(root):
        new_id = _write_card_nolock(root, new_card)
        _archive_nolock(root, old_id)
        index = _read_index(root)
        index[old_id]["superseded_by"] = new_id
        _write_index(root, index)
        return new_id


def fetch_by_id(root, cid):
    """Return one card + its navigation metadata. Opens exactly one card file."""
    root = Path(root)
    index = _read_index(root)          # read #1: the index
    if cid not in index:
        raise KeyError(cid)
    row = index[cid]
    card = _load_json(root / row["location"] / f"{cid}.json")  # read #2: the one card
    return {
        **card,
        "location": row["location"],
        "distill": row["distill"],
        "superseded_by": row["superseded_by"],
    }


def can_close(root, proof_id):
    """Deterministic gate: read the structured outcome field only -- never the body."""
    card = _load_json(Path(root) / _read_index(root)[proof_id]["location"] / f"{proof_id}.json")
    return card.get("outcome") == "pass"


def _prior_approval(root, handle):
    """Return (card_id, n) of the highest-n card approving `handle`, or None."""
    best = None
    for cid in _read_index(root):
        card = fetch_by_id(root, cid)
        if {"rel": "approves", "id": handle} not in card.get("refs", []):
            continue
        prefix = f"APR-{handle}-"
        if not cid.startswith(prefix):
            continue
        try:
            n = int(cid.rsplit("-", 1)[1])  # handle contains dashes: split on the LAST one
        except ValueError:
            continue
        if best is None or n > best[1]:
            best = (cid, n)
    return best


def approve(root, handle, kind):
    """Record a spec/plan sign-off as an approval card; supersede the prior one."""
    prior = _prior_approval(root, handle)
    n = prior[1] + 1 if prior else 1
    refs = [{"rel": "approves", "id": handle}]
    if prior:
        refs.append({"rel": "supersedes", "id": prior[0]})
    card = {
        "id": f"APR-{handle}-{n}",
        "kind": "approval",
        "body": f"approved {kind}: {handle}",
        "refs": refs,
        "provenance": "ai-recorded",
    }
    if prior:
        return supersede(root, prior[0], card)
    return write_card(root, card)


def latest_live(root, prefix, rel, target):
    """Return (card_id, n) of the highest-n LIVE card, or None.

    Live = id starts with `prefix`, refs contain {"rel": rel, "id": target}, and
    the index row has superseded_by None.
    """
    best = None
    for cid in _read_index(root):
        if not cid.startswith(prefix):
            continue
        card = fetch_by_id(root, cid)
        if card["superseded_by"] is not None:
            continue
        if {"rel": rel, "id": target} not in card.get("refs", []):
            continue
        try:
            n = int(cid.rsplit("-", 1)[1])  # handle contains dashes: split on the LAST one
        except ValueError:
            continue
        if best is None or n > best[1]:
            best = (cid, n)
    return best


def emit_requirement(root, handle):
    """Write a requirement card for `handle`; supersede the prior live one."""
    prior = latest_live(root, f"REQ-{handle}-", "requirement-of", handle)
    n = prior[1] + 1 if prior else 1
    refs = [{"rel": "requirement-of", "id": handle}]
    if prior:
        refs.append({"rel": "supersedes", "id": prior[0]})
    card = {
        "id": f"REQ-{handle}-{n}",
        "kind": "requirement",
        "body": f"requirement: {handle}",
        "refs": refs,
        "provenance": "ai-recorded",
    }
    if prior:
        return supersede(root, prior[0], card)
    return write_card(root, card)


def main(argv=None):
    import argparse

    ap = argparse.ArgumentParser(prog="cards.py")
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("approve", help="record a spec/plan approval card")
    a.add_argument("handle")
    a.add_argument("--kind", choices=("spec", "plan"), required=True)
    a.add_argument("--root", required=True)
    r = sub.add_parser("requirement", help="record a requirement card")
    r.add_argument("handle")
    r.add_argument("--root", required=True)
    args = ap.parse_args(argv)
    init(args.root)
    if args.cmd == "requirement":
        print(emit_requirement(args.root, args.handle))
        return 0
    print(approve(args.root, args.handle, args.kind))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
