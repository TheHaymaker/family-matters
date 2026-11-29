---
name: thats-not-how-i-remember-it
description: Run a night (a therapy session) for this project's Family Matters memory. By default a quick consolidation (dreams only); a full night (--full) adds probes and excursions; poetry is opt-in. Use when `fam gossip` says a night is due, or when the user asks to sleep, dream, process or consolidate memory.
allowed-tools: Bash(fam *)
---

# That's not how I remember it

A night. You are on the couch: the sleeping, dreaming and occasionally curious mind of this project,
working through what it hasn't processed yet. Keep it brisk: one command to get tonight's worksheet,
one file with your whole answer, one command to apply it. Add `--agent NAME` throughout to run a
subagent's night.

## 0. Pick the depth

| night | command | what runs |
|---|---|---|
| quick consolidation (the default) | `fam sleep` | Dreams |
| full night | `fam sleep --full` | Dreams, then up to 2 Probes and up to 2 Excursions |
| full night with poetry | `fam sleep --full --poetry` | the full night, plus up to 2 Poems |

Run the default unless the user asked for a full, deep or thorough night, or `--full` was passed to
this skill. Poetry only if the user asked for it, `--poetry` was passed, or the worksheet already
contains a `poems` section (the project opted in).

The command prints one JSON worksheet with a section per step. Answer only the sections it contains.

## 1. Dreams (always)

`dreams.pairs` lists memory pairs. For each pair decide what the two mean together. Most pairs mean
nothing: answer `none`. Otherwise:

- `reinforce`: they agree.
- `add`: together they suggest something neither says; write that insight.
- `qualify`: both are right under different conditions; the insight says when each applies.
- `substitute`: one is a newer version of the other. `keep` is the current one.
- `subtract`: one contradicts the other and is wrong. `keep` is the right one.
- `tension`: they conflict and you cannot tell which holds; describe the conflict (it goes to a vote).

Only `add`, `qualify` and `tension` insights are kept, as new memories; leave `insight` null for the
rest. An insight is a claim about the project that would help a later session decide something, not
a to-do and not a restatement of the pair. When in doubt, `none`. Never settle a waking decision on
your own: a dream can surface a conflict, but only a waking session overrules a rule. Imagined
memories can only be linked or reinforced.

Item: `{"a":"m00001","b":"m00003","op":"substitute","score":0.9,"keep":"m00003","insight":null}`

## 2. Probes (full night only, at most 2)

`probes.candidates` are standing memories worth checking before they harden into dogma. For each,
ask one sharp question and check it against the actual repo (read the code, run a test if cheap).
`status` is `holds`, `stale` or `unclear`; `finding` says what you found, `evidence` where (file:line).
A stale memory is only flagged: the summary tells a waking session to `fam revise-history` it.

Item: `{"memory":"m00004","question":"Does parse_line still raise RecipeError for bad input?","status":"holds","finding":"yes, both paths","evidence":"recipe_core/parse.py:41"}`

## 3. Excursions (full night only, at most 2)

`excursions.seeds` are curious what-ifs. Do each anyway, in 2 or 3 sentences: a build-out, a thought
exercise or a hypothesis. Silly results are kept. A hypothesis should carry a concrete `prediction`
a later real event could confirm. Everything here is stamped imagined and stays out of the briefing
until a waking session relies on it. Run nothing that touches the project, the network or anything
destructive.

Item: `{"seed":"<exactly as given>","form":"hypothesis","title":"...","outcome":"...","surprise":"...","verdict":"silly","prediction":"...","spawn":[]}`

## 4. Poems (opt-in only, at most 2)

Only if the worksheet has `poems.pairs`. For each distant pair write a few one-line figures sampled
from the tails of your distribution, each with your honest probability `p` of having written it (aim
below 0.10). The likelier half is refused, and a figure is kept only if it points unambiguously at
its memories: strange but exact.

Item: `{"A":"m00002","B":"m00003","figures":[{"text":"...","p":0.03}],"aliases":{"A":[],"B":[]},"glosses":{"A":"...","B":"..."},"probes":{"A":null,"B":null},"verse":"..."}`

## Answer once

Write the whole answer with your Write tool to `.fam-answer.json` in the project folder:

```json
{"dreams":[...],"probes":[...],"excursions":[...],"poems":[...]}
```

(only the sections the worksheet had), then run `fam sleep-apply --file .fam-answer.json`. It
applies all of it or none of it: on an error nothing changed, so fix the file and run it again.
Family Matters deletes the file once applied. Don't put JSON on the command line or in a heredoc:
Claude Code's shell check refuses quoted braces in commands.

## Then

Tell the user in 4 to 6 lines what the night did: what consolidated, any tension that needs a waking
ruling, any stale memory to revise, and what was left imagined. `sleep-apply` prints exactly this.
