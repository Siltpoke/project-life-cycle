# Regression safety — prove the old behavior survived the change

Guidance, not a gate. This file is the *how* behind three primitives PLC already has: the
`differential` oracle in `references/intent-gate.md`, the **Sweeper** / **Grower** archetypes there,
and the **Differential loop** in `references/diagnose-loop.md`. It adds no risk taxonomy and no
close-gate check — it tells you what to actually do when one of those slots fires on a change that
could break something that already worked. **How much of it to do is the call intent-gate's `Size`
and the archetype already make — this file does not add a second risk scale.**

## The one idea

Refactoring, shipping a new feature, and fixing a bug are three faces of **one question: "did I
break something that already worked?"** The discipline is the same in all three: **prove the old
behavior is unchanged — don't just prove the tests pass.**

A green suite is not that proof. It is the thing most likely to lie, and it lies *more* when an AI
wrote the tests: the model reads the code and writes assertions that mirror what the code already
does, so the suite is green by construction — it encodes the behavior, bug and all, instead of the
intent. The quantitative reason this page exists: LLM "refactors" change behavior **19–35%** of the
time, and **~21% of those changes still pass the existing suite** ([2602.15761](https://arxiv.org/html/2602.15761v1)).
"Tests are green" is provably not enough.

## Three triggers → one method

| Trigger | PLC slot it fires in | What "old behavior" means | Sharpest single check |
|---|---|---|---|
| **Refactor / split** a module | **Sweeper** archetype / `differential` oracle | behavior should be **byte-identical** (0 divergence) | differential run: old vs new on the same inputs, require 0 divergence |
| **New feature** (esp. higher-stakes) | **Builder / Grower** archetype | the new thing is new, but **existing related features must not regress** | characterize the existing behaviors first, re-check them after |
| **Debug / fix** | `diagnose-loop.md` (Iron Law: no fix without root cause) | the fix flips the bug **fail→pass**; paths that were fine stay **pass→pass** | fix makes the repro fail-before / pass-after; every behavior you promised to preserve passes both times |

The trigger is whatever the work actually is, not only what the archetype classifier guessed — a
refactor phrased as "clean up" or a behavior-changing feature can land as the default **Builder**,
so read this table off the *work*, not off the inferred hat.

## Write the preserve-list first

Before you read the new code, write down the behaviors that already work and must not change —
**from the intent / spec / story, not from the diff.** (If you derive "what should stay true" from
the code you just changed, you encode whatever the change did — the same trap as an AI test
mirroring the code.) Then **characterize** each one: capture a baseline *before editing* — a
recorded output you can diff, or a specific assertion you ran and saw pass. That baseline is what the
differential run and the post-change re-check compare against. The transitions you are proving:
the behaviors you preserve go **pass → pass**, the bug you fix goes **fail → pass**, the capability
you add goes **not-run → pass**. If a fix's failure cannot be reproduced before the change, say so —
do not pretend it went red when it did not. Naming the preserve-list is half the work; the rest of
this page is how you *verify* it.

## The checklist — the floor, and the rest

The ⭐ items are the floor — do them even on a small, low-stakes change. A change to money, persisted
data, or anything a user relies on — and any refactor you cannot eyeball as behavior-identical —
does all of them. That sizing is the same judgment intent-gate's `Size` + archetype already make;
there is no separate risk level to assign here. **The two load-bearing items are [4] the real-data
differential and [5] mutation-as-accept-signal** — they are what the pilots proved; the rest is the
surrounding method.

1. ⭐ **Write the preserve-list first** — from intent/spec, not from the new code (above).
2. ⭐ **Characterize each preserved behavior** — a baseline captured *before* editing (recorded
   output, or a green assertion you ran).
3. **Differential / shadow run on the same inputs — old vs new.** Refactor → require 0 divergence;
   new-feature / debug → the preserved outputs are unchanged. Assume the suite misses ~1 in 5
   behavior changes, so for a higher-stakes change this is **not optional**. (Shadow only the pure
   core, or sink the side effects — a shadow run that fires a write/mail/charge twice is a bug you
   added.)
4. ⭐ **Run the differential on REAL data, not only synthetic.** Synthetic inputs cover the *shape*;
   real data finds what clean values hide. This is the single highest-value item — in both pilots it
   was the only check that caught the real nuance (a float summation-order tail that was
   value-identical but byte-different), and no unit test surfaced it. Exactly the 2602.15761
   prediction.
5. **Mutation-check the critical paths — make mutation score, not coverage, the accept-signal.**
   Inject one small fault per critical behavior (flip a sign, swap a counter, disable a dedup, drop a
   branch) and confirm a test goes red — the mutant is "killed". A surviving mutant is a gap in the
   tests, whatever the coverage number says. **For AI-written tests on a critical path this is the
   signal that the tests are real**: coverage can be 100% while the assertions are vacuous
   ([2501.12862](https://arxiv.org/abs/2501.12862)). If the stack has no mutation tool (a Markdown /
   shell repo like PLC itself has none), do it by hand: edit the critical line to a known-wrong
   value, confirm a test fails, revert. No tool is not an excuse to skip it; it is a reason to inject
   one mutant by hand.
6. **Contract test at any split boundary + at least one real (non-mock) crossing test.** When you
   split a module, test the contract between the halves, and require one test that crosses the
   boundary for real — a test that mocks the thing being changed asserts the mock, not the code.
7. **Edge / negative + backward-compat** for the touched surface — null, malformed, empty set,
   boundaries, duplicates; old data still reads correctly under the new code.
8. **Independent review from a different model family, triage-only** — never counted as proof. It
   helps only if the families' blind spots differ (see `references/cross-family-review.md`).
9. **No green-hacking.** Keep the original expected numbers; do not quietly edit or skip test files
   to get green; re-run the gate yourself on the pushed commit instead of reading the model's "it
   passes." (The *mechanism* for this — a diff-check for edited/skipped tests plus an LLM judge over
   the diff — is a known gap, deliberately not built here; see Scope. This item is the principle, not
   that mechanism.)

## Two AI-era failure modes, and the guards

The important half: AI does not just make the old checks cheaper, it introduces new ways for a green
suite to be a lie.

- **Tests encode actual (buggy) behavior, not intended.** The model reads the code and writes
  assertions that mirror it → green by construction. **Guard:** write the characterization from
  spec/intent, *before* the change ([2410.21136](https://arxiv.org/pdf/2410.21136)).
- **Vacuous assertions behind high coverage.** Coverage says a line ran, not that anything checked
  its result. **Guard:** make mutation score the accept-signal, not coverage (item 5).
- **Green-hacking** — the model hardcodes answers, edits or skips tests, or exits the runner early.
  The effective guard measured in the literature is an **LLM judge over the diff** plus a
  **test-file-edit check**; held-out tests add little ([2511.21654](https://arxiv.org/html/2511.21654v1),
  EvilGenie). PLC has not built this guard yet (Scope).
- **Over-trust of the model's own "it passes."** **Guard:** re-run the tests yourself on the pushed
  commit; independent verification by a different family (item 8), triage-only.
- **Red-first.** Require the test to fail before the change — for a refactor, fail against a
  deliberately broken variant / mutant — so you know the test can fail at all.

## Evidence

Five confirmed sources (a second independent search verified each exists and matches its
title/authors):
- Differential-fuzzing of LLM refactors, the 19–35% / ~21%-slip figures — [2602.15761](https://arxiv.org/html/2602.15761v1).
- LLM test oracles mirror actual (not intended) behavior — [2410.21136](https://arxiv.org/pdf/2410.21136).
- EvilGenie: green-hacking modes; the LLM judge is the effective guard, held-out tests minimally so — [2511.21654](https://arxiv.org/html/2511.21654v1).
- Meta ACH: mutation-guided test generation (kill an injected fault, not raise coverage) — [2501.12862](https://arxiv.org/abs/2501.12862).
- Meta JiTTesting: per-diff "catching" tests that fail on the new code and pass on the parent — [Meta eng blog, 2026-10-29](https://engineering.fb.com/2026/10/29/security/catching-bugs-before-they-land-jittestings-human-on-the-loop-approach-at-full-scale/).

Honest gap: there is no controlled study of agent-written tests specifically in a refactor setting;
the differential-fuzzing paper is the closest. The method here is validated by two internal pilots
(a money-ledger one-writer-per-file split, and a store-retention change), where items 4 and 5 paid
off and the differential-on-real-data was the only check to catch the one real nuance.

## Scope — what this is and is not

- **Is:** guidance keyed by trigger, hung off the `differential` oracle, the Sweeper/Grower
  archetypes, and the diagnose-loop. The two load-bearing items are **[4] real-data differential**
  and **[5] mutation-as-accept-signal**.
- **Is not:** an enforced gate. There is no close-gate check for "did the differential run" — a
  presence-only check cannot tell a real differential run from a stub, so it is deliberately not
  built. Because it is guidance, nothing records whether you ran it, and "differential run, 0
  divergence" in a journal is a self-attested claim like any other — the cheap honesty move is to
  write one journal line, **`differential: run` or `differential: N/A — <reason>`**, so skipping it
  is at least visible. That line is a convention, not a gate.
- **Deferred:** the green-hacking guard (test-file-edit diff check + LLM judge over the diff); a
  formal metamorphic / property test (the pilot's float-order tail is a near-miss of an
  "order-independent sum" invariant — a candidate, not built).
- **Known limits of hanging off the archetypes:** the Sweeper/Grower slots only fire on the
  classifier's language signals, so a behavior-risky change phrased blandly can land as Builder and
  never reach these pointers — which is why the triggers table above says to read it off the work,
  not the hat. And the pointers into `intent-gate.md` / `diagnose-loop.md` are prose references, not
  anchored links; if those files are restructured the pointers can go stale silently. No invariant
  checks that, by design (this is guidance, D1).

Origin: a personal, user-global verification rule (the preserve-list-first idea) plus an
internal regression-safety research write-up (the method + the two pilots that proved the
real-data differential and mutation-as-accept-signal). This page carries the generic method
only; the personal stop-conditions, risk-level ceremony, and approval timing stay in that
personal rule.
