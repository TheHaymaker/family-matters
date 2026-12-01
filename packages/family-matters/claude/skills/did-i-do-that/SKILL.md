---
name: did-i-do-that
description: Own a Family Matters memory slip and fix it. Use when a remembered rule turned out outdated or wrong, when something should have been remembered and wasn't, or when a memory just caught a mistake (yours or the user's). Fixes the memory with `fam did-i-do-that`; a small celebration window opens when a memory caught a mistake, or when the user typed /did-i-do-that.
allowed-tools: Bash(fam *)
---

# Did I do that?

Something about this project's memory just went wrong, or right at the last second. Own it, fix the
memory so the next session gets it right, and celebrate.

**When the window opens:** the command opens it on its own when a memory caught a mistake (`caught`). If the
user typed `/did-i-do-that` themselves, add `--celebrate` so it opens for any kind. When you are fixing an
outdated, wrong or missing memory on your own initiative, leave `--celebrate` out: the fix happens quietly.

## 1. Work out what happened

From the conversation (and `$ARGUMENTS`, if the user said more), pick one:

| kind | what happened | needs |
|---|---|---|
| `outdated` | a memory was true once, but the decision or fact changed | `--memory-id` and `--correction` |
| `wrong` | a memory was never right | `--memory-id`, plus `--correction` if there is a right version (none forgets it, restorably) |
| `missing` | nothing was remembered, and something should have been | `--correction` |
| `caught` | a memory stopped a mistake: yours, or something the user was about to do | `--memory-id` |

To find the memory at fault, look in the briefing first, then `fam bring-up "what it was about" --strength 0.9`.
`fam inspect m00003` shows where a memory came from if you need to be sure. If no memory was at
fault and nothing is worth keeping, say so and stop: no celebration for nothing.

If it is unclear whether the user changed their mind or the memory was simply wrong, ask them in one line
before you change anything.

## 2. Fix it, in one call

Write the correction as one plain sentence a future session can follow, with the why
("Quantities show as fractions (1/3 cup), not decimals: the baker changed this in November").

```bash
fam did-i-do-that "one line on what happened" --kind outdated --memory-id m00003 --correction "..."
fam did-i-do-that "the memory stopped a ValueError" --kind caught --memory-id m00007
fam did-i-do-that "nobody wrote down the oven is Celsius" --kind missing --correction "Oven temperatures are Celsius"
```

Add `--celebrate` when the user typed `/did-i-do-that`, and `--no-window` if they asked for no celebrations. The output names the new memory and the moment's number.

## 3. Tell the user

One or two lines: what the memory said, what it says now (or which memory saved the day), and the new id.
A short "Did I do that?" is welcome; the window already did the rest.

Related: citing an inherited memory (`fam told-you-so` on something a relative handed down) brings on Celery
Man by itself. `fam celery-man` (or /celery-man) only opens a window. `fam home-movies` picks which GIF each window shows.
