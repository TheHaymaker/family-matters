"""fam: Family Matters for Claude Code, as a command (used by the family-matters skills) or an MCP server.

    fam gossip | fam never-forget "..." | fam bring-up "..." | fam dream-pairs | ...   (see `fam help`)
    fam mcp        claude mcp add --transport stdio --scope user family-matters -- fam mcp

Every family has its memories, its baggage and its unresolved trauma. This one is yours.
Nights run through the /thats-not-how-i-remember-it skill (seven other family sayings are aliases).

Layout (FAM_HOME, default ~/.family-matters):
    family/                         the family: tree, traits, generational trauma, advice, baggage, lore
    projects/<member>/state/        that project's household (notes, arguments, who sided with whom)
    projects/<member>/memory/<agent>/   each agent's own tiered memory

The project is FAM_PROJECT, else the folder Claude Code was started in. A project joins the family
as a founder the first time, or as a child of FAM_PARENTS (comma-separated). Every tool takes an
optional `agent` (default "conductor"), so subagents can be other members of the household.

Claude is the patient, the therapist, the poet and the runaway: the therapy (night) tools work in
two steps. The first returns what to judge (pairs, distant pairs, seeds); Claude answers with JSON;
the second applies it.

Environment (each FAM_* also reads its old ENSEMBLE_* name, so installs from before the rename work):
    FAM_HOME       state folder (default ~/.family-matters; an existing ~/.ensemble is used until migrated)
    FAM_PROJECT    project name (default: the working folder's name)
    FAM_PARENTS    parent projects, used once when the project first joins the family
    FAM_ROSTER     household members (default conductor,builder,reviewer,tester)
    FAM_EMBEDDER   keywords (default) | hybrid | model2vec | gemini | st   (fixed once a store exists)
    FAM_SLEEP_AT   unprocessed memories that make therapy overdue (default 30)
    FAM_WEAVE      1: a session first weaves earlier one-line figures into one longer poem (default 0:
                   an experiment that showed no measurable benefit; poems stay a playful one-liner feature)
    FAM_POEM_LENS  1: dreams, poems and excursions see the latest woven poem as a lens (default 0:
                   in two blind A/Bs it made no measurable difference; see harness/README.md)
    FAM_EXCURSIONS excursion seeds per full night (default 1, capped at 2 by fam sleep)
    FAM_POETRY     1: allow poems on full nights (default 0; consolidation nights never make poems)
    FAM_NIGHT_SEED fixes which pairs and seeds a session picks (experiments: two arms see the same ones)

`fam --listen` prints the family gossip briefing, never failing: use it as a SessionStart hook. On a
new session (the hook's input says source "startup") it first advances the beat: one session, one beat.
Old names still work: `ens` is a shim for `fam`, and every old command (`ens listen`, `ens remember`,
`ens lessons`, ...) is an alias of its new name.
"""
import contextlib
import json
import os
import random
import re
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from family import Family                     # noqa: E402
from family_view import render_html, to_mermaid  # noqa: E402
from mdensemble import MdEnsemble             # noqa: E402
from memory import MemoryStore                # noqa: E402
from tools import Player                      # noqa: E402


def env(name, default=None):
    """FAM_<name>, else ENSEMBLE_<name> (its name before the rename), else default."""
    for prefix in ("FAM_", "ENSEMBLE_"):
        if os.environ.get(prefix + name) is not None:
            return os.environ[prefix + name]
    return default


def default_home():
    """~/.family-matters; an old ~/.ensemble keeps being used until install.sh migrates it."""
    new, old = os.path.expanduser("~/.family-matters"), os.path.expanduser("~/.ensemble")
    return old if os.path.isdir(old) and not os.path.exists(new) else new


HOME = os.path.expanduser(env("HOME") or default_home())
ROSTER = [r.strip() for r in env("ROSTER", "conductor,builder,reviewer,tester").split(",") if r.strip()]
SLEEP_AT = int(env("SLEEP_AT", "30"))
WEAVE = env("WEAVE", "0") != "0"
POEM_LENS = env("POEM_LENS", "0") != "0"
EXCURSIONS = int(env("EXCURSIONS", "1"))
THERAPY = "/thats-not-how-i-remember-it"


def _seed(step):
    """A therapy step's random seed: fixed by FAM_NIGHT_SEED (per step), else fresh."""
    fixed = env("NIGHT_SEED")
    return (int(fixed) * 7919 + step) % (1 << 30) if fixed else random.randrange(1 << 30)
LENS = ("A poem woven on an earlier night from this memory's one-line figures. It is a lens, not "
        "evidence: let it suggest where a memory bends, what two memories share, or what to try; "
        "decide only from the memories themselves (and the code, if you check).")


def project_name():
    if env("PROJECT"):
        return env("PROJECT")
    base = os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd()
    return os.path.basename(os.path.abspath(base)) or "default"


def make_embedder():
    kind = env("EMBEDDER", "keywords")
    if kind == "keywords":
        return None
    import embeddings as E
    return {"model2vec": E.Model2VecEmbedder, "hybrid": E.HybridEmbedder, "gemini": E.GeminiEmbedder,
            "st": E.SentenceTransformerEmbedder}[kind]()


_EMB = None
_EMB_LOADED = False


def emb():
    global _EMB, _EMB_LOADED
    if not _EMB_LOADED:
        _EMB, _EMB_LOADED = make_embedder(), True
    return _EMB


def paths(member):
    root = os.path.join(HOME, "projects", member.replace("/", "_"))
    return os.path.join(root, "state"), os.path.join(root, "memory")


def family():
    return Family(os.path.join(HOME, "family"), emb())


def member():
    """The living generation of this project, joining the family if it is new."""
    f, proj = family(), project_name()
    fam = f._load()
    living = [(m["gen"], n) for n, m in fam["members"].items()
              if n.split("@")[0] == proj and m["status"] == "living"]
    if living:
        return max(living)[1]
    if any(n.split("@")[0] == proj for n in fam["members"]):
        raise RuntimeError(f"{proj} has no living generation")
    parents = [p.strip() for p in env("PARENTS", "").split(",") if p.strip()]
    parents = [current(f, p) for p in parents]
    f.birth(proj, os.path.join(paths(proj)[1], "conductor"), [p for p in parents if p])
    return proj


def current(f, proj):
    fam = f._load()
    living = [(m["gen"], n) for n, m in fam["members"].items() if n.split("@")[0] == proj and m["status"] == "living"]
    return max(living)[1] if living else None


def player(agent="conductor"):
    m = member()
    state, mem = paths(m)
    roster = ROSTER if agent in ROSTER else ROSTER + [agent]
    ens = MdEnsemble(state, roster)
    store = MemoryStore(os.path.join(mem, agent), emb())
    return Player(ens, agent, store, family=family() if agent == "conductor" else None, family_member=m)


def listen_text(agent="conductor"):
    p = player(agent)
    out = p.listen()
    pressure = p.memory.sleep_pressure()
    if pressure >= SLEEP_AT:
        out += (f"\nnight: {pressure} unprocessed memories (run {THERAPY} for a quick consolidation, "
                "or fam sleep --full when you have a minute)")
    return out


# ------------------------------------------------- the two-step night protocol
def _pending(agent, kind, data=None):
    """Save step 1's plan for step 2 (data given), or load it. Step 2 needs step 1's exact plan."""
    p = os.path.join(paths(member())[1], agent, f"pending_{kind}.json")
    if data is None:
        step1 = {"dream": "dream-pairs", "poem": "poem-pairs", "excursion": "excursion-seeds",
                 "probe": "probe-candidates", "night": "sleep", "weave": "poem-weave"}[kind]
        if not os.path.exists(p):
            raise RuntimeError(f"nothing pending: run `fam {step1}` first")
        with open(p) as f:
            pend = json.load(f)
        if "plan" not in pend:
            raise RuntimeError(f"this pending step is from an older version: run `fam {step1}` again")
        return pend
    with open(p, "w") as f:
        json.dump(data, f)


def _done_pending(agent, kind):
    """Step 2 applied: drop the plan so the same answers can't be applied twice."""
    try:
        os.remove(os.path.join(paths(member())[1], agent, f"pending_{kind}.json"))
    except FileNotFoundError:
        pass


def _unmatched(note, keys):
    return f"; {len(keys)} {note}: {', '.join(keys[:5])}{' ...' if len(keys) > 5 else ''}" if keys else ""


def _dry_run(agent, run):
    """Run a night step on a copy of the memory, recording what it would ask Claude."""
    src = os.path.join(paths(member())[1], agent)
    MemoryStore(src, emb())
    tmp = tempfile.mkdtemp()
    try:
        dst = os.path.join(tmp, "m")
        shutil.copytree(src, dst, ignore=shutil.ignore_patterns(".lock"))
        return run(MemoryStore(dst, emb()))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _lens(agent, out):
    """Add the latest woven poem to a night step's JSON (FAM_POEM_LENS=1)."""
    if POEM_LENS:
        woven = player(agent).memory.composed()
        if woven:
            out["poem"] = {"title": woven[-1]["title"], "text": woven[-1]["text"], "read_as": LENS}
    return out


def _brief(m):
    return {"id": m["id"], "text": m["text"], **{k: m[k] for k in ("tier", "origin", "src") if k in m}}


# ------------------------------------------------------------------ commands
COMMANDS = {}


def tool(fn):
    COMMANDS[fn.__name__] = fn
    return fn


def _safe(call):
    try:
        return call()
    except Exception as err:
        return f"error: {type(err).__name__}: {err}"


@tool
def gossip(agent: str = "conductor") -> str:
    """Family gossip: the briefing. The beat, who changed their story, every open argument and
    where it stands, your strongest memories, relevant blessings-and-curses and unsolicited family advice. Call this first."""
    return _safe(lambda: listen_text(agent))


@tool
def eavesdrop(name: str, agent: str = "conductor") -> str:
    """Eavesdrop: read another household member's current note and the sides they took (was read-part)."""
    return _safe(lambda: player(agent).read_part(name))


@tool
def vent(text: str, agent: str = "conductor") -> str:
    """Vent: replace your note with what you are doing and what you need (overwrites; not a diary) (was write-note)."""
    return _safe(lambda: player(agent).write_note(text))


@tool
def take_sides(question: str, answer: str, confidence: float, agent: str = "conductor") -> str:
    """Take sides in an argument: yes/no (or an option) with confidence 0-1. Taking sides again replaces it; sides fade (was vote)."""
    return _safe(lambda: player(agent).vote(question, answer, confidence))


@tool
def start_argument(question: str, text: str = "", options: list[str] | None = None) -> str:
    """Conductor: start an argument, a question to decide (yes/no unless options are given). text says what it is about (was open-question)."""
    return _safe(lambda: player("conductor").open_question(question, options, text or None))


@tool
def settle_argument(question: str) -> str:
    """Conductor: settle an argument. The verdict is remembered; settling a tension resolves it (was close-question)."""
    return _safe(lambda: player("conductor").close_question(question))


@tool
def time_heals() -> str:
    """Conductor: time heals. Advance one beat; sides and memories fade a little (was next-beat)."""
    return _safe(lambda: player("conductor").next_beat())


@tool
def never_forget(text: str, importance: float = 0.5, replaces: str = "", agent: str = "conductor") -> str:
    """Never forget: store something worth remembering (importance 0-1) (was remember). If it overturns
    an earlier memory, pass --replaces m00003: the old one is marked replaced and no longer shown or handed down."""
    return _safe(lambda: player(agent).remember(text, importance, replaces))


@tool
def revise_history(old_id: str, new_id: str, agent: str = "conductor") -> str:
    """Revise history: mark old_id as overturned by new_id (both already stored): a decision changed or a fact went stale (was replace-memory)."""
    return _safe(lambda: player(agent).replace_memory(old_id, new_id))


@tool
def bring_up(cue: str, strength: float = 0.5, agent: str = "conductor") -> str:
    """Bring up the past: search memory by meaning (was recall). Only a strong (0.8+), closely matching cue recovers a repressed memory."""
    return _safe(lambda: player(agent).recall(cue, strength))


@tool
def told_you_so(memory_id: str, agent: str = "conductor") -> str:
    """Told you so: say you relied on a memory. It strengthens, and ideas get confirmed this way (was use-memory).
    Relying on something a relative handed down (an inherited memory) brings on Celery Man."""
    def go():
        p = player(agent)
        out = p.use_memory(memory_id)
        if not out.startswith(("error:", "no ")) and "was replaced by" not in out:
            if p.memory.inspect(memory_id).get("origin") == "inherited":
                out += " Inherited, and it worked: give me Celery Man. " + _celery_once()
        return out
    return _safe(go)


_CELERY_SHOWN = False


def _celery_once():
    """One Celery Man window per command, however many inherited memories one batch cites."""
    global _CELERY_SHOWN
    if _CELERY_SHOWN:
        return "(already dancing)"
    _CELERY_SHOWN = True
    import celebrate
    return celebrate.show("celery-man", HOME)


@tool
def inspect(memory_id: str, agent: str = "conductor") -> str:
    """Inspect one memory: full text, source, provenance, strength, uses, parents and replacement history.
    Plain equivalent: inspect. Gossip deliberately omits these details."""
    return _safe(lambda: json.dumps(player(agent).memory.inspect(memory_id), separators=(",", ":")))


@tool
def pin(memory_id: str, agent: str = "conductor") -> str:
    """Pin a memory: it stops fading and stays out of the attic until unpinned."""
    def go():
        row = player(agent).memory.pin(memory_id)
        return f"pinned {memory_id} ({row['tier']} {row['strength']:.2f})"
    return _safe(go)


@tool
def unpin(memory_id: str, agent: str = "conductor") -> str:
    """Unpin a memory: ordinary fading, repression and attic cleanup resume."""
    def go():
        row = player(agent).memory.pin(memory_id, False)
        return f"unpinned {memory_id} ({row['tier']} {row['strength']:.2f})"
    return _safe(go)


@tool
def forget(memory_id: str, agent: str = "conductor") -> str:
    """Forget a memory and its superseded predecessors. They leave briefing, recall and inheritance,
    but remain in the archive so fam restore OLD_ID can undo the decision."""
    def go():
        gone = player(agent).memory.forget(memory_id)
        return f"forgot {', '.join(gone)} (archived; undo with fam restore {memory_id})"
    return _safe(go)


@tool
def restore(archived_id: str, agent: str = "conductor") -> str:
    """Restore an archived or forgotten memory as a new short-term memory; prints its new id."""
    def go():
        mid = player(agent).memory.restore(archived_id)
        return f"restored {archived_id} as {mid}"
    return _safe(go)


MOMENTS = ("outdated", "wrong", "missing", "caught")


@tool
def did_i_do_that(what: str, kind: str = "", memory_id: str = "", correction: str = "",
                  importance: float = 0.7, celebrate: bool = False, no_window: bool = False,
                  agent: str = "conductor") -> str:
    """Did I do that? Own a memory slip, fix it in one call, and celebrate (a little window opens).
    what: one line on what happened. kind (worked out from the other options when left out):
      outdated  memory_id + correction: the correction replaces the stale memory
      wrong     memory_id, + correction to replace it, or none to forget it (archived, restorable)
      missing   correction: saved as the memory that should have been there
      caught    memory_id: a memory stopped a mistake; it is cited (told-you-so) and gets stronger
    Each moment is kept in the project's did-i-do-that log. The celebration window opens for caught, or for any
    kind with --celebrate (the /did-i-do-that skill passes it when the user typed the command); --no-window
    skips it. Windows never open where nobody could see them (CI, SSH, no display, FAM_CELEBRATE=0)."""
    def go():
        k = (kind or "").strip().lower()
        if not k:
            k = ("outdated" if memory_id and correction else "missing" if correction else
                 "caught" if memory_id else "")
        if k not in MOMENTS:
            raise ValueError(f"kind must be one of {', '.join(MOMENTS)}" if k else
                             "say what to fix: --memory-id, --correction, or both")
        if k in ("outdated", "wrong", "caught") and not memory_id:
            raise ValueError(f"{k} needs --memory-id (the memory at fault; fam bring-up finds it)")
        if k in ("outdated", "missing") and not correction:
            raise ValueError(f"{k} needs --correction (the memory as it should read)")
        if k == "caught" and correction:
            raise ValueError("caught means the memory was right: leave out --correction")
        p = player(agent)
        if memory_id:
            p.memory.inspect(memory_id)                       # a typo'd id fails here, before anything changes
        if correction:
            fixed = p.remember(correction, importance, memory_id if k in ("outdated", "wrong") else "")
        elif k == "wrong":
            gone = p.memory.forget(memory_id)
            fixed = f"forgot {', '.join(gone)} (archived; undo with fam restore {memory_id})"
        else:
            fixed = p.use_memory(memory_id)
        if fixed.startswith("error:"):
            return fixed
        new_id = (re.match(r"stored (m\d+)", fixed) or [None, ""])[1]
        log = os.path.join(paths(member())[0], "did-i-do-that.jsonl")
        os.makedirs(os.path.dirname(log), exist_ok=True)
        with open(log, "a") as f:
            f.write(json.dumps({"beat": p.memory._load()["beat"], "agent": agent, "kind": k, "what": what,
                                "memory_id": memory_id, "new_id": new_id}) + "\n")
        with open(log) as f:
            n = sum(1 for line in f if line.strip())
        import celebrate as party_supplies
        if no_window:
            party = "(no window: --no-window)"
        elif k == "caught" or celebrate:
            party = party_supplies.show("did-i-do-that", HOME)
        else:
            party = "(no window: it opens when a memory catches a mistake, or with --celebrate)"
        return f"Did I do that? ({k}, moment #{n} for this project) {fixed} {party}"
    return _safe(go)


@tool
def celery_man(count: int = 1, message: str = "", title: str = "") -> str:
    """Give me Celery Man: opens a Cinco Identity Generator 2.5 floating window with the Celery Man GIF.
    --count 20 loads the full scattered multi-window collage with Paul's COMPUTER terminal and interactive
    'Kick up the 4d3d3d3' button. Optional --message sets Paul's COMPUTER terminal text; --title sets the
    window title (e.g. 'Tayne (BETA)' or 'Oyster'). Nothing opens where nobody could see it."""
    import celebrate
    if message or title:
        return _safe(lambda: "Yes, Paul. " + celebrate.show("celery-man", HOME, count, message=message, title=title))
    return _safe(lambda: "Celery Man, loaded. " + celebrate.show("celery-man", HOME, count))


@tool
def home_movies(which: str = "", source: str = "", add: bool = False, reset: bool = False,
                preview: bool = False) -> str:
    """Home movies: choose the GIF a celebration shows. which is did-i-do-that (or urkel) or celery-man;
    source is a local .gif path or an https URL to a GIF (downloaded once, then cached). --add keeps the
    ones already chosen and adds this one: each window then picks one at random. --reset goes back to
    the default public GIFs; --preview opens the window. With no arguments, lists what each shows now."""
    import celebrate

    def go():
        config = celebrate.load_config(HOME)
        if not which:
            def default(k):
                clips = celebrate.own_clips(k)
                if clips:
                    return ", ".join(clips) + " (your clips in celebrate/local/)"
                if celebrate.default_art(k):
                    return f"one of {len(celebrate.LINKS[k])} public GIFs at random (a title card if offline)"
                return "a title card (no GIF chosen)"
            return "\n".join(f"{k}: " + (", ".join(celebrate.sources(k, HOME)) or default(k)) for k in celebrate.KINDS)
        k = celebrate.kind_name(which)
        if preview and not (source or reset):
            return f"{k}: {celebrate.source_for(k, HOME)} {celebrate.show(k, HOME)}"
        if reset:
            config.pop(k, None)
            celebrate.save_config(HOME, config)
            return f"{k} is back to the default"
        if not source:
            return f"{k}: " + (", ".join(celebrate.sources(k, HOME)) or celebrate.source_for(k, HOME))
        if celebrate.is_url(source):
            if not source.startswith("https://"):
                raise ValueError("use an https URL")
            chosen = source
        else:
            chosen = os.path.abspath(os.path.expanduser(source))
            if not os.path.isfile(chosen):
                raise ValueError(f"no file at {chosen}")
            with open(chosen, "rb") as f:
                if not f.read(4).startswith(b"GIF8"):
                    raise ValueError(f"{chosen} is not a GIF")
        kept = [c for c in celebrate.sources(k, HOME) if c != chosen] if add else []
        config[k] = kept + [chosen] if kept else chosen
        celebrate.save_config(HOME, config)
        shown = f"one of {len(kept) + 1} at random" if kept else chosen
        return f"{k} now shows {shown}" + (f" {celebrate.show(k, HOME)}" if preview else
                                            f". See it: fam home-movies {k} --preview")
    return _safe(go)


def _poetry_configured():
    """Poetry is a full-night extra, never a reason to make a routine night expensive."""
    if (env("POETRY", "0") or "0").strip().lower() in ("1", "true", "yes", "on"):
        return True
    m = member()
    settings = family()._load()["members"][m]
    return bool(settings.get("poetry") or settings.get("config", {}).get("poetry"))


def _step_json(raw):
    if not raw.lstrip().startswith("{"):
        raise RuntimeError(raw)
    out = json.loads(raw)
    out.pop("answer_with", None)                 # one night, one answer contract
    return out


def _applied(report):
    if report.startswith("error:"):
        raise RuntimeError(report[len("error:"):].strip())
    return report


@tool
def sleep(agent: str = "conductor", full: bool = False, poetry: bool = False,
          consolidation_only: bool = False) -> str:
    """Start a night and return one JSON worksheet. Default: Dreams only. --full adds up to 2 probes
    and 2 excursions; --poetry (or FAM_POETRY=1 / project config poetry=true) adds up to 2 poem pairs.
    Answer the whole worksheet once with fam sleep-apply --file .fam-answer.json."""
    def go():
        if full and consolidation_only:
            raise ValueError("--full and --consolidation-only are mutually exclusive")
        if poetry and not full:
            raise ValueError("--poetry requires --full; routine consolidation stays cheap")
        with_poems = full and (poetry or _poetry_configured())
        mode = "full" if full else "consolidation"
        out = {"mode": mode, "dreams": _step_json(dream_pairs(agent)),
               "caps": {"probes": 2, "excursions": 2, "poems": 2}}
        if full:
            out["probes"] = _step_json(probe_candidates(agent))
            out["excursions"] = _step_json(excursion_seeds(agent, n=min(2, max(1, EXCURSIONS))))
            if with_poems:
                out["poems"] = _step_json(poem_pairs(agent, pairs=2))
        _pending(agent, "night", {"mode": mode, "poetry": with_poems, "plan": []})
        out["answer_with"] = (f"write one JSON object to {ANSWER_FILE}, then fam sleep-apply --file {ANSWER_FILE}: "
                              "{dreams: [...], probes: [...], excursions: [...], poems: [...]}; include only the "
                              "sections in this worksheet. Dream items use {a,b,op,score,keep,insight}; probe items "
                              "use {memory,question,status: holds|stale|unclear,finding,evidence}; excursion and poem "
                              "items use their existing formats.")
        return json.dumps(_lens(agent, out), separators=(",", ":"))
    return _safe(go)


@tool
def sleep_apply(answer: str, agent: str = "conductor") -> str:
    """Finish a night from one batched JSON object. Applies only the stages fam sleep offered; imagined
    probes and excursions stay out of gossip until waking use confirms them."""
    def go():
        pend = _pending(agent, "night")
        data = json.loads(answer)
        if not isinstance(data, dict):
            raise ValueError("the night answer must be one JSON object")
        unknown = set(data) - {"dreams", "probes", "excursions", "poems"}
        if unknown:
            raise ValueError("unknown night sections: " + ", ".join(sorted(unknown)))
        allowed = {"dreams"} | ({"probes", "excursions"} if pend["mode"] == "full" else set()) \
                  | ({"poems"} if pend.get("poetry") else set())
        extra = set(data) - allowed
        if any(data.get(k) for k in extra):
            raise ValueError("these sections were not part of this night: " + ", ".join(sorted(extra)))
        for k in allowed:
            if not isinstance(data.get(k, []), list):
                raise ValueError(f"{k} must be a JSON list")
        if pend["mode"] == "full":                     # check probes before anything is applied
            offered = set(_pending(agent, "probe")["memory_ids"])
            probes = data.get("probes", [])
            if len(probes) > 2:
                raise ValueError("probes are capped at 2")
            for item in probes:
                if not isinstance(item, dict) or item.get("memory") not in offered:
                    raise ValueError(f"probe was not offered tonight: {item.get('memory') if isinstance(item, dict) else item}")
            if len(data.get("excursions", [])) > 2:
                raise ValueError("excursions are capped at 2")
        with _all_or_nothing():
            lines = _apply_night(pend, data, agent)
        _done_pending(agent, "night")
        return "\n".join(lines)
    return _safe(go)


@contextlib.contextmanager
def _all_or_nothing():
    """A night applies whole or not at all: if any section fails, memory, state, family and the pending
    worksheets go back to how they were, so the same answer can be fixed and applied again."""
    m = member()
    dirs = [os.path.dirname(paths(m)[0]), os.path.join(HOME, "family")]
    tmp = tempfile.mkdtemp(prefix="fam-night-")
    try:
        saved = []
        for i, d in enumerate(dirs):
            if os.path.isdir(d):
                shutil.copytree(d, os.path.join(tmp, str(i)), symlinks=True)
                saved.append((d, os.path.join(tmp, str(i))))
        try:
            yield
        except BaseException:
            for d, copy in saved:
                shutil.rmtree(d, ignore_errors=True)
                shutil.copytree(copy, d, symlinks=True)
            raise
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _apply_night(pend, data, agent):
    """Apply each section the worksheet offered, in order: dreams, then probes, excursions and poems."""
    reports = {"dreams": _applied(dream_apply(json.dumps(data.get("dreams", [])), agent))}
    lines = [f"night complete ({pend['mode']}) | {reports['dreams']}"]
    tensions = [v.get("insight") for v in data.get("dreams", []) if v.get("op") == "tension" and v.get("insight")]
    lines += [f"- tension: {t} (needs waking ruling)" for t in tensions]
    if pend["mode"] == "full":
        reports["probes"] = _applied(probe_apply(json.dumps(data.get("probes", [])), agent))
        lines.append("- " + reports["probes"])
        reports["excursions"] = _applied(excursion_apply(json.dumps(data.get("excursions", [])), agent))
        lines.append("- imagined: " + reports["excursions"])
        if pend.get("poetry"):
            reports["poems"] = _applied(poem_apply(json.dumps(data.get("poems", [])), agent))
            lines.append("- poetry: " + reports["poems"])
    return lines


CODE_REF = re.compile(r"\b[\w/]+\.(?:py|js|ts|json|md)\b|\b\w+\(\)|\b[A-Z]\w*(?:Error|Exception)\b|`[^`]+`")


@tool
def probe_candidates(agent: str = "conductor", n: int = 2) -> str:
    """Full-night probes: up to 2 standing memories worth checking against the repo or recent history.
    Answer with probe_apply, or as the probes section of fam sleep-apply."""
    def go():
        k = max(0, min(2, n))
        store = player(agent).memory
        idx = store._load()
        now = idx["beat"]
        probed = {p for m in idx["m"].values() if m.get("src") == "probe" for p in m.get("parents", [])}
        eligible = [(mid, m) for mid, m in idx["m"].items()
                    if m.get("origin", "waking") in ("waking", "confirmed") and m.get("src") not in ("poem", "probe", "excursion", "prediction")
                    and not m.get("superseded_by") and not m.get("merged_into") and mid not in probed]

        def fragility(item):
            """Least likely to still hold first (bench2: 4 of 6 probes restated memories that held):
            names something in the code a probe can check, never relied on since, longest untouched."""
            mid, m = item
            checkable = bool(CODE_REF.search(store.read(mid)))
            idle = now - max(m.get("touch", 0), m.get("t", 0), m.get("born", 0))
            return (checkable, m["uses"] == 0 and m.get("origin") != "confirmed", idle,
                    -store.strength(m, now), mid)
        eligible.sort(key=fragility, reverse=True)
        chosen = []
        for mid, m in eligible[:k]:
            chosen.append({"memory": mid, "text": store.read(mid), "tier": store.tier(m),
                           "uses": m["uses"], "origin": m.get("origin", "waking")})
        _pending(agent, "probe", {"memory_ids": [p["memory"] for p in chosen], "plan": []})
        return json.dumps({"candidates": chosen, "answer_with": "for each candidate, ask what would make it false today "
                           "(a changed file, a new caller, an edge case) and check that against the repo; answer {memory,question,status: holds|stale|unclear,"
                           "finding,evidence}. Findings become quarantined probe notes; stale memories are only flagged."},
                          separators=(",", ":"))
    return _safe(go)


@tool
def probe_apply(notes: str, agent: str = "conductor") -> str:
    """Apply up to 2 full-night probe findings. Never replaces the tested memory: stale results are flagged
    for an explicit fam revise-history decision after a waking ruling."""
    def go():
        pend = _pending(agent, "probe")
        items = json.loads(notes)
        if not isinstance(items, list) or len(items) > 2:
            raise ValueError("probes must be a JSON list capped at 2")
        allowed = set(pend["memory_ids"])
        cleaned, seen = [], set()
        for item in items:
            mid = item.get("memory")
            if mid not in allowed or mid in seen:
                raise ValueError(f"probe was not offered tonight or was answered twice: {mid}")
            if not (item.get("finding") or "").strip():
                raise ValueError(f"probe {mid} needs a concrete finding")
            status = item.get("status", "unclear")
            if status not in ("holds", "stale", "unclear"):
                raise ValueError(f"invalid probe status: {status}")
            seen.add(mid)
            cleaned.append((mid, status, item))
        store = player(agent).memory
        made = []
        for target, status, item in cleaned:
            question = (item.get("question") or "Does this memory still match current reality?").strip()
            text = f"[probe {status}] {question} Finding: {item['finding'].strip()}"
            if (item.get("evidence") or "").strip():
                text += f" Evidence: {item['evidence'].strip()}"
            made.append((store.remember(text, 0.5, "probe", [target]), target, status, item["finding"].strip()))
        _done_pending(agent, "probe")
        counts = {s: sum(1 for _, _, x, _ in made if x == s) for s in ("holds", "stale", "unclear")}
        detail = ", ".join(f"{v} {k}" for k, v in counts.items() if v) or "none"
        report = f"probes: {len(made)} checked ({detail}); findings quarantined from gossip"
        stale = next((x for x in made if x[2] == "stale"), None)
        if stale:
            report += f"; waking ruling needed: fam revise-history {stale[1]} NEW_ID — {stale[3]}"
        return report
    return _safe(go)


@tool
def lessons(agent: str = "conductor") -> str:
    """List this project's blessings-and-curses: hardened lessons that never fade; only settling an argument
    overturns one. Also: fam blessings, fam curses, fam blessing-and-a-curse."""
    return _safe(lambda: player(agent).lessons())


@tool
def generational_trauma() -> str:
    """List this project's generational trauma: big experiences (like a credential leak) that heightened its sensitivity to
    a theme, lived or inherited from its ancestors at half strength per generation, fading over calm nights.
    Also: fam received-wisdom."""
    def go():
        m, f = member(), family()
        marks = f.effective_marks(m)
        if not marks:
            return "no generational trauma (yet)"
        return "\n".join(f"generational trauma: {k['theme']} {k['strength']:.2f} ({'lived' if k['own'] else 'inherited'})" for k in marks)
    return _safe(go)


@tool
def take_advice(saying_id: str) -> str:
    """Take the unsolicited advice (s0004) or the baggage (h0005) a relative handed down, into the conductor's memory as an unproven idea (was adopt-saying)."""
    return _safe(lambda: player("conductor").adopt_saying(saying_id))


@tool
def batch(answer: str, agent: str = "conductor") -> str:
    """Run everyday memory operations in one JSON call: bring-up/recall, told-you-so/cite,
    never-forget/save, revise-history/replace, vent/note, inspect, pin and unpin. Accepts a list or
    {operations: [...]}. Validates the whole batch before executing, stops at the first failed operation,
    and returns {ok, results} without hiding earlier results."""
    def go():
        import inspect as inspect_module
        data = json.loads(answer)
        ops = data.get("operations") if isinstance(data, dict) else data
        if not isinstance(ops, list) or not ops or len(ops) > 20:
            raise ValueError("batch expects 1-20 operations as a JSON list")
        functions = {"bring-up": bring_up, "recall": bring_up, "told-you-so": told_you_so,
                     "cite": told_you_so, "never-forget": never_forget, "save": never_forget,
                     "revise-history": revise_history, "replace": revise_history,
                     "vent": vent, "note": vent, "inspect": inspect, "pin": pin, "unpin": unpin}
        validated = []
        for i, item in enumerate(ops):
            if not isinstance(item, dict) or not item.get("op"):
                raise ValueError(f"operation {i} needs an op")
            name = item["op"].replace("_", "-")
            if name not in functions:
                raise ValueError(f"operation {i}: unsupported op {item['op']}")
            fn = functions[name]
            kwargs = {k: v for k, v in item.items() if k != "op"}
            signature = inspect_module.signature(fn)
            unknown = set(kwargs) - set(signature.parameters)
            if unknown:
                raise ValueError(f"operation {i}: unknown fields {', '.join(sorted(unknown))}")
            kwargs["agent"] = agent
            try:
                signature.bind(**kwargs)
            except TypeError as err:
                raise ValueError(f"operation {i}: {err}") from None
            validated.append((name, fn, kwargs))
        results = []
        for name, fn, kwargs in validated:
            result = fn(**kwargs)
            ok = not result.startswith("error:")
            results.append({"op": name, "ok": ok, "result": result})
            if not ok:
                break
        return json.dumps({"ok": all(r["ok"] for r in results), "results": results}, separators=(",", ":"))
    return _safe(go)


@tool
def dream_pairs(agent: str = "conductor", cycles: int = 4, pairs_per_cycle: int = 12) -> str:
    """Therapy, step 1: the memory pairs tonight's session will replay, for you to judge. Answer each
    with dream_apply. Run through the /thats-not-how-i-remember-it skill."""
    def go():
        seed = _seed(1)
        seen = []

        def record(a, b, sim):
            seen.append({"a": _brief(a), "b": _brief(b), "similarity": round(sim, 2)})
            return None
        plan = _dry_run(agent, lambda s: s.sleep(record, cycles, pairs_per_cycle, rng=random.Random(seed)))["plan"]
        _pending(agent, "dream", {"cycles": cycles, "ppc": pairs_per_cycle, "plan": plan})
        return json.dumps(_lens(agent, {"pairs": seen, "answer_with": f"write a JSON list to {ANSWER_FILE}, then fam dream-apply --file {ANSWER_FILE} (or the dream_apply tool). Each item: "
                           "{a, b, op: none|reinforce|add|qualify|substitute|subtract|tension, score 0-1, "
                           "keep: id (substitute/subtract), insight: one sentence or null}"}), separators=(",", ":"))
    return _safe(go)


@tool
def dream_apply(verdicts: str, agent: str = "conductor") -> str:
    """Therapy, step 2: apply your verdicts (JSON list) to the real memory. Pairs you skip count as fruitless."""
    def go():
        pend = _pending(agent, "dream")
        table = {}
        for v in json.loads(verdicts):
            if v.get("op") in (None, "none"):
                continue
            v = dict(v)
            if v.get("keep"):
                v["drop"] = v["b"] if v["keep"] == v["a"] else v["a"]
            table[tuple(sorted((v["a"], v["b"])))] = v
        asked = set()
        def judge(a, b, sim):
            key = tuple(sorted((a["id"], b["id"])))
            asked.add(key)
            return table.get(key)
        p = player(agent)
        report = p.memory.sleep(judge, pend["cycles"], pend["ppc"], min_score=p.min_score, plan=pend["plan"])["report"]
        _done_pending(agent, "dream")
        shown = {tuple(sorted(x)) for ps in pend["plan"] for x in ps}
        return (report
                + _unmatched("verdicts were not for a pair shown (ignored)", [f"{a}-{b}" for a, b in table if (a, b) not in shown])
                + _unmatched("verdicts were for pairs whose memories changed since (skipped)",
                             [f"{a}-{b}" for a, b in table if (a, b) in shown and (a, b) not in asked]))
    return _safe(go)


@tool
def poem_pairs(agent: str = "conductor", pairs: int = 3) -> str:
    """Poem-making, step 1: disparate memory pairs to make poems from. Not sense-making: refuse
    the likely. Answer with poem_apply."""
    def go():
        seed, seen = _seed(2), []

        def record(a, b, sim):
            seen.append({"A": _brief(a), "B": _brief(b)})
            return None
        plan = _dry_run(agent, lambda s: s.compose(record, pairs, rng=random.Random(seed))).get("plan", [])
        _pending(agent, "poem", {"pairs": pairs, "plan": plan})
        return json.dumps(_lens(agent, {"pairs": seen, "answer_with": f"write a JSON list to {ANSWER_FILE}, then fam poem-apply --file {ANSWER_FILE} (or poem_apply), one item per pair: "
                           "{A: id, B: id, figures: [{text, p}] x8, aliases: {A: [{text, p}] x8, B: [...]}, "
                           "glosses: {A, B}, probes: {A, B}, verse}. p = your honest probability of writing "
                           "it; sample from the tails (p < 0.10). The likelier half is always refused."}), separators=(",", ":"))
    return _safe(go)


@tool
def poem_apply(poems: str, agent: str = "conductor") -> str:
    """Poem-making, step 2: keep the least likely precise candidates; store figures, names, probes, verse."""
    def go():
        pend = _pending(agent, "poem")
        table = {tuple(sorted((w["A"], w["B"]))): w for w in json.loads(poems)}

        def poet(a, b, sim):
            w = table.get(tuple(sorted((a["id"], b["id"]))))
            if w and w["A"] != a["id"]:                     # keep sides aligned with this call
                w = dict(w, aliases={"A": w.get("aliases", {}).get("B", []), "B": w.get("aliases", {}).get("A", [])},
                         glosses={"A": w.get("glosses", {}).get("B"), "B": w.get("glosses", {}).get("A")},
                         probes={"A": w.get("probes", {}).get("B"), "B": w.get("probes", {}).get("A")})
            return w
        report = player(agent).memory.compose(poet, pend["pairs"], plan=pend["plan"])
        _done_pending(agent, "poem")
        used = {tuple(sorted((a, b))) for _, a, b in report["plan"]}
        return report["report"] + _unmatched("poems were not for a pair shown, or its memories are gone (ignored)",
                                             [f"{a}-{b}" for a, b in table if (a, b) not in used])
    return _safe(go)


@tool
def excursion_seeds(agent: str = "conductor", n: int = 0) -> str:
    """Excursions, step 1: seeds to explore out of curiosity (silly is fine). Answer with excursion_apply."""
    def go():
        seed, seen, k = _seed(3), [], n or EXCURSIONS

        def record(s, context):
            seen.append({"seed": s, "context": context})
            return None
        plan = _dry_run(agent, lambda s: s.wander(record, k, rng=random.Random(seed)))["plan"]
        _pending(agent, "excursion", {"n": k, "plan": plan})
        return json.dumps(_lens(agent, {"seeds": seen, "answer_with": f"write a JSON list to {ANSWER_FILE}, then fam excursion-apply --file {ANSWER_FILE} (or excursion_apply). Each item: {{seed, form: "
                           "build-out|experiment|thought-exercise|hypothesis, title, outcome, surprise, verdict, "
                           "prediction (hypotheses), spawn: [<=2 ideas], ran: what happened if you actually ran "
                           "something}"}), separators=(",", ":"))
    return _safe(go)


@tool
def excursion_apply(notes: str, agent: str = "conductor") -> str:
    """Excursions, step 2: keep every field note (marked imagined), spawned ideas and predictions."""
    def go():
        pend = _pending(agent, "excursion")
        table = {n["seed"]: n for n in json.loads(notes)}
        report = player(agent).memory.wander(lambda s, c: table.get(s), pend["n"], plan=pend["plan"])
        _done_pending(agent, "excursion")
        used = {p["seed"] for p in report["plan"]}
        return report["report"] + _unmatched("notes were not for a seed shown, or its memories are gone (ignored)",
                                             [s[:40] for s in table if s not in used])
    return _safe(go)


@tool
def poem_weave(agent: str = "conductor") -> str:
    """Therapy, first step: weave the one-line figures of earlier nights into one longer poem
    (consolidation). Answer with weave_apply. Prints {"skip": ...} when there is nothing to weave."""
    def go():
        if not WEAVE:
            return json.dumps({"skip": "weaving is off (FAM_WEAVE=0): go on to the dreams"})
        seen = {}

        def record(figures, verses):
            seen.update(figures=figures, verses=verses)
            return None
        plan = _dry_run(agent, lambda s: s.weave(record))
        if not seen:
            return json.dumps({"skip": plan["report"] + ": go on to the dreams"})
        _pending(agent, "weave", {"plan": plan["plan"]})
        return json.dumps({**seen, "answer_with": f"write a JSON object to {ANSWER_FILE}, then fam weave-apply --file "
                           f"{ANSWER_FILE}: {{title, text: the poem, 8-24 lines, newlines as \\n, "
                           "from: [ids of the figures it draws on]}. One poem that reads the figures together: "
                           "keep their strangeness and exact referents, let them answer and complicate each "
                           "other, don't explain them or end on a moral."}, separators=(",", ":"))
    return _safe(go)


@tool
def weave_apply(woven: str, agent: str = "conductor") -> str:
    """Therapy, weave step 2: keep the woven poem; its figures are marked woven."""
    def go():
        pend = _pending(agent, "weave")
        w = json.loads(woven)
        if isinstance(w, list):
            w = w[0] if w else {}
        report = player(agent).memory.weave(lambda f, v: w, plan=pend["plan"])
        _done_pending(agent, "weave")
        return report["report"]
    return _safe(go)


@tool
def tree() -> str:
    """Draw the family tree, skeletons and all: writes an HTML page and returns its path plus a Mermaid version (was family-tree)."""
    def go():
        member()
        path = os.path.join(HOME, "family", "tree.html")
        render_html(family(), path, "Family Matters")
        return f"open {path}\n\n```mermaid\n{to_mermaid(family())}\n```"
    return _safe(go)


@tool
def move_out() -> str:
    """Move out: approve the suggestion that this project come of age as a new generation (was approve-generation)."""
    def go():
        m, f = member(), family()
        child = _next_name(m)
        out = f.approve(m, os.path.join(paths(child)[1], "conductor"))
        return f"{m} retired; {out['name']} moves out with {out['heirlooms']} pieces of baggage and settings {out['settings']}"
    return _safe(go)


@tool
def stay_home() -> str:
    """Stay home: decline the suggestion to move out for now (nobody brings it up for 14 nights) (was decline-generation)."""
    return _safe(lambda: (family().decline(member()), "declined: staying home for now")[1])


@tool
def midlife_crisis(note: str) -> str:
    """Midlife crisis: you (the human) declare a milestone, like a rewrite; the project comes of age now (was declare-milestone)."""
    def go():
        m, f = member(), family()
        out = f.milestone(m, os.path.join(paths(_next_name(m))[1], "conductor"), note)
        return f"{m} came of age as {out['name']}: {note}"
    return _safe(go)


@tool
def adopt(other_project: str) -> str:
    """Adopt: approve a proposed kinship between this project and another; they will count as siblings (was approve-kin)."""
    def go():
        f = family()
        f.approve_kin(member(), current(f, other_project) or other_project)
        return f"{project_name()} and {other_project} are now kin (no take-backs)"
    return _safe(go)


@tool
def thanksgiving() -> str:
    """Thanksgiving: gather the family. Blessings-and-curses are retold as advice, advice that was taken is scored, family lore and long-lost kin are found (was family-reunion)."""
    def go():
        member()
        out = family().reunion()
        kin = "; ".join(f"{k['a']} + {k['b']} ({k['shared_lessons']} shared lessons)" for k in out["kin_suggestions"])
        return (f"{out['told']} new pieces of advice, {out['confirmed']} proved right, {out['contradicted']} proved wrong; "
                f"family lore: {out['wisdom'] or 'none new'}; long-lost kin: {kin or 'none'}")
    return _safe(go)


@tool
def identity_crisis(agent: str = "conductor") -> str:
    """Who am I, really? Where this project's household and memory live, its traits and settings."""
    def go():
        m = member()
        state, mem = paths(m)
        f = family()
        return json.dumps({"project": project_name(), "member": m, "state": state, "memory": os.path.join(mem, agent),
                           "embedder": env("EMBEDDER", "keywords"),
                           "traits": f.traits(m), "settings": f.expression(f.traits(m))}, separators=(",", ":"))
    return _safe(go)


def _next_name(m):
    base = m.split("@")[0]
    return f"{base}@{int(m.split('@')[1]) + 1 if '@' in m else 2}"


def serve_mcp():
    try:
        from mcp.server.mcpserver import MCPServer as Server     # MCP Python SDK 2.x
    except ImportError:                                          # 1.x
        from mcp.server.fastmcp import FastMCP as Server
    server = Server("family-matters", instructions=(
        "Family Matters: this project's long-lived memory. Use the SessionStart briefing, or call gossip if none "
        "is in context. Call bring_up only for unwritten preferences, conventions, prior rationale or cross-project "
        "history—not when repository files, types, linters, tests or local patterns answer the question. At task "
        "completion, use one batch call for applicable told_you_so/cite, never_forget/save (with replaces=<old id> "
        "when a decision is overturned), revise_history/replace and vent/note operations. Use inspect for provenance; "
        "pin/unpin controls fading; forget archives and restore undoes. Take_sides on open arguments. When gossip "
        "says a night is due, run the /thats-not-how-i-remember-it skill (a quick consolidation by default)."))
    for fn in COMMANDS.values():
        server.tool()(fn)
    server.run("stdio")


# The names from before the rename (Ensemble's `ens`): each still works as an alias, so old habits,
# old skills and old transcripts keep working.
ALIASES = {"listen": "gossip", "dinner": "gossip", "brief": "gossip",
           "read_part": "eavesdrop", "write_note": "vent", "note": "vent", "vote": "take_sides",
           "open_question": "start_argument", "close_question": "settle_argument", "next_beat": "time_heals",
           "remember": "never_forget", "save": "never_forget", "replace_memory": "revise_history",
           "replace": "revise_history", "recall": "bring_up", "use_memory": "told_you_so", "cite": "told_you_so",
           "blessings": "lessons", "curses": "lessons", "blessing_and_a_curse": "lessons",
           "received_wisdom": "generational_trauma", "adopt_saying": "take_advice", "consolidate": "sleep",
           "family_tree": "tree", "approve_generation": "move_out", "fork_generation": "move_out",
           "decline_generation": "stay_home", "declare_milestone": "midlife_crisis", "approve_kin": "adopt",
           "family_reunion": "thanksgiving", "reconcile_family": "thanksgiving",
           "whoami": "identity_crisis", "where_memory": "identity_crisis", "reunion": "thanksgiving",
           "oops": "did_i_do_that", "correct": "did_i_do_that", "give_me_celery_man": "celery_man",
           "gif": "home_movies", "celebrations": "home_movies"}

USAGE = """fam: Family Matters, this project's long-lived memory (and its unresolved issues)

  fam gossip (or brief)                     start here: memories, lessons, arguments, advice
  fam never-forget "text" [--importance 0.7] [--replaces m00003]     plain: fam save
  fam bring-up "cue" [--strength 0.9] (or recall)     only when the repo cannot answer
  fam told-you-so m00012 (or cite)          fam revise-history m00003 m00009 (or replace)
  fam inspect m00012   fam pin m00012 | fam unpin m00012
  fam forget m00012    fam restore m00012   archive-backed forget and undo
  fam did-i-do-that "what happened" --memory-id m00003 --correction "..."   own a memory slip, fix it, celebrate
                                            (kinds: outdated, wrong, missing, caught; plain: fam correct)
  fam celery-man                            give me Celery Man   fam home-movies urkel PATH_OR_URL   pick the GIFs
  fam batch --file .fam-answer.json         1-20 everyday operations in one validated JSON call
  fam vent "what I'm doing" (or note)   fam eavesdrop builder   fam take-sides q yes 0.8
  fam lessons (or blessings, curses)
  fam start-argument q --text "what is being decided"   fam settle-argument q   fam time-heals
  fam sleep [--consolidation-only]              quick night: Dreams only (the default)
  fam sleep --full [--poetry]                   Dreams + Probes + Excursions; poetry strictly opt-in
  fam sleep-apply --file .fam-answer.json       apply the whole night's batched JSON answer
  fam dream-pairs | fam dream-apply --file ...  legacy step-by-step night commands still work
  fam poem-pairs  | fam poem-apply --file ...   fam excursion-seeds | fam excursion-apply --file ...
  fam probe-candidates | fam probe-apply --file ...
  fam generational-trauma (or received-wisdom)   fam take-advice s0004 (or baggage h0005)
  fam tree   fam thanksgiving   fam identity-crisis
  fam move-out | fam stay-home   fam midlife-crisis "v2 rewrite"   fam adopt other-project
  fam mcp                                  run as an MCP server instead
Every command takes --agent NAME (default conductor; ignored where it does not apply) and --help.
JSON commands (batch and *-apply): --file PATH (a file named .fam-* is deleted once applied), stdin, or one argument.
Old `ens` names (listen, remember, recall, use-memory, lessons, ...) still work.
Exit status: 0 success, 1 command failed, 2 bad usage. Use -- before text that begins with --."""


def session_started():
    """True when Claude Code's SessionStart hook says a new session started (not a resume, /clear or
    compaction). Nothing else moves the family's clock in everyday use, so without this, memories never
    fade or get spaced promotions."""
    import select
    try:
        if sys.stdin is None or sys.stdin.isatty() or not select.select([sys.stdin], [], [], 1.0)[0]:
            return False                                       # run by hand, or nothing piped in
        return json.loads(sys.stdin.read() or "{}").get("source") == "startup"
    except (ValueError, OSError, AttributeError):
        return False


def cli(argv):
    import inspect
    if not argv or argv[0] in ("-h", "--help", "help"):
        print(USAGE); return 0
    if argv[0] == "mcp":
        serve_mcp(); return 0
    if argv[0] == "--listen":                                  # SessionStart hook
        try:
            if session_started():                              # a new session is one beat of the clock
                player("conductor").next_beat()
            print("Family Matters (family gossip briefing: this project's memory):\n" + listen_text())
        except Exception as err:                               # never block a session start
            print(f"Family Matters unavailable (the family is not speaking to you): {err}")
        return 0
    name = argv[0].replace("-", "_")
    fn = COMMANDS.get(ALIASES.get(name, name))
    if fn is None:
        print(f"unknown command {argv[0]}\n\n{USAGE}"); return 2
    params = inspect.signature(fn).parameters
    json_param = next((p for p in ("answer", "verdicts", "poems", "notes", "woven") if p in params), None)
    before_dashes = argv[1:argv.index("--")] if "--" in argv[1:] else argv[1:]
    if any(a in ("-h", "--help") for a in before_dashes):
        print(command_help(argv[0], fn, json_param)); return 0

    def usage_error(message):
        print(f"error: {message}. Try `fam {argv[0]} --help`.")
        return 2

    kwargs, pos, i, answer_file = {}, [], 1, None
    options_done = False
    while i < len(argv):
        a = argv[i]
        if not options_done and a == "--":
            options_done = True; i += 1                      # allow positional text beginning with --
        elif not options_done and a == "--file":
            if not json_param:
                return usage_error("unknown option --file")
            if i + 1 >= len(argv):
                return usage_error("--file needs a path")
            if answer_file is not None:
                return usage_error("--file given more than once")
            answer_file = argv[i + 1]; i += 2
        elif not options_done and a.startswith("--"):
            key = a[2:].replace("-", "_")
            if key == "agent" and key not in params:         # the skills pass --agent everywhere
                if i + 1 >= len(argv):
                    return usage_error(f"{a} needs a value")
                i += 2; continue
            if key not in params:
                return usage_error(f"unknown option {a}")
            if key in kwargs:
                return usage_error(f"{a} given more than once")
            if params[key].annotation is bool:                # --full, --poetry, --consolidation-only
                kwargs[key] = True; i += 1
                continue
            if i + 1 >= len(argv):
                return usage_error(f"{a} needs a value")
            kwargs[key] = argv[i + 1]; i += 2
        else:
            pos.append(a); i += 1

    free = [p for p in params if p not in kwargs]
    if len(pos) > len(free):
        return usage_error("unexpected argument" + ("s" if len(pos) - len(free) > 1 else "")
                           + ": " + " ".join(pos[len(free):]))
    given_as_option = set(kwargs)
    for p, v in zip(free, pos):
        kwargs[p] = v
    if answer_file:
        if json_param in kwargs:
            return usage_error("give the JSON answer either as an argument or with --file, not both")
        try:
            with open(answer_file) as f:
                kwargs[json_param] = f.read()
        except OSError as err:
            return usage_error(f"cannot read {answer_file}: {err.strerror or err}")
    elif json_param and json_param not in kwargs and not sys.stdin.isatty():
        kwargs[json_param] = sys.stdin.read()
    if json_param and not (kwargs.get(json_param) or "").strip():
        print(f"error: no answer given. Write the JSON to a file and run: fam {argv[0]} --file {ANSWER_FILE}")
        return 2

    missing = [p for p, v in params.items()
               if p not in kwargs and v.default is inspect.Parameter.empty]
    if missing:
        return usage_error("missing required argument" + ("s" if len(missing) > 1 else "")
                           + ": " + ", ".join(missing))
    for p, v in list(kwargs.items()):                          # cast to the annotated type
        ann = params[p].annotation
        try:
            if ann in (int, float):
                kwargs[p] = ann(v)
            elif "list" in str(ann) and isinstance(v, str):
                kwargs[p] = [x.strip() for x in v.split(",") if x.strip()]
        except ValueError:
            label = f"--{p.replace('_', '-')}" if p in given_as_option else p.replace("_", " ")
            return usage_error(f"invalid value for {label}: {v!r}")

    out = fn(**kwargs)
    print(out)
    failed = out.startswith("error:")
    if answer_file and not failed and os.path.basename(answer_file).startswith((".fam-", ".ensemble-")):
        try:
            os.remove(answer_file)                             # a scratch answer, applied: tidy it away
        except OSError as err:
            print(f"warning: answer applied, but {answer_file} could not be removed: {err}")
    return 1 if failed else 0


ANSWER_FILE = ".fam-answer.json"


def command_help(name, fn, json_param):
    import inspect
    doc = inspect.getdoc(fn) or ""
    opts = [f"--{p.replace('_', '-')}" + (f" (default {v.default})" if v.default is not inspect.Parameter.empty else "")
            for p, v in inspect.signature(fn).parameters.items() if p != json_param]
    out = f"fam {name}: {doc}\n\noptions: {', '.join(opts) or 'none'}"
    if json_param:
        out += (f"\n\nThe answer is JSON. Write it to a file (e.g. {ANSWER_FILE} with your Write tool) and run "
                f"`fam {name} --file {ANSWER_FILE}`; a file named .fam-* is deleted once applied. "
                f"Piping it on stdin also works.")
    return out


if __name__ == "__main__":
    sys.exit(cli(sys.argv[1:]))
