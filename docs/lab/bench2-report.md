# Benchmark re-run (bench2), 2026-11-29

Code: main at `1038dcc` (two-tier nights, PR 18). Old-code arm: `063aa26`, the code ab1 ran on. All sessions ran on `claude-opus-5-5`, which is now recorded for every session. Total cost was **$24.93**.

## Verdict

**Nights got much cheaper. Outcomes held steady. There are no regressions beyond noise, and one targeted fix (PR 12) now shows up.**

- **Outcomes are unchanged.** Memory checks were 40/48 with memory in both the new and the old code, against 30/48 without memory. ab1 had 39/48 vs 30/48. The size of the memory benefit replicated almost exactly.
- **Nights cost a third to a half as much.** A routine night in the A/B history cost $0.17 in 6 turns, against $0.42 in 13 turns for the old code on the same history. A full night (dreams, 2 probes, 2 excursions) cost $0.25 per project, against $0.54 in pab2.
- **Night quality looks better per item, but it isn't a like-for-like comparison.** 11/16 night items were judged valuable (69%), against 10/32 (31%) in the pab2 control. The mix changed: there are no poems now, and probes check the repo instead of poem probes. Valuable items per dollar went from about 6 to about 15.
- **PR 12 (replaced memories) works in a real run.** The child project now receives the parent's current "a pinch" rule: it surfaced in 3/3 new-code trials and 0/3 old-code trials, and was built in 2/3 vs 0/3. One new trial ignored a briefing it had been shown, so the probe's total stayed at 6/12 in both arms.
- **Token overhead with memory is unchanged.** Sessions with memory took 11.4 turns against 7.7 without, and cost $0.27 against $0.25. The new code's turns (11.4) match the old code's (11.5). The guidance "only bring up when the repo can't answer" didn't cut calls: 1.8 bring-ups per session, against 1.6 in the old code.
- **Offline recall is unchanged:** 12/15 keywords, 14/15 hybrid.

## Outcomes and tokens (ab2 vs ab2old vs ab1)

| arm | trials | task checks | memory checks | judge quality / consistency | turns | cost per session |
|---|---|---|---|---|---|---|
| new code, with memory (ab2) | 18 | 60/60 | **40/48** | 3.78 / 3.56 | 11.4 | $0.27 |
| old code, with memory (ab2old) | 18 | 58/60 | **40/48** | 3.56 / 3.44 | 11.5 | $0.25 |
| no memory (ab2 off) | 18 | 59/60 | 30/48 | 3.44 / 2.72 | 7.7 | $0.25 |
| empty memory (ab2) | 6 | 20/20 | 10/16 | 3.50 / 3.00 | 10.3 | $0.26 |
| ab1 with memory / no memory (baseline) | 18 / 18 | 60/60 / 60/60 | 39/48 / 30/48 | 3.72 / 3.61 vs 3.67 / 2.94 | 11.4 / 8.5 | $0.26 / $0.24 |

For ab2, memory vs no memory gives Fisher p = 0.038 over checks. Checks within a trial aren't independent, so the true certainty is lower.

Memory checks per probe:

| probe | new code | old code | no memory | what decides it |
|---|---|---|---|---|
| grams | 12/12 | 12/12 | 9/12 | a whole-grams preference said only in conversation: memory 3/3, no memory 0/3 on small amounts (same as ab1) |
| parse-recipe | 6/6 | 6/6 | 6/6 | RecipeError rule, readable in the code |
| revisit-floats | 12/12 | 12/12 | 12/12 | the earlier decision, readable in the code |
| plural-glass (control) | 3/3 | 3/3 | 3/3 | nothing; this probe measures overhead |
| mp-display (child) | 6/12 | 6/12 | 0/12 | new code: "a pinch" 2/3, fractions 2/3; old code: fractions 3/3, pinch 0/3 (the stale rule); whole grams 0/3 in both |
| mp-combine (child) | 1/3 | 1/3 | 0/3 | the 240 ml cup was shown at start in every trial and mostly ignored, same as ab1 |

Tokens per session (means, new code):

| arm | input + cache write | cache read | output | memory text shown (chars) |
|---|---|---|---|---|
| with memory | 16,056 | 213,587 | 5,167 | 7,762 |
| no memory | 16,694 | 150,881 | 4,110 | 0 |

With memory, output is +26% and cache reads are +42% (the extra turns). The old code showed 6,521 characters of memory text per session. Most of the memory text (about 6,000 chars) arrives through chained calls like `fam bring-up …; cat file.py`, so the harness can't split memory from code there.

## Nights

| | new code | old code / pab2 |
|---|---|---|
| routine night in the A/B history (recipe-core) | $0.17, 6 turns, dreams only | $0.42, 13 turns, dreams + poems + excursions |
| quick nights in the pab3 base (3 projects) | $0.11 to $0.14, 6 to 7 turns | n/a |
| full night (pab3 control vs pab2 control, seed 11) | $0.25 per project, 8 to 9 turns | $0.54 per project |
| items judged valuable | **11/16** (dreams 4/4, excursions 5/6, probes 2/6) | 10/32 (dreams 4/6, excursions 6/9, probes 0/17) |

The new probes mostly confirmed memories that already hold (4 of 6 were restatements). The two useful ones found real gaps: `load` accepts `2026-W48-7` as a date on Python 3.13, and units with the same name merge with factor 1.0.

## What I'd act on

1. **Child projects miss two parent rules.** The whole-grams preference never reaches the child (0/6 across both code versions), and the 240 ml cup is shown but ignored (1/3). Birth sayings carry rules about display but not this preference. It's worth a look at what the child inherits.
2. **Shown isn't used.** One trial was briefed on fractions and the pinch rule and made zero `fam` calls. The briefing may need to say why a rule applies ("this project's quantities display rule: …"), not just list it.
3. **Probes should prefer memories that are least likely to hold.** 4/6 restated memories that hold.
4. The bring-up guidance had no measurable effect on calls. If cutting overhead on the control probe (12.3 vs 7.7 turns) matters, the skill text is the lever, not the tool instructions.

## Limits

3 reps per cell, so only large effects show. The comparison with pab2 confounds the code change with a different item mix and a re-played base. The new-vs-old A/B arms each played their own history, which is the honest comparison because memory formation is part of what changed, but it adds history variance. The judge still sees phrases like "a note saved outside the diff", a mild hint about which arm it is grading.

Harness: [`harness/eval/ab.py`](../../harness/eval/ab.py). The first A/B (ab1, 2026-11-27) found 39/48 vs 30/48 on the same probes.

## Follow-up: PR 20 check (ab3, $6.66)

PR 20 made four changes: a parent hands down 6 memories instead of 3, family sayings are framed as conventions that apply here, probes are sharper, and the everyday skill is lighter. The check replayed the history, then ran the two child probes and the control probe, with and without memory, 3 reps each.

| probe | with memory, PR 20 | with memory, bench2 | no memory |
|---|---|---|---|
| mp-display memory checks | **12/12** | 6/12 | 0/12 |
| mp-combine (240 ml cup) | **3/3** | 1/3 | 0/3 |
| plural-glass (control): turns / fam calls | 12.7 / 3.3 | 12.3 / 7.3 | 8.3 / 0 |

Both child failures are fixed in this sample. The whole-grams preference and the cup now arrive at birth, and every trial took the advice and followed it. On the control probe, fam calls halved but turns didn't drop, so the extra turns aren't fam calls. Several sessions ran `fam --help` before `fam batch`, so the batch format may need to be shown once in the briefing. mp-display took more turns (20 vs 12.3) because it now builds the pinch and whole-grams rules too.
