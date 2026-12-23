<p align="center">
  <img src="assets/banner.svg" alt="Family Matters: memory for Claude Code that fades, dreams and runs in the family" width="720">
</p>

<p align="center">
  <b>Claude Code remembers what you told it, not just what's in the repo.</b><br>
  Memory that never forgets a decision, lets go of what stops mattering,<br>
  and hands its conventions down to the projects that come after.
</p>

<p align="center">
  <a href="#install">Install</a> ·
  <a href="#why-family-matters">Why</a> ·
  <a href="#did-i-do-that-and-celery-man">Did I do that?</a> ·
  <a href="#how-it-works">How it works</a> ·
  <a href="#what-the-lab-found">Results</a> ·
  <a href="#how-it-compares">Compared with others</a>
</p>

---

## The problem

Every new Claude Code session starts from the repo. Anything that was only ever *said* is gone: "whole grams only, the baker hates decimals", "we tried Postgres, it was a disaster", "this project shows fractions, not 0.33". So Claude re-asks, re-decides, or quietly does the opposite.

Family Matters gives each project a memory that Claude writes to as it works and hears from at the start of every session.

```console
# Monday: the baker mentions it once, in chat.
> whenever we show grams, whole grams only
  fam never-forget "Whenever we show grams, whole grams only (the baker asked)"

# Next week, a brand new session. The SessionStart hook briefs Claude:
$ fam gossip
memory: 2 active, 0 repressed, 0 blessings-and-curses
  m00001 short 0.80: Whenever we show grams, whole grams only (the baker asked)
  m00002 short 0.70: Errors raise RecipeError, never ValueError

> add a to_grams helper
  1 tsp sugar → "4 g"        # without memory, 0 of 3 sessions did this: they printed "4.2 g"
```

## Why Family Matters

- **It measurably keeps Claude consistent.** In a controlled A/B on real Claude sessions, work stayed consistent with earlier decisions in **40/48** checks with memory against **30/48** without, and an earlier run found nearly the same (39/48). A preference only ever said in chat was honored **3/3 vs 0/3**. ([results](#what-the-lab-found))
- **It forgets on purpose.** Memories fade unless they're used, and unused ones are repressed out of the briefing. The briefing stays around **200 tokens** whether a project has 20 memories or 2,000.
- **It knows when you changed your mind.** An overturned decision is marked replaced and never briefed, recalled or handed down again, so the old rule doesn't sneak back.
- **Projects have families.** A new project born from `recipe-core` starts out hearing its parent's conventions. In the latest check, child projects followed them **12/12**, against **0/12** with no memory.
- **It sleeps on it.** Cheap nights ($0.17 for a routine one) pair new memories with old ones and catch contradictions; full nights check doubtful memories against the actual code.
- **It owns its mistakes.** `/did-i-do-that` fixes a stale, wrong or missing memory in one command, and a window celebrates when a memory saves the day. Inherited wisdom that works gets Celery Man. ([see it](#did-i-do-that-and-celery-man))
- **Nothing to run.** Plain files in `~/.family-matters`, no API key, no server, no vector database. A CLI, a few skills and a SessionStart hook.

**What it won't do:** make Claude better at the work itself (task checks were the same with and without memory), or help where the code already shows the answer. It carries what the repo doesn't hold. That costs about 8% more per session.

## Did I do that? (and Celery Man)

<p align="center">
  <img src="assets/screenshots/did-i-do-that-window.png" alt="The Did I do that? window" height="220">
  &nbsp;&nbsp;
  <img src="assets/screenshots/celery-man-cascade.gif" alt="Recording of 'computer, load up Celery Man' cascading 20 floating windows over a terminal" height="220">
</p>

<p align="center">
  <sub>
    Live recording of <code>computer, load up Celery Man</code> ·
    <a href="assets/screenshots/celery-man-cascade.mp4">MP4 video</a> ·
    <a href="assets/screenshots/celery-man-cascade.png">PNG screenshot</a>
  </sub>
</p>

Memory slips happen. Family Matters owns them, fixes them in one command, and makes a little noise about it.

**`/did-i-do-that`** fixes the memory at fault and logs the moment:

| what happened | what it does |
|---|---|
| a memory **caught a mistake**, Claude's or yours | cites it, so it gets stronger, and **the window opens** |
| a memory was **outdated** | the correction replaces it, so the old rule is never briefed or handed down again |
| a memory was **wrong** | replaces it, or forgets it (restorable) |
| something was **missing** | saves the memory that should have been there |

Claude runs it on its own when it spots one of these. The "Did I do that?" window opens when a memory catches
a mistake, and every time **you** type `/did-i-do-that`; the other fixes Claude makes on its own are quiet.

```console
> wait, don't raise ValueError here
  fam did-i-do-that "a memory stopped a ValueError" --memory-id m00007
  Did I do that? (caught, moment #3 for this project) m00007 now intermediate 0.91 (a window just opened)
```

**Give me Celery Man.** When Claude relies on something a related project handed down (it cites an inherited
memory and the work goes through), Celery Man dances in a small window. `/celery-man` brings him on demand.
And if you type **"computer, load up Celery Man"**, the computer obliges: twenty windows cascade across the
screen, and Claude answers in character. Click any tile (or press `Esc` / `Return` / `Space`) to dismiss the
whole cascade in one action.

**Why 20 cascading windows don't tank performance.** Spawning 20 real Tkinter windows and repainting each one on
the CPU every GIF frame takes ~2.3 s cold (for a 136-frame GIF) and burns ongoing WindowServer/CPU time. Instead,
the cascade renders inside **one transparent floating overlay**:

- **macOS (`celebrate_mac.swift`):** a single borderless, click-through transparent `NSWindow` hosts all 20
  macOS-styled `CALayer` tiles sharing one decoded `CAKeyframeAnimation` on the GPU (**~0% CPU** during playback).
  The helper stays warm on a UNIX domain socket (`celebrate-<hash>.sock`) with an in-memory GIF cache and exits
  cleanly after 10 minutes idle, cutting a 136-frame decode from **~1.8 s** (Tk) to **~156 ms** cold and **~1.6 ms**
  on warm repeat triggers.
- **Windows:** a single borderless fullscreen Tk overlay using native DWM `-transparentcolor` click-through
  transparency draws all 20 staggered tiles sharing one decoded `PhotoImage` frame list.
- **Linux:** a single RGBA composited GTK3 overlay (`celebrate_linux.py`, when PyGObject + a compositor are
  available) renders all 20 tiles with native `GdkPixbufAnimation`, falling back gracefully to Tk or a browser
  window when no compositor is present.
- **Single close escape hatch:** one click on any tile or pressing `Esc` / `Return` / `Space` clears all layers
  and dismisses the entire cascade immediately (no lingering windows).

| macOS (AppKit + CoreAnimation GPU) | Linux (Ubuntu 24.04 · GTK3 RGBA) | Windows 11 (DWM `-transparentcolor`) |
|---|---|---|
| <img src="assets/screenshots/celery-man-cascade.png" alt="macOS transparent Celery Man cascade" width="280"> | <img src="assets/screenshots/celery-man-linux.png" alt="Linux GTK3 RGBA transparent Celery Man cascade" width="280"> | <img src="assets/screenshots/celery-man-windows.png" alt="Windows 11 DWM transparent Celery Man cascade" width="280"> |

Each window plays one of a few public GIFs at random, fetched on first use and cached; the repo stores only
the links (offline, it falls back to the plain title card shown on the left). Put your own clips in
`packages/family-matters/celebrate/local/`, or use `fam home-movies`. Windows never open in CI, SSH or
headless sessions, or with `FAM_CELEBRATE=0`. [Details](packages/family-matters/README.md#celebration-windows).

## Install

Needs Claude Code and Python 3.

```bash
git clone https://github.com/TheHaymaker/family-matters
cd family-matters/packages/family-matters
./install.sh --hook          # add --mcp to also register an MCP server
```

You get the `fam` command, the `family-matters` and `thats-not-how-i-remember-it` skills, and a SessionStart hook that runs the briefing. Your `~/.claude/settings.json` is backed up and merged. Then just work: Claude uses the skills on its own. From a terminal, try `fam gossip`, `fam bring-up "..."`, `fam tree` and `fam help`.

The [package README](packages/family-matters/README.md) has every command and what the family calls things.

## How it works

```mermaid
%%{init: {'theme':'base','themeVariables':{'primaryColor':'#FFE9A8','primaryBorderColor':'#2A1A06','primaryTextColor':'#1F2A44','lineColor':'#3E8C95','secondaryColor':'#CFE6E8','tertiaryColor':'#E8EEF7','edgeLabelBackground':'#FFF7E0','fontFamily':'Georgia, serif'}}}%%
flowchart LR
    S([Session starts]) -->|SessionStart hook| L["fam gossip<br/><i>briefing: strongest memories,<br/>blessings-and-curses, family advice</i>"]
    L --> W[Claude works on the task]
    W -->|before re-deciding| R["fam bring-up"]
    R --> W
    W -->|decided or learned something| M["fam never-forget"]
    W -->|a memory shaped the work| U["fam told-you-so"]
    M --> Store[(project memory<br/>~/.family-matters)]
    U --> Store
    R -.-> Store
    Store -.->|next session| L
```

The briefing holds only the strongest active memories, so it stays around 200 tokens however much is stored.

## Decay: forgetting on purpose

Every memory fades a little each beat. Using it slows the fade and moves it up a tier. Memories nobody uses are repressed: out of the briefing, but still searchable.

```mermaid
%%{init: {'theme':'base','themeVariables':{'primaryColor':'#FFE9A8','primaryBorderColor':'#2A1A06','primaryTextColor':'#1F2A44','lineColor':'#3E8C95','secondaryColor':'#CFE6E8','tertiaryColor':'#E8EEF7','edgeLabelBackground':'#FFF7E0','fontFamily':'Georgia, serif'}}}%%
stateDiagram-v2
    direction LR
    state "Blessing and a curse" as Blessing
    [*] --> Short: fam never-forget
    Short --> Intermediate: 2 spaced uses
    Intermediate --> Long: 5 spaced uses
    Short --> Repressed: faded below 0.05
    Intermediate --> Repressed
    Long --> Repressed
    Repressed --> Short: recovered by a strong, close bring-up
    Repressed --> Attic: untouched for a long time
    Intermediate --> Blessing: used often, consolidated,<br/>reinforced in a dream
    Long --> Blessing
    Attic --> Short: restore
```

| tier | keeps per beat | gets there by |
|---|---|---|
| short | 80% | being new |
| intermediate | 95% | 2 uses, spaced apart |
| long | 99% | 5 spaced uses |
| repressed | stops fading | dropping below 0.05 |
| blessing-and-a-curse | never fades | 4+ uses, 2 nights consolidated, reinforced in a dream; only a vote overturns it |

Each use also raises a memory's floor, so one used about 7 times is never repressed. When a decision is overturned (`fam revise-history`, or `fam never-forget --replaces`), the old memory is marked outdated and never briefed, recalled or handed down again. In a 2,000-memory simulation, the briefing stayed under 200 tokens while 1,425 memories sat repressed on disk.

## Generations and generational trauma

Related projects form a family. What passes between them is advice and temperament, never rules.

```mermaid
%%{init: {'theme':'base','themeVariables':{'primaryColor':'#FFE9A8','primaryBorderColor':'#2A1A06','primaryTextColor':'#1F2A44','lineColor':'#3E8C95','secondaryColor':'#CFE6E8','tertiaryColor':'#E8EEF7','edgeLabelBackground':'#FFF7E0','fontFamily':'Georgia, serif'}}}%%
flowchart TB
    RC["recipe-core"] -->|advice, baggage,<br/>traits, generational trauma| MP["meal-planner"]
    RC --> PT["pantry-tracker"]
    MP --> GB["grocery-bot"]
    RC -. moves out .-> RC2["recipe-core@2"]
    MP <-. "adoption (you approve)" .-> TL["trail-log"]
```

- **Unsolicited advice.** Start a project with `FAM_PARENTS=recipe-core` and it's born hearing its parent's 3 most relied-on memories. They're labelled advice only. The child takes one (`fam take-advice`) if it fits, then has to confirm it by use. A few memories can also be handed down intact as **baggage**.
- **Traits.** Curiosity, skepticism, steadiness and expressiveness are read from how a project actually lived, and they tune its settings. A child starts from a blend of its relatives' traits until its own experience takes over.
- **Generational trauma.** A big experience, like a credential leak, leaves a lasting sensitivity to that theme. It passes down at half strength per generation, fades in a calm life, and comes back at full strength after a similar experience. See it with `fam generational-trauma`.

```mermaid
%%{init: {'theme':'base','themeVariables':{'primaryColor':'#FFE9A8','primaryBorderColor':'#2A1A06','primaryTextColor':'#1F2A44','lineColor':'#3E8C95','secondaryColor':'#CFE6E8','tertiaryColor':'#E8EEF7','edgeLabelBackground':'#FFF7E0','fontFamily':'Georgia, serif'}}}%%
flowchart LR
    E(["a credential leak"]) -->|"generational trauma(theme), strength 1.0"| G["grandparent"]
    G -->|"passes on at half strength"| P["parent: 0.5"]
    P -->|"half again"| C["child: 0.25"]
    P -. "a calm life fades it<br/>by 0.85 per night" .-> P
    C -. "a similar experience<br/>renews it to full" .-> C
```

- **Moving out.** When the world a project's memories describe has changed (many decisions overturned, 60 nights, or talk of a rewrite or migration), Family Matters suggests a new generation. You decide: `fam move-out`, `fam stay-home`, or `fam midlife-crisis "v2 rewrite"` to do it now. The old generation retires as the parent of `project@2`.
- **Thanksgiving** (`fam thanksgiving`) gathers the family: advice that held up gains weight, advice voted down loses it, and when unrelated projects keep learning the same thing, it proposes an adoption for you to approve.

## Nights

When enough unprocessed memories pile up, `fam gossip` mentions that a night is due. Run `/thats-not-how-i-remember-it` (or one of seven aliases, such as `/things-will-look-better-in-the-morning`) to sleep on it.

Nights come in two depths, so routine housekeeping stays cheap:

- **Consolidation (the default, `fam sleep`):** **Dreams** only. New memories are paired with older and repressed ones, and Claude decides whether each pair reinforces, links, qualifies, replaces or contradicts, or is an open tension. The night that runs on its own at session start is always this one.
- **Full night (`fam sleep --full`):** for a real sit-down, not a power nap. Dreams, then:
  - **Probes** (up to 2) check vague or untested memories against the actual repo before they harden into dogma. A stale one is flagged for a waking `fam revise-history`, never rewritten overnight.
  - **Excursions** (up to 2) follow curious what-ifs as thought experiments and hypotheses.
- **Poetry (`--poetry`, with `--full`):** opt-in one-line figures connecting unrelated memories. A playful extra that adds lateral search keys without pretending to settle anything.

Claude answers the whole night in one file (`fam sleep-apply --file .fam-answer.json`), applied all or nothing. Anything a night invents is labelled *imagined* and stays out of the briefing until a waking session actually uses it.

> Dreams can clarify and connect, and probes can surface doubts, but neither can overrule a waking decision on its own.

## What the lab found

This repo is also a lab: `harness/lab.py` runs headless Claude sessions against the [test projects](test-projects) and records what memory looked like after every step.

The A/B harness ([`harness/eval/ab.py`](harness/eval/ab.py)) builds a history of decisions on a recipe project, some written into code and some only said in chat. Then it gives fresh sessions new tasks with and without memory, 3 reps each, scored by hidden checks and a blind judge. It has run twice, a few days apart, on different code (ab1 and [bench2](docs/lab/bench2-report.md)), and the gap replicated:

| | with memory | without |
|---|---|---|
| did what was asked | 60/60 | 59/60 |
| **consistent with earlier decisions** | **40/48** (ab1: 39/48) | 30/48 (ab1: 30/48) |
| a preference only ever said in chat | **3/3** | 0/3 |
| a child project following its parent's conventions | **12/12** | 0/12 |
| a child using its parent's 240 ml cup | **3/3** | 0/3 |
| blind judge: consistency / quality (1 to 5) | **3.56** / 3.78 | 2.72 / 3.44 |
| turns / cost per session | 11.4 / $0.27 | 7.7 / $0.25 |

The child rows come from the follow-up check after [PR #20](https://github.com/TheHaymaker/family-matters/pull/20); before it, children got 6/12 and 1/3. Nights after the two-tier change cost $0.17 for a routine one and $0.25 for a full one, against $0.42 and $0.54 before.

Memory doesn't make Claude better at the work. It carries what the repo doesn't hold, almost entirely through the session-start briefing. Where the code already shows a decision, both arms scored the same. Samples are small (p = 0.038 on the main row, and checks within a trial aren't independent), so only large effects show. Full write-up: [docs/lab/bench2-report.md](docs/lab/bench2-report.md).

## How it compares

Family Matters sits on top of Claude Code's own memory rather than replacing it: `CLAUDE.md` is still the right home for rules everyone should follow. Here is how it lines up against Claude Code's built-in memory and five well-known memory systems. Details come from each project's own docs as of November 2026. Numbers in the last row are each project's own claims, measured on different tests, so they can't be compared with each other.

| | **Family Matters** | **Claude Code** (CLAUDE.md + auto memory) | **GitHub Copilot Memory** | **claude-mem** | **Mem0** | **Letta** (sleep-time agents) | **Zep / Graphiti** |
|---|---|---|---|---|---|---|---|
| **What it is** | CLI, skills and hooks for Claude Code | built into Claude Code | built into Copilot agents | Claude Code plugin | memory library, server or cloud | agent framework and server | temporal knowledge graph library, Zep cloud |
| **Who writes memories** | Claude, by command, when it decides or learns something | you write CLAUDE.md; Claude writes auto memory when it judges something worth keeping | the agent, with a tool call | automatic: every tool call is captured and compressed by a background model | automatic: an LLM extracts facts from each conversation | a background agent edits memory blocks every few turns | automatic: an LLM extracts entities and facts from each episode |
| **What a session sees at start** | a briefing of the ~12 strongest memories, about 200 tokens | all CLAUDE.md files, plus the first 200 lines of `MEMORY.md` | the most recent memories for the repo | an index of recent observations, about 800 tokens | whatever the app retrieves | memory blocks always in context | whatever the app retrieves |
| **Finding older memories** | `fam bring-up`: keyword plus local embedding search | Claude opens topic files from the index | not yet (search is planned) | search, then timeline, then full detail on demand | vector + BM25 + entity matching | conversation and archival search tools | vector + keyword + graph traversal |
| **Overturned or stale facts** | marked replaced, never briefed or inherited again; probes check memories against the repo | edited by hand or by Claude | each memory cites code, checked before use and corrected if wrong | not handled | accumulates (current algorithm is add-only) | the background agent rewrites blocks | old facts invalidated with time windows, kept as history |
| **Forgetting** | decay by tier; unused memories repressed, then archived | none; the index is capped at 200 lines | deleted after 28 days unused | none | none | none (blocks have size limits) | none |
| **Offline processing** | nights: dreams pair new and old memories; full nights add probes and excursions | none documented (an "auto dream" has been reported in testing) | none (rejected as too costly at scale) | session summary at the Stop hook | none | the sleep-time agent | graph building at ingest |
| **Across projects** | families: advice, baggage, traits and generational trauma pass to related projects | user-level CLAUDE.md applies everywhere | user preferences across repos | per project | scoped by user, agent or session | blocks can be shared between agents | shared graphs by group |
| **Infrastructure** | plain files, no API key | none | GitHub | local worker, SQLite, model calls | LLM and embedding API, vector store | server with a database, LLM API | Neo4j or similar, LLM API |
| **Measured effect** | consistency with earlier decisions 30/48 → 40/48 in our A/B (39/48 in an earlier run) | not published for auto memory | PR merge rate 83% → 90% | not published | LoCoMo 92.5, LongMemEval 94.4 (hosted platform) | about 5x less test-time compute at equal accuracy (sleep-time compute paper) | DMR 94.8%; LongMemEval accuracy up to +18.5% (Zep paper) |

**What Family Matters does that the others don't:** memories fade unless they're used, so the briefing stays small however much is stored; overturned decisions are tracked and kept out of later sessions and child projects; and related projects inherit from each other.

**What others do that Family Matters doesn't, yet:**

- **Automatic capture.** claude-mem, Mem0 and Zep write memories from what actually happened. Family Matters only keeps what Claude chooses to save, so a preference said once in chat can slip by.
- **Citations.** Copilot ties each memory to the code that supports it and checks it before use. Family Matters' probes do this for a few memories per full night, not every time a memory is used.
- **A timeline of changes.** Zep keeps when each fact became true and stopped being true. Family Matters knows what replaced what, but not when.
- **Task-aware context.** Most systems retrieve for the current request. Family Matters' briefing is the same for every task until Claude runs `fam bring-up`.

Sources: [Claude Code memory](https://code.claude.com/docs/en/memory), [Copilot memory blog](https://github.blog/ai-and-ml/github-copilot/building-an-agentic-memory-system-for-github-copilot/) and [docs](https://docs.github.com/en/copilot/concepts/agents/copilot-memory), [claude-mem](https://www.mintlify.com/thedotmack/claude-mem/hooks-architecture), [Mem0](https://github.com/mem0ai/mem0), [Letta sleep-time agents](https://docs.letta.com/guides/agents/architectures/sleeptime/index.md), [Graphiti](https://github.com/getzep/graphiti) and the [Zep paper](https://arxiv.org/abs/2501.13956).

## This repo

| folder | what |
|---|---|
| [`packages/family-matters`](packages/family-matters) | the `fam` CLI, skills, hook, MCP server and the memory engine |
| [`test-projects`](test-projects) | small related projects for Claude sessions to work on, each with a `tasks.json` |
| [`harness`](harness) | `lab.py`: runs sessions and nights in isolated homes, with snapshots and a report |
| [`docs/lab`](docs/lab) | lab write-ups behind the numbers in this README |
| [`assets`](assets) | logo and banner |

```bash
python3 harness/lab.py setup                                              # once
python3 harness/lab.py play smoke1 harness/scenarios/smoke.json --fake    # offline, seconds
python3 harness/lab.py play smoke2 harness/scenarios/smoke.json           # real Claude, a few minutes
```

Tests: `cd packages/family-matters && python3 test_claude_code.py` (and the other `test_*.py`).

