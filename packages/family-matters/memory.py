"""Tiered memory for agents: short, intermediate, long and dormant.

    <root>/index.json         metadata for every memory (strength, floor, tier, keywords)
    <root>/memories/<id>.md   the memory text
    <root>/summary.md         the strongest active memories: what agents read each turn

Every memory has a strength. It fades each beat at its tier's rate, down to a
permanent floor. Using a memory (or recalling it) adds strength and raises the
floor a little: a permanent buff, smaller each time and capped.

  short-term      fades fast       (x0.80 per beat)
  intermediate    fades slowly     (x0.95)  after 2 uses spaced >= 3 beats apart
  long-term       barely fades     (x0.99)  after 5 spaced uses
  dormant         strength fell below 0.05: out of the summary, no longer fades,
                  costs nothing to read. Comes back only when a cue matches it
                  closely AND is strong (similarity x cue strength >= 0.5).

Fade is computed when strength is read; nothing is rewritten each beat.
Massed repetition (many uses in one beat) does not promote: spacing does.
A floor above the dormant line (about 7 uses) means a memory can never go dormant.

Above long-term sit LESSONS: hardened, unfading, changed only by a vote. Below everything
is the ARCHIVE. Sleep (consolidation + association cycles), daydreams and poem-making are
further down in this file; see README for the full design.
"""
import fcntl
import gzip
import itertools
import json
import math
import os
import random
import re
from contextlib import contextmanager

import numpy as np

GAMMA = {0: 0.80, 1: 0.95, 2: 0.99}
TIER = {0: "short", 1: "intermediate", 2: "long"}
PROMOTE_AT = {1: 2, 2: 5}         # spaced uses needed to reach consolidation level
SPACING = 2                        # beats between uses for a use to count as spaced (a beat is a session)
DORMANT = 0.05
BUFF0, FLOOR_CAP = 0.02, 0.15      # n-th buff adds BUFF0 / n, floor never exceeds the cap
S_MAX = 1.0
REVIVE = 0.5                       # similarity x cue strength needed to wake a dormant memory
REVIVED_AT = 0.6
RECALL_MIN = 0.3                   # similarity needed for an active memory to count as recalled
CUE_MIN = 0.2                      # keywords only: weaker matches are shown to the agent but not buffed
PREFIX = 5                         # keywords only: words sharing this many first letters match in recall
NEAR_MIN = 0.4                     # keyword overlap at which `remember` asks whether a memory was overturned
IDEA_RANK = 0.7                    # in recall, an unconfirmed idea ranks as if this much less similar
SUMMARY_K = 12
SUMMARY_IDEAS = 2                  # unconfirmed dream ideas shown in the summary, after waking memories
SLOW_CAP = 3.0                     # dream buffs: decay exponent divided by (1 + slow), slow <= cap
FRUITLESS_K = 5                    # dream exposures with no connection before a dormant memory may go
MIN_AGE = 50                       # ...and beats untouched, times (1 + uses + 2 x revivals)
SLEEP_PRESSURE = 30                # new waking memories that make sleep due
INSIGHT_OPS = ("add", "qualify", "tension")   # verdicts whose insight is stored as a new memory
DREAM_SOURCES = ("dream", "qualify", "tension", "poem", "probe", "excursion", "prediction")
IMAGINED = ("poem", "probe", "excursion", "prediction")   # language and play: never referents, never facts
WOVEN_KEEP = 6                     # composed (woven) poems kept
PRECISION_MARGIN = 0.02            # an alias must be this much closer to its memory than to any other
LESSON_USES, LESSON_NIGHTS, LESSON_CAP = 4, 2, 40   # what it takes to harden into a lesson; most lessons kept
# (8 uses over 3 nights in long-term was reachable in 600-beat simulations, never in a project with a
# few sessions a week: in a 30-session run with real Claude sessions no memory got past 2 uses.)
CONFIRM_USES = 2                   # waking uses that confirm a dream-made idea as a real memory
BACKSTOP = 4                       # dormant and untouched for BACKSTOP x grace: archived even without exposures
SCREEN = 0.8                       # dormant memory with no partner above SCREEN x recall_min: fruitless, no judge call
SCREEN_BATCH = 200                 # dormant memories screened per association pass

STOP = set("the a an and or but of to in on for with at by from is are was were be been this that "
           "these those it its as we our you your they their he she i not no yes when what where which "
           "who why how does did do has have had will would can could should there here then than "
           "about into over under after before again also just only very each every".split())


def keywords(text):
    words = re.findall(r"[a-z0-9]+", text.lower())
    out = set()
    for w in words:
        if len(w) < 3 or w in STOP:
            continue
        for suf in ("ing", "ed", "s"):
            if w.endswith(suf) and len(w) - len(suf) >= 3:
                w = w[: -len(suf)]
                break
        if w.endswith("e") and len(w) > 3:      # rotate / rotates / rotated -> rotat
            w = w[:-1]
        out.add(w)
    return out


def overlap(a, b):
    """Default similarity: keyword overlap, 0..1. Pass an embedder to MemoryStore to use embeddings instead."""
    a, b = set(a), set(b)
    return len(a & b) / math.sqrt(len(a) * len(b)) if a and b else 0.0


def cue_overlap(cue, kw, p=PREFIX):
    """Overlap for recall cues: like overlap(), but words that share their first `p` letters also match
    (fraction / fractional, convert / conversion, format / formatted), which the stemmer alone misses."""
    cue, kw = set(cue), set(kw)
    if not cue or not kw:
        return 0.0
    heads = {w[:p] for w in kw if len(w) >= p}
    hit = sum(1 for w in cue if w in kw or (len(w) >= p and w[:p] in heads))
    return hit / math.sqrt(len(cue) * len(kw))


def word_commonness(text):
    """Offline stand-in for a language model's likelihood: mean Zipf frequency (wordfreq) of the
    content words. Higher = more ordinary. Use real log-probs when the poet can supply them."""
    from wordfreq import zipf_frequency
    words = [w for w in re.findall(r"[a-z]+", text.lower()) if w not in STOP and len(w) > 2]
    return sum(zipf_frequency(w, "en") for w in words) / len(words) if words else 8.0


class _Ranked(list):
    excluded = 0


def _ranked_off_mode(cands, scorer):
    """Candidates as str or {"text", "logprob" | "p"}. Likelihood comes from the model's
    log-prob if given, else its verbalized probability, else `scorer`. The likelier half is
    excluded (never the mode, never the mean); the rest are returned least likely first."""
    items = []
    for c in cands or []:
        if isinstance(c, str):
            items.append((c, None, None))
        elif c and c.get("text"):
            items.append((c["text"], c.get("logprob"), c.get("p")))
    if not items:
        return _Ranked()
    if all(lp is not None for _, lp, _ in items):
        like = [lp for _, lp, _ in items]
    elif all(p is not None for _, _, p in items):
        like = [p for _, _, p in items]
    else:
        like = [scorer(t) for t, _, _ in items]
    order = sorted(range(len(items)), key=lambda i: like[i])        # least likely first
    keep = order[: len(order) // 2]                                  # a lone candidate is the mode itself
    out = _Ranked(items[i][0] for i in keep)
    out.excluded = len(items) - len(keep)
    return out


class MemoryStore:
    """embedder: None for keyword overlap, or any object from embeddings.py.
    recall_min / revive override the embedder's thresholds (see calibrate.py)."""

    def __init__(self, root, embedder=None, summary_k=SUMMARY_K, recall_min=None, revive=None):
        self.root, self.k, self.emb = root, summary_k, embedder
        self.confirm_uses, self.lesson_uses = CONFIRM_USES, LESSON_USES   # a family may tune these
        self.sensitivities = []      # inherited marks: [(theme keywords, theme vector or None, weight)]
        th = getattr(embedder, "thresholds", {}) or {}
        self.recall_min = recall_min if recall_min is not None else th.get("recall_min", RECALL_MIN)
        # Keyword recall missed 12 of 15 answerable cues from real sessions at 0.3 (harness/data/recall-saga1.json);
        # weak matches down to CUE_MIN are shown, labelled weak, and don't count as a use.
        self.cue_min = min(CUE_MIN, self.recall_min) if embedder is None else self.recall_min
        self.revive = revive if revive is not None else th.get("revive", REVIVE)
        kind = embedder.name if embedder else "keywords"
        os.makedirs(os.path.join(root, "memories"), exist_ok=True)
        with self._lock():
            if not os.path.exists(self._index_path()):
                self._save({"beat": 0, "next": 1, "m": {}, "embedder": kind})
            elif self._load().get("embedder", "keywords") != kind:
                raise ValueError(f"this store was built with {self._load().get('embedder')}, not {kind}")

    # ----------------------------------------------------------------- files
    def _index_path(self):
        return os.path.join(self.root, "index.json")

    @contextmanager
    def _lock(self):
        with open(os.path.join(self.root, ".lock"), "a") as f:
            fcntl.flock(f, fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(f, fcntl.LOCK_UN)

    def _atomic(self, path, text):
        with open(path + ".tmp", "w") as f:
            f.write(text)
        os.replace(path + ".tmp", path)

    def _load(self):
        with open(self._index_path()) as f:
            return json.load(f)

    def _save(self, idx):
        self._atomic(self._index_path(), json.dumps(idx, separators=(",", ":")))

    def _vec_path(self):
        return os.path.join(self.root, "vectors.npy")

    def _vectors(self):
        p = self._vec_path()
        return np.load(p) if os.path.exists(p) else np.zeros((0, 0), np.float16)

    def _append_vector(self, v):
        V = self._vectors()
        V = v[None, :].astype(np.float16) if V.size == 0 else np.vstack([V, v.astype(np.float16)])
        with open(self._vec_path() + ".tmp", "wb") as f:
            np.save(f, V)
        os.replace(self._vec_path() + ".tmp", self._vec_path())
        return len(V) - 1

    @contextmanager
    def _txn(self):
        with self._lock():
            idx = self._load()
            yield idx
            self._settle(idx)
            self._save(idx)
            self._write_summary(idx)

    # ---------------------------------------------------------------- strength
    @staticmethod
    def strength(m, now):
        if m.get("lesson"):
            return 1.0                                  # lessons are hardened: they do not fade
        if m.get("pinned"):
            return m["s"]                              # explicit user pin: no fade, no repression
        if m["dormant"]:
            return m["s"]
        g = GAMMA[m["c"]] ** (1.0 / (1.0 + m.get("slow", 0.0)))   # dream buffs slow the fade
        return m["floor"] + (m["s"] - m["floor"]) * g ** (now - m["t"])

    @staticmethod
    def tier(m):
        if m.get("lesson"):
            return "lesson"
        return "dormant" if m["dormant"] else TIER[m["c"]]

    def _settle(self, idx):
        """Anything that has faded below the line goes dormant (and stops fading)."""
        now = idx["beat"]
        for m in idx["m"].values():
            if not m["dormant"] and not m.get("pinned"):
                s = self.strength(m, now)
                if s < DORMANT:
                    m.update(s=s, t=now, dormant=True)

    def _invoke(self, m, now, weight, revived=False):
        s = REVIVED_AT if revived else self.strength(m, now)
        if now - m.get("last_spaced", -SPACING) >= SPACING:
            m["spaced"] += 1
            m["last_spaced"] = now
            for level, need in PROMOTE_AT.items():
                if m["spaced"] >= need:
                    m["c"] = max(m["c"], level)
        m["buffs"] += 1
        m["floor"] = min(FLOOR_CAP, m["floor"] + BUFF0 / m["buffs"])
        m.update(s=min(S_MAX, s + weight), t=now, dormant=False, uses=m["uses"] + 1, touch=now)
        if m.get("origin") in ("dream", "inherited") and m["uses"] >= self.confirm_uses:
            m["origin"], m["confirmed_at"] = "confirmed", now   # relied on while awake: now a real memory
            if m.get("status") == "imagined":
                m["status"] = "confirmed"
        if revived:
            m["revivals"] += 1

    # -------------------------------------------------------------------- API
    def remember(self, text, importance=0.5, source="", parents=None, replaces=()):
        """Store a new short-term memory. Returns its id. replaces: ids of memories this one
        overturns (a decision changed, a fact went stale); they are marked replaced at once."""
        vec = self.emb.encode([text], "memory")[0] if self.emb else None     # outside the lock
        for kw, tvec, w in self.sensitivities:            # an inherited mark makes this feel more important
            sim = float(tvec @ vec) if (tvec is not None and vec is not None) else overlap(keywords(text), kw)
            if sim >= 0.8 * self.recall_min:
                importance = min(S_MAX, importance + 0.4 * w)
        with self._txn() as idx:
            for old in replaces or ():
                if old not in idx["m"]:
                    raise KeyError(f"no memory {old} to replace")
            mid = self._add(idx, text, importance, source, parents, vec)
            for old in replaces or ():
                self._replace(idx, old, mid)
            if source not in DREAM_SOURCES:
                self._check_predictions(idx, mid, vec)
            return mid

    def replace(self, old, new):
        """Mark memory `old` as overturned by `new` (both already stored). From then on `old` is left
        out of the summary, recall shows `new` in its place, and a family never hands it down."""
        with self._txn() as idx:
            for mid in (old, new):
                if mid not in idx["m"]:
                    raise KeyError(f"no memory {mid}")
            if old == new or self.current(idx, new) == old:
                raise ValueError(f"{old} cannot replace itself")
            self._replace(idx, old, new)
            return self._row(old, idx["m"][old], idx["beat"])

    def _replace(self, idx, old, new):
        now, m = idx["beat"], idx["m"][old]
        if m.get("lesson"):
            self._demote(m, now)
        self._weaken(m, now, by=new)
        m["replaced_at"] = now
        idx["m"][new].setdefault("replaces", []).append(old)
        idx["overturned"] = idx.get("overturned", 0) + 1
        for t in idx.get("tensions", {}).values():          # the session settled it awake
            if t["status"] == "open" and old in (t["a"], t["b"]):
                t["status"] = f"resolved:replaced:{new}"

    @staticmethod
    def current(idx, mid):
        """Follow a chain of replacements to the memory that stands now."""
        seen = set()
        while idx["m"][mid].get("superseded_by") in idx["m"] and mid not in seen:
            seen.add(mid)
            mid = idx["m"][mid]["superseded_by"]
        return mid

    @staticmethod
    def standing(idx, mid):
        """Uses, counting those of the memories it replaced: reliance on a topic moves to its current answer."""
        m = idx["m"][mid]
        return m["uses"] + sum(idx["m"][o]["uses"] for o in m.get("replaces", []) if o in idx["m"])

    def near(self, mid, k=3):
        """Standing memories closest to `mid` (no buffs): candidates a new memory may have overturned."""
        idx = self._load()
        m = idx["m"][mid]
        V = self._vectors()
        out = []
        for oid, o in idx["m"].items():
            if oid == mid or o["dormant"] or o.get("superseded_by") or o.get("merged_into") \
                    or o.get("src") in IMAGINED or o.get("origin") == "dream":
                continue
            if "vi" in m and "vi" in o and V.size and not getattr(self.emb, "hybrid", False):
                sim = float(V[m["vi"]].astype(np.float32) @ V[o["vi"]].astype(np.float32))
                floor = self.recall_min
            else:
                sim, floor = overlap(set(m["kw"]), set(o["kw"])), NEAR_MIN
            if sim >= floor:
                out.append((sim, oid))
        out.sort(reverse=True)
        return [dict(self._row(oid, idx["m"][oid], idx["beat"]), similarity=round(sim, 2)) for sim, oid in out[:k]]

    def _add(self, idx, text, importance, source, parents, vec):
        mid = f"m{idx['next']:05d}"
        idx["next"] += 1
        idx["m"][mid] = {"s": min(S_MAX, max(0.0, importance)), "t": idx["beat"], "c": 0, "floor": 0.0,
                         "dormant": False, "uses": 0, "spaced": 0, "buffs": 0, "revivals": 0,
                         "born": idx["beat"], "kw": sorted(keywords(text)), "src": source,
                         "head": text[:120], "slow": 0.0, "touch": idx["beat"],
                         "parents": list(parents or []),
                         "origin": ("dream" if source in DREAM_SOURCES else
                                    "inherited" if source.startswith("family:") else "waking"),
                         "fruitless": 0, "last_sampled": None,
                         "lesson": False, "nights_long": 0, "dream_links": 0}
        if source in IMAGINED:
            idx["m"][mid]["status"] = "imagined"       # quarantined from gossip until waking confirmation
        if source not in DREAM_SOURCES and not source.startswith("family:"):
            idx["pressure"] = idx.get("pressure", 0) + 1
        if vec is not None:
            idx["m"][mid]["vi"] = self._append_vector(vec)
        self._atomic(os.path.join(self.root, "memories", f"{mid}.md"), text + "\n")
        return mid

    def use(self, mid, weight=0.3):
        """An agent relied on this memory: strengthen it and give it a permanent buff."""
        with self._txn() as idx:
            m = idx["m"][mid]
            self._invoke(m, idx["beat"], weight, revived=m["dormant"])
            return self._row(mid, m, idx["beat"])

    def recall(self, cue, cue_strength=0.5, k=5):
        """Search memory with a cue. Matching active memories are invoked (and buffed).
        Dormant memories wake only if similarity x cue_strength >= REVIVE."""
        ckw = keywords(cue)
        q = self.emb.encode([cue], "cue")[0] if self.emb else None          # outside the lock
        with self._txn() as idx:
            now = idx["beat"]
            V = self._vectors()
            sims = (V.astype(np.float32) @ q) if (q is not None and V.size) else None    # aliases count too
            if q is not None and sims is None:          # embedder store with no memories yet
                return []
            hybrid = getattr(self.emb, "hybrid", False)
            recall_min, cue_min, revive = ((RECALL_MIN, CUE_MIN, REVIVE) if hybrid
                                           else (self.recall_min, self.cue_min, self.revive))
            hits, near, stale = [], None, {}
            for mid, m in idx["m"].items():
                vsim = (max([float(sims[m["vi"]])] + [float(sims[r]) for r in m.get("avi", [])])
                        if sims is not None else None)
                sim = cue_overlap(ckw, m["kw"]) if (vsim is None or hybrid) else vsim
                if m.get("superseded_by") in idx["m"]:     # overturned: its replacement answers instead
                    if sim >= cue_min:
                        cur = self.current(idx, mid)
                        stale[cur] = max(stale.get(cur, (0, ""))[0], sim), mid
                    continue
                if m["dormant"]:
                    if sim * cue_strength >= revive:
                        self._invoke(m, now, 0.0, revived=True)
                        hits.append((sim, mid, "revived"))
                elif sim >= recall_min:
                    hits.append((sim, mid, "recalled"))
                elif sim >= cue_min:
                    hits.append((sim, mid, "weak"))
                elif hybrid and vsim >= self.emb.fallback_min:
                    rank = vsim * (1.0 if m.get("origin", "waking") in ("waking", "confirmed") else IDEA_RANK)
                    if near is None or rank > near[0]:
                        near = (rank, (vsim, mid, "weak"))
            if not hits and not stale and near:   # hybrid: no keyword matched, show the model's best guess
                hits = [near[1]]
            got = {h[1] for h in hits}
            for cur, (sim, old) in stale.items():
                if cur not in got:
                    hits.append((sim, cur, "replacement"))
            # What was learned awake outranks a dream's or a poem's idea about it at a similar match.
            hits.sort(reverse=True, key=lambda h: h[0] * (1.0 if idx["m"][h[1]].get("origin", "waking")
                                                          in ("waking", "confirmed") else IDEA_RANK))
            out = []
            for sim, mid, how in hits[:k]:
                m = idx["m"][mid]
                if how == "recalled":
                    self._invoke(m, now, 0.2 * cue_strength)
                out.append(dict(self._row(mid, m, now), how=how, similarity=round(sim, 2)))
            return out

    def advance_to(self, beat):
        """Keep this store's clock in step with an Ensemble's beat."""
        with self._txn() as idx:
            idx["beat"] = max(idx["beat"], beat)
            return idx["beat"]

    def beat(self, n=1):
        with self._txn() as idx:
            idx["beat"] += n
            return idx["beat"]

    def read(self, mid):
        with open(os.path.join(self.root, "memories", f"{mid}.md")) as f:
            return f.read().rstrip("\n")

    def inspect(self, mid):
        """Full provenance on demand; gossip stays short and doesn't carry this metadata."""
        idx = self._load()
        if mid not in idx["m"]:
            raise KeyError(f"no memory {mid}")
        m = idx["m"][mid]
        keys = ("src", "origin", "status", "uses", "spaced", "revivals", "born", "touch", "pinned",
                "parents", "replaces", "superseded_by", "merged_into", "confirmed_by", "confirmed_at",
                "aliases", "gloss", "verdict")
        out = {"id": mid, "text": self.read(mid), "tier": self.tier(m),
               "strength": round(self.strength(m, idx["beat"]), 3), "floor": round(m["floor"], 3)}
        out.update({k: m[k] for k in keys if k in m})
        out["why"] = ("pinned by the user" if m.get("pinned") else
                      "hardened lesson" if m.get("lesson") else
                      "confirmed by waking use" if m.get("origin") == "confirmed" else
                      "imagined; awaiting waking confirmation" if m.get("status") == "imagined" else
                      "inherited family context" if m.get("origin") == "inherited" else
                      "remembered during a waking session")
        return out

    def pin(self, mid, pinned=True):
        """Pinning stops fade, repression and attic cleanup until explicitly unpinned."""
        with self._txn() as idx:
            if mid not in idx["m"]:
                raise KeyError(f"no memory {mid}")
            m = idx["m"][mid]
            now = idx["beat"]
            if pinned:
                self._reanchor(m, now)
                m.update(pinned=True, dormant=False, touch=now)
            else:
                self._reanchor(m, now)                 # resume from here; do not apply missed decay retroactively
                m["pinned"] = False
                m["touch"] = now
            return self._row(mid, m, now)

    def forget(self, mid):
        """Forget a memory and its superseded predecessors. Everything goes to the restorable archive."""
        with self._txn() as idx:
            if mid not in idx["m"]:
                raise KeyError(f"no memory {mid}")
            gone, queue = [], [mid]
            while queue:
                k = queue.pop(0)
                if k in idx["m"] and k not in gone:
                    gone.append(k)
                    queue.extend(idx["m"][k].get("replaces", []))
            for t in idx.get("tensions", {}).values():
                if t["status"] == "open" and {t["a"], t["b"]} & set(gone):
                    t["status"] = f"resolved:forgotten:{mid}"
            return self._remove(idx, gone, idx["beat"], forgotten=True)

    def _row(self, mid, m, now):
        r = {"id": mid, "tier": self.tier(m), "strength": round(self.strength(m, now), 3),
             "floor": round(m["floor"], 3), "uses": m["uses"], "revivals": m["revivals"], "head": m["head"]}
        if m.get("superseded_by"):
            r["superseded_by"] = m["superseded_by"]
        if m.get("replaces"):
            r["replaces"] = list(m["replaces"])
        if m.get("pinned"):
            r["pinned"] = True
        return r

    def rows(self):
        idx = self._load()
        return [self._row(mid, m, idx["beat"]) for mid, m in idx["m"].items()]

    def stats(self):
        idx = self._load()
        counts = {"short": 0, "intermediate": 0, "long": 0, "dormant": 0}
        for m in idx["m"].values():
            counts[self.tier(m)] += 1
        size = sum(os.path.getsize(os.path.join(dp, f)) for dp, _, fs in os.walk(self.root) for f in fs
                   if not f.startswith("."))
        return {"beat": idx["beat"], **counts, "bytes": size}

    # ---------------------------------------------------------------- summary
    def _summary_text(self, idx):
        """The strongest memories, what was learned awake first. Nights make several ideas for every
        waking memory (5 to 1 in real runs), so unconfirmed ideas get at most SUMMARY_IDEAS lines, after
        the rest, and imagined ones (poems, probes, excursions, predictions) none: recall finds them."""
        now = idx["beat"]
        active = [(self.strength(m, now), mid, m) for mid, m in idx["m"].items()     # replaced: never briefed
                  if (not m["dormant"] or m.get("pinned")) and not m.get("lesson")
                  and not m.get("superseded_by") and not m.get("merged_into")]
        n_lessons = sum(1 for m in idx["m"].values() if m.get("lesson"))
        active.sort(reverse=True, key=lambda x: (x[2].get("pinned", False), x[0]))
        n_dormant = sum(m["dormant"] for m in idx["m"].values())
        imagined = [a for a in active if a[2].get("src") in IMAGINED and a[2].get("origin") != "confirmed"]
        ideas = [a for a in active if a[2].get("origin") == "dream" and a not in imagined]
        known = [a for a in active if a not in imagined and a not in ideas]
        n_ideas = min(SUMMARY_IDEAS, len(ideas))
        shown = known[: self.k - n_ideas] + ideas[:n_ideas]
        n_night = len(ideas) + len(imagined)
        lines = [f"beat {now} | {len(known)} active, " + (f"{n_night} ideas from nights, " if n_night else "")
                 + f"{n_dormant} repressed, {n_lessons} blessings-and-curses | strongest {len(shown)}:"]
        for s, mid, m in shown:
            tag = " (pinned)" if m.get("pinned") else " (idea, unconfirmed)" if m.get("origin") == "dream" else ""
            lines.append(f"{mid} {TIER[m['c']][:5]} {s:.2f}{tag}: {m['head'][:80]}")
        return "\n".join(lines)

    def _write_summary(self, idx):
        self._atomic(os.path.join(self.root, "summary.md"), self._summary_text(idx) + "\n")
        ls = [(k, m) for k, m in idx["m"].items() if m.get("lesson")]
        self._atomic(os.path.join(self.root, "lessons.md"),
                     "# Blessings and curses (lessons that never fade)\n\n" + "".join(f"- {k}: {m['head']} (used {m['uses']} times)\n" for k, m in ls))

    def summary(self):
        with open(os.path.join(self.root, "summary.md")) as f:
            return f.read().rstrip("\n")

    # ==================================================================== sleep
    #
    # A night = several cycles. Each cycle has a consolidation phase (recent memories
    # against their nearest older ones: updates, contradictions, qualifications) and an
    # association phase (distant random pairs, dormant memories guaranteed a turn: new
    # links). Early cycles lean on consolidation, late ones on association, as in human
    # sleep. Daydreams happen while idle, around the current focus, and change nothing
    # destructively. Everything runs in three steps (sample under the lock, judge without
    # it, apply under it) so a slow LLM judge never blocks other agents.
    OPS = ("reinforce", "add", "qualify", "substitute", "subtract", "tension")

    def sleep_pressure(self):
        """New waking memories since the last sleep."""
        return self._load().get("pressure", 0)

    def sleep_due(self, threshold=SLEEP_PRESSURE):
        return self.sleep_pressure() >= threshold

    def sleep(self, judge, cycles=4, pairs_per_cycle=20, rng=None, min_score=0.5, plan=None):
        """A night. `plan` (the "plan" a previous sleep returned) replays exactly those pairs, pass
        by pass, instead of sampling: a judge that answered pairs in advance is asked about the
        same pairs even though applying its verdicts changes what fresh sampling would pick."""
        rng = rng or random.Random()
        since = self._load().get("last_sleep", -1)
        done, totals, log, insights, used_plan = set(), {}, [], [], []
        passes = iter(plan) if plan is not None else None
        for i in range(cycles):
            share = 0.8 - 0.6 * (i / max(1, cycles - 1))          # 80% consolidation -> 20%
            nc = round(pairs_per_cycle * share)
            ec = self._pass(judge, "consolidate", nc, rng, min_score, done, since=since,
                            pairs=next(passes, []) if passes else None)
            ea = self._pass(judge, "associate", pairs_per_cycle - nc, rng, min_score, done,
                            pairs=next(passes, []) if passes else None)
            used_plan += [ec["sampled"], ea["sampled"]]
            log.append({"consolidate": nc, "associate": pairs_per_cycle - nc,
                        "found": (ec["connections"], ea["connections"])})
            for ev in (ec, ea):
                insights += ev["insights"]
                for k, v in ev["counts"].items():
                    totals[k] = totals.get(k, 0) + v
                for k in ("downgraded", "pairs"):
                    totals[k] = totals.get(k, 0) + ev[k]
        with self._txn() as idx:
            archived = self._vacate(idx)
            hardened, softened = self._harden(idx)
            idx["pressure"], idx["last_sleep"] = 0, idx["beat"]
            idx["nights"] = idx.get("nights", 0) + 1
            idx["proposals"] = []
            now = idx["beat"]
        found = ", ".join(f"{totals[k]} {k}" for k in self.OPS if totals.get(k))
        report = (f"slept at beat {now}: {cycles} cycles, {totals.get('pairs', 0)} pairs; {found or 'nothing found'}; "
                  f"{len(insights)} new insights; {len(archived)} archived"
                  + (f"; {len(hardened)} became lessons" if hardened else "")
                  + (f"; {len(softened)} lessons demoted (cap)" if softened else ""))
        self._atomic(os.path.join(self.root, "dreams.md"), report + "\n")
        return {"report": report, "counts": totals, "cycles": log, "insights": insights, "archived": archived,
                "lessons": hardened, "demoted": softened, "plan": used_plan}

    # ------------------------------------------------------------- lessons
    def _harden(self, idx):
        """End of each night: consolidated memories (intermediate or long) that earned it become lessons."""
        now, protected = idx["beat"], self._protected(idx)
        new = []
        for mid, m in idx["m"].items():
            if m.get("lesson") or m["dormant"] or m["c"] < 1:     # intermediate (2 spaced uses) or long
                continue
            m["nights_long"] = m.get("nights_long", 0) + 1
            if (m.get("origin", "waking") in ("waking", "confirmed") and m["uses"] >= self.lesson_uses
                    and m["nights_long"] >= LESSON_NIGHTS and m.get("dream_links", 0) >= 1
                    and not m.get("superseded_by") and not m.get("merged_into") and mid not in protected):
                m.update(lesson=True, lesson_at=now, s=1.0, t=now)
                new.append(mid)
        lessons = sorted((k for k, m in idx["m"].items() if m.get("lesson")),
                         key=lambda k: (idx["m"][k]["uses"], idx["m"][k].get("lesson_at", 0)))
        demoted = lessons[: max(0, len(lessons) - LESSON_CAP)]
        for mid in demoted:
            self._demote(idx["m"][mid], now)
        return new, demoted

    def _demote(self, m, now):
        m.update(lesson=False, c=2, s=0.9, t=now, nights_long=0)

    def lessons(self):
        idx = self._load()
        return [{"id": k, "text": self.read(k), "uses": m["uses"]} for k, m in idx["m"].items() if m.get("lesson")]

    def lessons_for(self, context, k=2):
        """Lessons relevant to a situation, offered before anyone asks."""
        ls = self.lessons()
        if not ls or not context.strip():
            return []
        if self.emb:
            q = self.emb.encode([context], "cue")[0]
            V = self._vectors().astype(np.float32)
            idx = self._load()
            scored = [(float(V[idx["m"][l["id"]]["vi"]] @ q), l) for l in ls]
        else:
            ckw = keywords(context)
            scored = [(overlap(ckw, keywords(l["text"])), l) for l in ls]
        scored.sort(key=lambda x: -x[0])
        return [dict(l, relevance=round(s, 2)) for s, l in scored[:k] if s >= self.recall_min]

    def daydream(self, judge, focus, samples=6, rng=None, min_score=0.5):
        """Idle mind-wandering: memories closest to `focus` paired with older or dormant ones.
        Links, reinforcements, qualifications and tensions apply at once; replacements and
        contradictions are only proposed, for the next sleep to re-judge."""
        return self._pass(judge, "daydream", samples, rng or random.Random(), min_score, set(), focus=focus)

    # ------------------------------------------------------------ one pass
    def _pass(self, judge, mode, n, rng, min_score, done, since=-1, focus=None, pairs=None):
        """One sample-judge-apply pass. Given `pairs`, judge those (minus any whose memories are
        gone or already judged tonight) instead of sampling."""
        ev = {"counts": {}, "connections": 0, "insights": [], "proposed": 0, "downgraded": 0, "pairs": 0,
              "sampled": []}
        if n <= 0 and not pairs:
            return ev
        fvec = self.emb.encode([focus], "cue")[0] if (focus and self.emb) else None
        # 1. sample
        with self._lock():
            idx = self._load()
            if len(idx["m"]) < 2:
                return ev
            V = self._vectors().astype(np.float32) if self.emb else None
            sim = self._sim_fn(idx, V)
            pick = {"consolidate": self._pairs_consolidate, "associate": self._pairs_associate,
                    "daydream": self._pairs_daydream}[mode]
            if pairs is None:
                pairs = pick(idx, sim, n, rng, done, since=since, fvec=fvec, fkw=keywords(focus or ""), V=V)
            else:
                fixed = []
                for a, b in pairs:
                    if a not in idx["m"] or b not in idx["m"]:
                        continue
                    ok, p = self._ok(idx, done, a, b)
                    if ok and p not in fixed:
                        fixed.append(p)
                pairs = fixed
            done.update(pairs)
            ev["sampled"] = [list(p) for p in pairs]
            snap = {}
            for mid in {x for p in pairs for x in p}:
                m = idx["m"][mid]
                snap[mid] = {"id": mid, "text": self.read(mid), "born": m["born"], "src": m["src"],
                             "tier": self.tier(m), "origin": m.get("origin", "waking"), "uses": m["uses"]}
            sims = {p: sim(*p) for p in pairs}
        ev["pairs"] = len(pairs)
        # 2. judge (no lock)
        verdicts = []
        for p in pairs:
            v = judge(snap[p[0]], snap[p[1]], sims[p])
            ok = bool(v) and v.get("op") in self.OPS and float(v.get("score", 0)) >= min_score
            verdicts.append((p, dict(v) if ok else None))
        texts = [v["insight"] for _, v in verdicts if v and v.get("insight")]
        vecs = iter(self.emb.encode(texts, "memory")) if (self.emb and texts) else iter(())
        for _, v in verdicts:
            if v and v.get("insight"):
                v["vec"] = next(vecs, None)
        # 3. apply
        with self._txn() as idx:
            now = idx["beat"]
            for (ai, bi), v in verdicts:
                a, b = idx["m"].get(ai), idx["m"].get(bi)
                if a is None or b is None or a.get("merged_into") or b.get("merged_into"):
                    continue
                a["last_sampled"] = b["last_sampled"] = now
                if v is None:
                    a["fruitless"] = a.get("fruitless", 0) + 1
                    b["fruitless"] = b.get("fruitless", 0) + 1
                    continue
                op = self._gate(idx, mode, v, ai, bi, ev)
                if op is None:
                    continue
                a["fruitless"] = b["fruitless"] = 0
                self._apply(idx, now, op, v, ai, bi, ev)
                ev["counts"][op] = ev["counts"].get(op, 0) + 1
                ev["connections"] += 1
        return ev

    def _sim_fn(self, idx, V):
        if V is not None and V.size:
            return lambda a, b: float(V[idx["m"][a]["vi"]] @ V[idx["m"][b]["vi"]])
        return lambda a, b: overlap(idx["m"][a]["kw"], idx["m"][b]["kw"])

    @staticmethod
    def _kin(idx, a, b):
        """An insight paired with its own source teaches nothing."""
        return a in idx["m"][b].get("parents", []) or b in idx["m"][a].get("parents", [])

    def _ok(self, idx, done, a, b):
        p = tuple(sorted((a, b)))
        return a != b and p not in done and not self._kin(idx, a, b), p

    def _pairs_consolidate(self, idx, sim, n, rng, done, since=-1, **_):
        pairs = []
        open_t = [[t["a"], t["b"]] for t in idx.get("tensions", {}).values() if t["status"] == "open"]
        for a, b in idx.get("proposals", []) + open_t:        # daydream proposals and open tensions first
            if a in idx["m"] and b in idx["m"]:
                ok, p = self._ok(idx, done, a, b)
                if ok and p not in pairs:
                    pairs.append(p)
        recent = sorted((mid for mid, m in idx["m"].items()
                         if m.get("origin", "waking") == "waking" and m["born"] > since),
                        key=lambda k: -idx["m"][k]["born"])
        for r in recent:
            if len(pairs) >= n:
                break
            near = sorted(((sim(r, o), o) for o in idx["m"] if o != r), reverse=True)
            added = 0
            for s, o in near:
                ok, p = self._ok(idx, done, r, o)
                if s > 0 and ok and p not in pairs:
                    pairs.append(p); added += 1
                if added == 2:
                    break
        return pairs[:n]

    def _pairs_associate(self, idx, sim, n, rng, done, **_):
        """Dormant memories, longest-unreplayed first, each get a turn. A cheap similarity screen
        runs first: a dormant memory with no partner above SCREEN x recall_min is counted as a
        fruitless exposure without spending a judge call (an LLM call, in production)."""
        mids = list(idx["m"])
        pairs = []
        dormant = sorted((k for k in mids if idx["m"][k]["dormant"]),
                         key=lambda k: (idx["m"][k].get("last_sampled") is not None,
                                        idx["m"][k].get("last_sampled") or 0))
        quota = max(1, n // 3) if dormant else 0                # dormant memories get guaranteed turns
        floor = SCREEN * self.recall_min
        screened = 0
        for d in dormant[:SCREEN_BATCH]:
            best = max(((sim(d, o), o) for o in mids if o != d and self._ok(idx, done, d, o)[0]), default=(0.0, None))
            if best[0] < floor:
                m = idx["m"][d]
                m["fruitless"] = m.get("fruitless", 0) + 1
                m["last_sampled"] = idx["beat"]
                screened += 1
            elif len(pairs) < quota:
                pairs.append(self._ok(idx, done, d, best[1])[1])
        if screened:
            self._save(idx)                                     # we hold the lock during sampling
        tiers = {}
        for k in mids:
            tiers.setdefault(self.tier(idx["m"][k]), []).append(k)
        groups = list(tiers.values())
        for _ in range(n * 5):
            if len(pairs) >= n:
                break
            ok, p = self._ok(idx, done, rng.choice(rng.choice(groups)), rng.choice(rng.choice(groups)))
            if ok and p not in pairs:
                pairs.append(p)
        return pairs

    def _pairs_daydream(self, idx, sim, n, rng, done, fvec=None, fkw=None, V=None, **_):
        active = [k for k, m in idx["m"].items() if not m["dormant"]]
        if not active:
            return []
        if fvec is not None and V is not None and V.size:
            score = lambda k: float(V[idx["m"][k]["vi"]] @ fvec)
        else:
            score = lambda k: overlap(fkw, idx["m"][k]["kw"])
        focus = sorted(active, key=score, reverse=True)[:3]
        older = [k for k, m in idx["m"].items() if m["dormant"] or m["c"] == 2] or list(idx["m"])
        pairs = []
        for _ in range(n * 5):
            if len(pairs) >= n:
                break
            ok, p = self._ok(idx, done, rng.choice(focus), rng.choice(older))
            if ok and p not in pairs:
                pairs.append(p)
        return pairs

    # -------------------------------------------------------- rules and effects
    def _gate(self, idx, mode, v, ai, bi, ev):
        """Destructive outcomes need waking evidence. Daydreams only propose them; a dream-made
        memory may only overrule another once agents have relied on it (2+ uses)."""
        op = v["op"]
        if {idx["m"][ai].get("src"), idx["m"][bi].get("src")} & set(IMAGINED) and op not in ("reinforce", "add"):
            return None                                       # poems and excursions never settle facts
        if op not in ("substitute", "subtract"):
            return op
        if mode == "daydream":
            idx.setdefault("proposals", []).append([ai, bi])
            ev["proposed"] += 1
            return None
        keep = idx["m"].get(v.get("keep"))
        if keep is None or v.get("drop") not in (ai, bi):
            return None
        if idx["m"][v["drop"]].get("lesson") or (keep.get("origin") in ("dream", "inherited")
                                                and keep["uses"] < self.confirm_uses):
            ev["downgraded"] += 1
            drop = idx["m"][v["drop"]]
            v["insight"] = v.get("insight") or f'Unresolved: "{keep["head"]}" vs "{drop["head"]}"'
            v["vec"] = None
            v["a"], v["b"] = v["keep"], v["drop"]
            return "tension"
        return op

    def _apply(self, idx, now, op, v, ai, bi, ev):
        a, b = idx["m"][ai], idx["m"][bi]
        sc = float(v["score"])
        if op == "reinforce":
            if a["dormant"] or b["dormant"]:          # a dormant duplicate adds nothing: merge it into its partner
                gone, keep = (ai, bi) if (a["dormant"] and (not b["dormant"] or a["uses"] <= b["uses"])) else (bi, ai)
                g, k = idx["m"][gone], idx["m"][keep]
                if not g.get("lesson") and gone not in self._protected(idx):
                    k["uses"] += g["uses"]; k["revivals"] += g["revivals"]
                    g["merged_into"] = keep
                    self._dream_buff(k, now, sc, 0.1 * sc)
                    idx.setdefault("pending_merge", []).append(gone)
                    ev["counts"]["merged"] = ev["counts"].get("merged", 0) + 1
                    return
            self._dream_buff(a, now, sc, 0.1 * sc); self._dream_buff(b, now, sc, 0.1 * sc)
        elif op in ("add", "qualify"):
            self._dream_buff(a, now, sc); self._dream_buff(b, now, sc)
        elif op in ("substitute", "subtract"):
            self._weaken(idx["m"][v["drop"]], now, by=v["keep"])
            self._dream_buff(idx["m"][v["keep"]], now, sc)
            idx["overturned"] = idx.get("overturned", 0) + 1
            for t in idx.get("tensions", {}).values():           # waking evidence settled a tension
                if t["status"] == "open" and {t["a"], t["b"]} == {ai, bi}:
                    t["status"] = f"resolved:evidence:{v['keep']}"
        elif op == "tension":
            for m in (a, b):
                self._reanchor(m, now); m["touch"] = now
        if v.get("insight") and op in INSIGHT_OPS:      # reinforce and replace say nothing the pair doesn't
            source = {"qualify": "qualify", "tension": "tension"}.get(op, "dream")
            key = f"{min(ai, bi)}|{max(ai, bi)}|{op}"
            seen = idx.setdefault("dream_pairs", {})
            if seen.get(key) in idx["m"]:
                self._dream_buff(idx["m"][seen[key]], now, sc, 0.1 * sc)
                return
            imp = 0.6 if op == "tension" else 0.3 + 0.4 * sc
            new = self._add(idx, v["insight"], imp, source, [ai, bi], v.get("vec") if v.get("vec") is not None
                            else (self.emb.encode([v["insight"]], "memory")[0] if self.emb else None))
            seen[key] = new
            ev["insights"].append(new)
            if op == "qualify":
                a["qualified_by"] = b["qualified_by"] = new
            if op == "tension":
                first, second = (v.get("a", ai), v.get("b", bi))
                idx.setdefault("tensions", {})[new] = {"a": first, "b": second, "status": "open", "raised": False}

    def _reanchor(self, m, now):
        if not m["dormant"]:
            m["s"], m["t"] = self.strength(m, now), now

    def _dream_buff(self, m, now, score, boost=0.0):
        self._reanchor(m, now)
        m["slow"] = min(SLOW_CAP, m.get("slow", 0.0) + 0.5 * score)
        m["touch"] = now
        m["dream_links"] = m.get("dream_links", 0) + 1
        if not m["dormant"] and boost:
            m["s"] = min(S_MAX, m["s"] + boost)

    def _weaken(self, m, now, by=None):
        self._reanchor(m, now)
        m["s"] = max(m["floor"] if not m["dormant"] else 0.0, m["s"] * 0.3)
        m["superseded_by"] = by
        m["touch"] = now

    # ------------------------------------------------------------- tensions
    def open_tensions(self):
        idx = self._load()
        out = []
        for tid, t in idx.get("tensions", {}).items():
            if t["status"] == "open" and tid in idx["m"]:
                out.append({"id": tid, "text": self.read(tid), "raised": t["raised"],
                            "a": t["a"], "b": t["b"],
                            "a_text": self.read(t["a"]) if t["a"] in idx["m"] else None,
                            "b_text": self.read(t["b"]) if t["b"] in idx["m"] else None})
        return out

    def mark_raised(self, tid):
        with self._txn() as idx:
            idx["tensions"][tid]["raised"] = True

    def resolve_tension(self, tid, winner):
        """winner: 'a' or 'b' (the other is superseded) or 'both' (both stand, linked to the tension)."""
        with self._txn() as idx:
            t = idx["tensions"][tid]
            now = idx["beat"]
            a, b = idx["m"].get(t["a"]), idx["m"].get(t["b"])
            if winner in ("a", "b") and a and b:
                win, lose, wid = (a, b, t["a"]) if winner == "a" else (b, a, t["b"])
                if lose.get("lesson"):
                    self._demote(lose, now)
                self._weaken(lose, now, by=wid); self._dream_buff(win, now, 1.0)
            else:
                for m in (a, b):
                    if m:
                        self._dream_buff(m, now, 1.0); m["qualified_by"] = tid
            t["status"] = f"resolved:{winner}"
            return t["status"]

    # ---------------------------------------------------- vacating and archive
    def _protected(self, idx):
        keep = set()
        for tid, t in idx.get("tensions", {}).items():
            if t["status"] == "open":
                keep |= {tid, t["a"], t["b"]}
        return keep

    def vacate(self):
        with self._txn() as idx:
            return self._vacate(idx)

    def _vacate(self, idx):
        """Archive dormant memories that had FRUITLESS_K dream exposures with nothing coming of
        it, and sat untouched for MIN_AGE x (1 + uses + 2 x revivals) beats."""
        now, protected = idx["beat"], self._protected(idx)
        gone = list(dict.fromkeys(g for g in idx.pop("pending_merge", []) if g in idx["m"]))
        for mid, m in idx["m"].items():
            if not m["dormant"] or mid in protected or mid in gone or m.get("lesson") or m.get("pinned"):
                continue
            grace = MIN_AGE * (1 + m["uses"] + 2 * m["revivals"])
            if m.get("origin") == "dream":                      # an unconfirmed dream idea is a hypothesis
                grace //= 2
            idle = now - max(m.get("touch", m["t"]), m["t"])
            if (m.get("fruitless", 0) >= FRUITLESS_K and idle >= grace) or idle >= BACKSTOP * grace:
                gone.append(mid)
        return self._remove(idx, gone, now) if gone else []

    def _remove(self, idx, gone, now, forgotten=False):
        """Archive and remove ids, rebuilding vector rows so retrieval indexes stay exact."""
        gone = list(dict.fromkeys(k for k in gone if k in idx["m"]))
        with gzip.open(os.path.join(self.root, "archive.jsonl.gz"), "at") as f:
            for mid in gone:
                m = idx["m"][mid]
                row = {"id": mid, "text": self.read(mid), "archived": now,
                       **{k: m.get(k) for k in ("born", "src", "origin", "uses", "revivals", "fruitless",
                                                "parents", "superseded_by", "merged_into", "kw")}}
                if forgotten:
                    row["forgotten"] = now
                f.write(json.dumps(row) + "\n")
        for mid in gone:
            del idx["m"][mid]
            p = os.path.join(self.root, "memories", f"{mid}.md")
            if os.path.exists(p):
                os.remove(p)
        if self.emb:
            V = self._vectors()
            rows, new = [], {}
            for k in sorted(idx["m"], key=lambda k: idx["m"][k]["vi"]):
                m = idx["m"][k]
                new[k] = (len(rows), list(range(len(rows) + 1, len(rows) + 1 + len(m.get("avi", [])))))
                rows += [m["vi"]] + m.get("avi", [])
            V = V[rows] if rows else V[:0]
            for k, (vi, avi) in new.items():
                idx["m"][k]["vi"] = vi
                if avi:
                    idx["m"][k]["avi"] = avi
                elif "avi" in idx["m"][k]:
                    del idx["m"][k]["avi"]
            with open(self._vec_path() + ".tmp", "wb") as f:
                np.save(f, V)
            os.replace(self._vec_path() + ".tmp", self._vec_path())
        for tid, t in idx.get("tensions", {}).items():
            if tid in gone:
                t["status"] = f"resolved:forgotten:{tid}" if forgotten else "resolved:archived"
            for side in ("a", "b"):
                if t[side] in gone:
                    t[side] = None
        g = set(gone)
        for m in idx["m"].values():
            for field in ("parents", "replaces"):
                if field in m:
                    m[field] = [k for k in m[field] if k not in g]
            for field in ("superseded_by", "merged_into", "confirmed_by"):
                if m.get(field) in g:
                    m.pop(field)
        idx["dream_pairs"] = {k: v for k, v in idx.get("dream_pairs", {}).items() if v in idx["m"]}
        idx["proposals"] = [p for p in idx.get("proposals", []) if not set(p) & g]
        return gone

    def search_archive(self, query="", limit=20):
        path = os.path.join(self.root, "archive.jsonl.gz")
        if not os.path.exists(path):
            return []
        q = keywords(query)
        out = []
        with gzip.open(path, "rt") as f:
            for line in f:
                r = json.loads(line)
                if not query or (q and len(q & keywords(r["text"])) / len(q) >= 0.5):
                    out.append(r)
        return out[-limit:][::-1]

    def restore(self, mid):
        """Bring an archived memory back as a new short-term memory, keeping its provenance."""
        hits = [r for r in self.search_archive() if r["id"] == mid]
        if not hits:
            raise KeyError(f"no archived memory {mid}")
        r = hits[-1]
        new = self.remember(r["text"], 0.6, source=f"restored:{mid}")
        with self._txn() as idx:
            m = idx["m"][new]
            m["origin"] = "waking"                 # the user's explicit restore is waking authority
            m["parents"] = [p for p in r.get("parents") or [] if p in idx["m"]]
        return new

    # ---------------------------------------------------------- poems
    def make_poems(self, poet, focus="", n=1, samples=6):
        """Generate n poems (or one chain of poem variants), keeping only the surviving lines as
        low-strength poem memories. Verse is marked imagined and never counts as a referent."""
        made = []
        for i in range(n):
            p = poet.make(focus, samples=samples, variant=i if n > 1 else None)
            if not p:
                continue
            mid = self.remember(p["text"], 0.25, source="poem")
            made.append(mid)
            if p.get("lines"):
                with self._txn() as idx:
                    idx["m"][mid]["poem_lines"] = p["lines"]
        return made

    def weave_poem(self, poet, focus="", samples=6):
        """A woven poem: existing poem fragments selected off-mode, composed into a new poem."""
        idx = self._load()
        poems = [(k, m) for k, m in idx["m"].items() if m.get("src") == "poem"]
        if len(poems) < 2:
            return None
        chosen = poet.weave([{"id": k, "text": self.read(k), "lines": m.get("poem_lines", [])}
                             for k, m in poems], focus, samples=samples)
        if not chosen:
            return None
        mid = self.remember(chosen["text"], 0.3, source="poem", parents=chosen.get("parents", []))
        with self._txn() as idx:
            idx["m"][mid]["woven"] = True
        return mid

    # ---------------------------------------------------------- excursions
    def excursion(self, explorer, focus, steps=3):
        """A bounded imagined excursion. Its text is quarantined as imagined until waking use."""
        result = explorer.explore(focus, steps=steps)
        if not result:
            return None
        return self.remember(result["text"], 0.35, source="excursion", parents=result.get("parents", []))

    def predict(self, text, parents=()):
        """A testable prediction: imagined until a later waking memory confirms it."""
        return self.remember(text, 0.4, source="prediction", parents=parents)

    def _check_predictions(self, idx, mid, vec):
        """A waking memory can confirm a prediction when it matches strongly enough."""
        m = idx["m"][mid]
        for pid, p in idx["m"].items():
            if p.get("src") != "prediction" or p.get("status") == "confirmed":
                continue
            sim = (float(self._vectors()[p["vi"]].astype(np.float32) @ vec)
                   if self.emb and vec is not None and "vi" in p else overlap(set(p["kw"]), set(m["kw"])))
            if sim >= max(self.recall_min, 0.45):
                p["status"], p["origin"] = "confirmed", "confirmed"
                p["confirmed_by"], p["confirmed_at"] = mid, idx["beat"]
                m.setdefault("confirms", []).append(pid)

    # ---------------------------------------------------------- aliases
    def alias(self, mid, alias, gloss="", verdict=""):
        """A stable alternative name/cue for a memory, with its own embedding row."""
        avec = self.emb.encode([alias], "cue")[0] if self.emb else None
        with self._txn() as idx:
            if mid not in idx["m"]:
                raise KeyError(f"no memory {mid}")
            m = idx["m"][mid]
            a = {"text": alias, "gloss": gloss, "verdict": verdict, "kw": sorted(keywords(alias))}
            if avec is not None:
                if "vi" not in m:
                    raise ValueError(f"memory {mid} has no vector row")
                V = self._vectors()
                avi = len(V)
                with open(self._vec_path() + ".tmp", "wb") as f:
                    np.save(f, np.vstack([V, avec.astype(np.float16)]))
                os.replace(self._vec_path() + ".tmp", self._vec_path())
                m.setdefault("avi", []).append(avi)
                a["vi"] = avi
            m.setdefault("aliases", []).append(a)
            return a

    def aliases(self, mid):
        idx = self._load()
        if mid not in idx["m"]:
            raise KeyError(f"no memory {mid}")
        return idx["m"][mid].get("aliases", [])

    def resolve_alias(self, text):
        """Resolve an exact or uniquely closest alias; returns (mid, alias) or (None, None)."""
        idx = self._load()
        exact = []
        scored = []
        q = self.emb.encode([text], "cue")[0] if self.emb else None
        V = self._vectors().astype(np.float32) if q is not None else None
        for mid, m in idx["m"].items():
            for a in m.get("aliases", []):
                if a["text"].strip().lower() == text.strip().lower():
                    exact.append((mid, a))
                if q is not None and "vi" in a:
                    sim = float(V[a["vi"]] @ q)
                else:
                    sim = overlap(keywords(text), set(a["kw"]))
                scored.append((sim, mid, a))
        if exact:
            return exact[0]
        scored.sort(key=lambda x: x[0], reverse=True)
        if not scored or scored[0][0] < self.recall_min:
            return None, None
        if len(scored) > 1 and scored[0][0] - scored[1][0] < PRECISION_MARGIN:
            return None, None
        return scored[0][1], scored[0][2]

    # ---------------------------------------------------------- inheritance
    def inherit(self, parent_root, agent):
        """Copy selected long-term memories and lessons from a parent store as inherited context."""
        other = MemoryStore(parent_root, self.emb)
        count = 0
        for m in other.rows():
            if m["tier"] not in ("long", "lesson") or m.get("superseded_by"):
                continue
            text = other.read(m["id"])
            new = self.remember(text, max(0.5, m["strength"]), source=f"family:{agent}", parents=[m["id"]])
            with self._txn() as idx:
                idx["m"][new]["inherited_from"] = m["id"]
            count += 1
        return count

    def sensitive(self, text, weight=0.5):
        """Mark a theme as sensitive: matching future memories start with more importance."""
        vec = self.emb.encode([text], "memory")[0] if self.emb else None
        self.sensitivities.append((keywords(text), vec, weight))

    # ---------------------------------------------------------- reports
    def tensions_report(self):
        return self.open_tensions()

    def archive_report(self):
        return self.search_archive()

    def __len__(self):
        return len(self._load()["m"])

    def __repr__(self):
        return f"MemoryStore({self.root!r}, {len(self)} memories)"
