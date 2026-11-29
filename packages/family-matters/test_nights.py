"""Two-tier nights and the everyday workflow commands: fam sleep (Dreams only), fam sleep --full
(probes and excursions), --poetry (opt-in), sleep-apply (all or nothing), batch, inspect, pin,
forget and restore. Run: python3 test_nights.py"""
import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
FAM = [sys.executable, os.path.join(HERE, "fam.py")]
FACTS = ["the cup is 240 ml (US nutrition labeling)", "quantities print as kitchen fractions down to eighths",
         "bad input raises RecipeError", "grams are always shown as whole grams",
         "under 1/8 tsp prints 'a pinch'"]


def run(args, home, stdin=None, cwd=None, env_extra=None):
    env = dict(os.environ, FAM_HOME=home, FAM_PROJECT="proj", PYTHONWARNINGS="ignore", **(env_extra or {}))
    r = subprocess.run(FAM + args, input=stdin, capture_output=True, text=True, env=env, cwd=cwd, timeout=120)
    return r.returncode, r.stdout.strip()


def home_with_facts():
    h = tempfile.mkdtemp()
    for t in FACTS:
        run(["never-forget", t], h)
    return h


def snapshot(home):
    """Every file under the home, by path and content: to show a failed apply changed nothing."""
    out = {}
    for d, _, files in os.walk(home):
        for f in files:
            with open(os.path.join(d, f), "rb") as fh:
                out[os.path.relpath(os.path.join(d, f), home)] = fh.read()
    return out


def pair_answer(ws, op="reinforce"):
    p = ws["dreams"]["pairs"][0]
    return {"a": p["a"]["id"], "b": p["b"]["id"], "op": op, "score": 0.8,
            "insight": "the fraction and pinch rules decide together" if op == "tension" else None}


def test_default_night_is_dreams_only():
    h = home_with_facts()
    code, out = run(["sleep"], h)
    ws = json.loads(out)
    assert code == 0 and ws["mode"] == "consolidation" and set(ws) >= {"dreams"}
    assert not {"probes", "excursions", "poems"} & set(ws)
    code, out = run(["sleep", "--poetry"], h)
    assert code == 1 and "requires --full" in out
    return "fam sleep offers only dream pairs; --poetry without --full is refused"


def test_full_night_offers_capped_probes_and_excursions_and_poetry_only_on_request():
    h = home_with_facts()
    ws = json.loads(run(["sleep", "--full"], h)[1])
    assert ws["mode"] == "full" and "poems" not in ws
    assert 1 <= len(ws["probes"]["candidates"]) <= 2 and 1 <= len(ws["excursions"]["seeds"]) <= 2
    ws = json.loads(run(["sleep", "--full", "--poetry"], h)[1])
    assert "poems" in ws and len(ws["poems"]["pairs"]) <= 2
    ws = json.loads(run(["sleep", "--full"], h, env_extra={"FAM_POETRY": "1"})[1])
    assert "poems" in ws
    return "full nights: at most 2 probes and 2 excursions; poems only with --poetry or FAM_POETRY=1"


def test_sleep_apply_is_all_or_nothing():
    h, cwd = home_with_facts(), tempfile.mkdtemp()
    ws = json.loads(run(["sleep", "--full"], h, cwd=cwd)[1])
    good_probe = ws["probes"]["candidates"][0]["memory"]
    answer = os.path.join(cwd, ".fam-answer.json")

    def apply(data):
        with open(answer, "w") as f:
            json.dump(data, f)
        return run(["sleep-apply", "--file", ".fam-answer.json"], h, cwd=cwd)

    before = snapshot(h)
    code, out = apply({"dreams": [pair_answer(ws)], "probes": [{"memory": "m99999", "finding": "x"}], "excursions": []})
    assert code == 1 and "not offered" in out and snapshot(h) == before, out
    code, out = apply({"dreams": [pair_answer(ws)], "probes": [], "excursions": [123]})   # fails mid-apply
    assert code == 1 and snapshot(h) == before and os.path.exists(answer), out
    code, out = apply({"dreams": [pair_answer(ws, "tension")],
                       "probes": [{"memory": good_probe, "question": "still true?", "status": "stale",
                                   "finding": "the code now says otherwise", "evidence": "units.py:12"}],
                       "excursions": []})
    assert code == 0 and out.startswith("night complete (full)") and "tension:" in out, out
    assert f"revise-history {good_probe}" in out and not os.path.exists(answer)
    assert "[probe stale]" not in run(["gossip"], h)[1]          # probe findings stay out of the briefing
    code, out = apply({"dreams": []})
    assert code == 1 and "nothing pending" in out
    return "a bad probe or a failing section leaves every file as it was; the fixed answer then applies once"


def test_consolidation_night_refuses_full_night_sections():
    h, cwd = home_with_facts(), tempfile.mkdtemp()
    ws = json.loads(run(["sleep"], h, cwd=cwd)[1])
    code, out = run(["sleep-apply", json.dumps({"dreams": [pair_answer(ws)],
                                                "excursions": [{"seed": "x"}]})], h, cwd=cwd)
    assert code == 1 and "not part of this night" in out
    code, out = run(["sleep-apply", json.dumps({"dreams": [pair_answer(ws)]})], h, cwd=cwd)
    assert code == 0 and out.startswith("night complete (consolidation)"), out
    return "a quick night applies dreams and refuses excursions it never offered"


def test_batch_runs_everyday_operations_in_one_call():
    h = home_with_facts()
    code, out = run(["batch", json.dumps([{"op": "save", "text": "meal plans start on Monday"},
                                          {"op": "cite", "memory_id": "m00001"},
                                          {"op": "inspect", "memory_id": "m00001"}])], h)
    res = json.loads(out)
    assert code == 0 and res["ok"] and [r["op"] for r in res["results"]] == ["save", "cite", "inspect"]
    assert json.loads(res["results"][2]["result"])["uses"] >= 1
    code, out = run(["batch", json.dumps([{"op": "save", "text": "zebra stripes on the logo"}, {"op": "fly", "memory_id": "m1"}])], h)
    assert code == 1 and "unsupported op" in out
    assert "meal plans" in run(["bring-up", "meal plans monday"], h)[1]
    assert "zebra" not in run(["gossip"], h)[1]                   # refused whole: nothing ran
    return "save, cite and inspect in one JSON call; a batch with a bad op is refused before anything runs"


def test_pin_forget_and_restore():
    h = home_with_facts()
    assert run(["pin", "m00002"], h)[1].startswith("pinned m00002")
    info = json.loads(run(["inspect", "m00002"], h)[1])
    assert info["pinned"] and info["why"] == "pinned by the user"
    assert run(["unpin", "m00002"], h)[1].startswith("unpinned m00002")
    code, out = run(["forget", "m00003"], h)
    assert code == 0 and "forgot m00003" in out and "m00003" not in run(["gossip"], h)[1]
    code, out = run(["restore", "m00003"], h)
    assert code == 0 and "restored m00003 as m0" in out
    assert "RecipeError" in run(["bring-up", "bad input RecipeError"], h)[1]
    return "pin shows in inspect; forget archives (off the briefing); restore brings it back as a new memory"


def test_probes_pick_what_is_least_likely_to_hold():
    """bench2: 4 of 6 probes restated memories that held. Probes now prefer memories that name code a
    probe can check and were never relied on, and skip memories a night already probed."""
    h = tempfile.mkdtemp()
    run(["never-forget", "we like tidy output"], h)                                   # m00001: nothing to check
    run(["never-forget", "parse_line() raises RecipeError for a quantity with no name"], h)   # m00002
    run(["never-forget", "units.py keeps the cup at 240 ml"], h)                     # m00003
    run(["told-you-so", "m00003"], h)
    first = [c["memory"] for c in json.loads(run(["probe-candidates"], h)[1])["candidates"]]
    assert first[0] == "m00002" and "m00001" not in first, first
    run(["probe-apply", json.dumps([{"memory": "m00002", "question": "q", "status": "holds", "finding": "still raised"}])], h)
    again = [c["memory"] for c in json.loads(run(["probe-candidates"], h)[1])["candidates"]]
    assert "m00002" not in again and again[0] == "m00003", again
    return f"checkable and never-relied-on first ({first}); once probed, a memory waits ({again})"


if __name__ == "__main__":
    tests = [v for k, v in list(globals().items()) if k.startswith("test_")]
    failed = 0
    for t in tests:
        try:
            print(f"PASS {t.__name__}\n      {t()}")
        except Exception as err:
            failed += 1
            print(f"FAIL {t.__name__}: {type(err).__name__}: {err}")
    print(f"\n{len(tests) - failed}/{len(tests)} passed")
    sys.exit(1 if failed else 0)
