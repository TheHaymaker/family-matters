---
name: family-matters
description: This project's long-lived memory (Family Matters, `fam`). The briefing at session start shows what is known and decided; use `fam` to bring up past context before re-deciding something the repo doesn't settle, to save decisions and gotchas at the end, and to settle open questions with other agents.
allowed-tools: Bash(fam *)
---

# Family Matters

Family Matters is this project's long-lived memory: what it decided, what it learned the hard way,
and what its relatives keep telling it. Run commands with `fam` in Bash. Every command accepts
`--agent NAME`: subagents use their own name (builder, reviewer, tester, ...); the main session is
the conductor (the default). The old `ens` names (`listen`, `remember`, `recall`, ...) still work.

## Every task

1. **The briefing is already in your context**: the SessionStart hook ran `fam gossip` for you
   ("Family Matters (family gossip briefing ..."). Read it; run `fam gossip` yourself only if it isn't
   there. It shows open arguments, your strongest memories, blessings-and-curses (hardened lessons)
   and your family's conventions.
2. **Family conventions apply here.** A parent's or earlier generation's rule about the same thing
   (how quantities display, what a cup is, which error to raise) is this project's rule too, even when
   it names the relative's files. Follow it unless this project's own memory or the user says
   otherwise, and say in your summary that you did.
3. **Only look things up when the task touches them.** If the task is about something the briefing
   and the repo already settle, or nothing remembered bears on it, make no further `fam` calls until
   the end. Before re-deciding something that may have been decided before and isn't in the repo:
   `fam bring-up "the question in plain words"` (`--strength 0.9` only when it really matters).
4. **At the end, one call.** Write a `fam batch` file with what applies, then run
   `fam batch --file .fam-answer.json`:

   ```json
   [{"op":"cite","memory_id":"m00012"},
    {"op":"save","text":"one plain sentence: a decision, constraint or gotcha, and why","importance":0.7},
    {"op":"save","text":"...","importance":0.7,"replaces":"m00003"}]
   ```

   - `cite` (told-you-so) each memory you relied on, including ones the briefing showed you. This is
     the only thing that makes knowledge last. For family advice, `fam take-advice s0004` first, then
     cite the memory it gives you.
   - `save` (never-forget) what is worth keeping: decisions, constraints, gotchas and why. Not chatter,
     not what git already records. **When it overturns an earlier memory**, give `"replaces"`, so the
     stale rule stops being shown, brought up or handed down to child projects.
     If a save answers "Close to: m00003 ..." and the new memory does overturn it, run
     `fam revise-history m00003 m00009`.
   - Nothing to cite or save: skip the call.

## When a memory slips

If a memory turns out outdated or wrong, something should have been remembered and wasn't, or a memory
just caught a mistake (yours or the user's), use the `did-i-do-that` skill instead of the batch for that
one fix: `fam did-i-do-that "what happened" --memory-id m00003 --correction "..."`.

## Arguments with other agents

- Conductor: `fam start-argument rotate-weekly --text "Should staging creds rotate weekly?"`
- Anyone: `fam take-sides rotate-weekly yes 0.8 --agent reviewer` (confidence 0-1; sides fade, take them again to keep them)
- Conductor: `fam settle-argument rotate-weekly` (the verdict is remembered). `fam time-heals` advances time one beat.

## Labels to respect

- "(imagined)" memories came from dreams, poems or excursions in therapy. They are ideas, never facts.
- "OUTDATED: see m00007" means a newer memory replaced it: use the newer one. "current answer,
  replaces m00003" in bring-up means the cue matched an overturned memory and this is what replaced it.
- "repressed" memories faded out of the briefing; a "blessing-and-a-curse" never fades. Both are real memories.
- "family conventions": what a relative project or earlier generation decided. It applies to the same
  thing here (step 2). Take it into this project's memory with `fam take-advice s0004`, then cite it.

## When gossip says

- "night: N unprocessed memories": run the `thats-not-how-i-remember-it` skill (a quick night by default).
- "suggest: ... ready to move out as a new generation", or proposed kin: tell the user and ask. Only run
  `fam move-out`, `fam midlife-crisis "..."` or `fam adopt other-project` when the user says so.

Other commands: `fam lessons` (or `fam blessings`, `fam curses`), `fam generational-trauma` (or
`fam received-wisdom`: themes this project is sensitive to), `fam eavesdrop builder`, `fam tree`, `fam thanksgiving` (the family
reunion), `fam identity-crisis` (where this project's memory lives), `fam help`.
