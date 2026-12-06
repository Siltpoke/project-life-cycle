```yaml
phase: bNNN
surfaces: [behavior]
evidence_sources:
  - scripts/example.sh
run: "bash scripts/example.sh --demo  (captured 2026-01-01 on branch feat/phase-bNNN)"
```

<!-- Copy to docs/evidence/<phase>.md. One `## <surface>` section per declared surface,
     each with before / expected / after. See references/pr-evidence.md for the taxonomy. -->

## behavior

### before

terminal output on base commit: `docs/evidence/media/bNNN-before.txt` (link to your media; raw media stays out of main history -- PR attachment / external / LFS, per references/pr-evidence.md)
hash: sha256:0000000000000000000000000000000000000000000000000000000000000000

Inline proof: `example.sh --demo` exits 1 with "unknown flag".

### expected

The acceptance test: `--demo` prints the demo banner and exits 0.

### after

terminal output on PR branch: `docs/evidence/media/bNNN-after.txt` (link to your media; raw media stays out of main history -- PR attachment / external / LFS, per references/pr-evidence.md)
hash: sha256:1111111111111111111111111111111111111111111111111111111111111111

Inline proof: `example.sh --demo` exits 0 and prints the banner.
