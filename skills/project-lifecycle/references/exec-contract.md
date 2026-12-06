# Per-step execution contract (`exec-contract`)

A plan document carries one fixed six-field block that states, before any code, how risky the work is, what is sensitive, what the executor may decide alone, what must be asked first, which tests carry the change, and what must not regress. It adds no new mechanism: every field points at a piece the gate or the discipline already has, pulled up into the plan layer.

## The six fixed tokens

The tokens are a frozen interface: the phase-mode gate check greps for exactly these six, so never rename or translate them. The label text around a token may vary; the token may not.

| token | what the author writes | existing piece it maps to |
|---|---|---|
| `risk` | `LOW`, `MED` or `HIGH` | risk-tier (`scripts/invariants/risk-tier-evidence-floor.sh`) — reuse the tiers, do not invent a second scale |
| `careful` | the sensitive surface touched / the careful-path hit, or `none` | `references/careful-paths.md` |
| `decide-solo` | what the executor may settle alone | judgment — no mechanism behind it |
| `ask-first` | what must be settled with a human first (irreversible change, a real architectural fork, a product-behavior change, ambiguous requirements), or `none` | risk-adaptive-verification stop conditions |
| `tests` | which tests run, and which behavior-lock carriers must be kept | behavior-lock carriers (`scripts/behavior-lock.sh`) |
| `no-regress` | which PRESERVE rows turn red if broken | behavior-lock PRESERVE rows (`.claude/behavior-lock.tsv`) |

## Block shape

The block lives in the plan document, not in ROADMAP. Each field is a list line that starts with the backticked token and a colon:

```markdown
## Execution contract (exec-contract)

- `risk`: LOW | MED | HIGH
- `careful`: <sensitive surface / careful-path hit, or none>
- `decide-solo`: <what this step may decide alone>
- `ask-first`: <what must be discussed first, or none>
- `tests`: <tests to run / behavior-lock carriers to keep>
- `no-regress`: <PRESERVE rows; breaking one = red>
```

An existing plan "Risk / Done means / Verification" block merges with this one: `risk` takes the Risk line, `tests` and `no-regress` take the verification and Done-means content.

## Policy key

`exec-contract: required | off` (machine mirror `exec_contract` in `.claude/close-gate.json`). `required` arms the phase-mode check; any other value, including a typo, is treated as `off`, and `off` is listed as skipped on the check-set line rather than made invisible.

## Honest boundary

Presence only. The gate check verifies that the six labels are present in the plan, as field lines and outside code fences. It cannot verify that the author actually read them, actually asked what `ask-first` names, or actually ran the tests `tests` lists, nor that the text is true. That half is execution discipline, not a mechanism. The same wording applies to checks 14 and 15: the check proves the block exists, nothing more.
