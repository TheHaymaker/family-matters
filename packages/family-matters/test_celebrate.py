"""Did I do that? and Celery Man: the correction flow, the GIF choice, and windows that stay quiet with no screen.
Run: python3 -m pytest test_celebrate.py"""
import json
import os
import shutil
import subprocess
import sys
import tempfile

import celebrate

HERE = os.path.dirname(os.path.abspath(__file__))
FAM = [sys.executable, os.path.join(HERE, "fam.py")]
HEADLESS = {"FAM_CELEBRATE": "", "DISPLAY": "", "WAYLAND_DISPLAY": "", "CI": "", "SSH_CONNECTION": "",
            "SSH_CLIENT": "", "SSH_TTY": ""}


def run(args, home, **env_extra):
    env = dict(os.environ, FAM_HOME=home, FAM_PROJECT="proj", PYTHONWARNINGS="ignore", **HEADLESS)
    env.update(env_extra)
    r = subprocess.run(FAM + args, capture_output=True, text=True, env=env, timeout=120)
    return r.returncode, r.stdout.strip()


def test_windows_only_where_someone_can_see_them():
    ok = lambda e, p: celebrate.window_ok(e, p)[0]                      # noqa: E731
    assert ok({}, "darwin") and ok({}, "win32")
    assert not ok({}, "linux") and ok({"DISPLAY": ":0"}, "linux") and ok({"WAYLAND_DISPLAY": "wayland-0"}, "linux")
    assert not ok({"SSH_CONNECTION": "1.2.3.4 5 6.7.8.9 22"}, "darwin")
    assert ok({"SSH_CONNECTION": "x", "DISPLAY": "localhost:10.0"}, "linux")      # X11 forwarding reaches the user
    assert not ok({"CI": "true", "DISPLAY": ":0"}, "linux")
    assert not ok({"FAM_CELEBRATE": "0"}, "darwin") and ok({"FAM_CELEBRATE": "1", "CI": "1"}, "linux")


def test_the_four_kinds_fix_memory_and_are_logged():
    h = tempfile.mkdtemp()
    run(["never-forget", "Quantities show as decimals"], h)
    run(["never-forget", "Errors raise RecipeError, never ValueError"], h)
    run(["never-forget", "The API key lives in the repo"], h)
    code, out = run(["did-i-do-that", "printed 0.33 cups", "--memory-id", "m00001",
                     "--correction", "Quantities show as fractions"], h)
    assert code == 0 and "(outdated, moment #1" in out and "replacing m00001" in out, out
    assert "it opens when a memory catches a mistake, or with --celebrate" in out, out
    code, out = run(["did-i-do-that", "a memory stopped a ValueError", "--memory-id", "m00002"], h)
    assert code == 0 and "(caught, moment #2" in out, out
    code, out = run(["did-i-do-that", "that was never true", "--kind", "wrong", "--memory-id", "m00003"], h)
    assert code == 0 and "forgot m00003" in out, out
    code, out = run(["correct", "nobody wrote this down", "--correction", "Oven temperatures are Celsius"], h)
    assert code == 0 and "(missing, moment #4" in out, out
    briefing = run(["gossip"], h)[1]
    assert "fractions" in briefing and "Celsius" in briefing and "decimals" not in briefing and "API key" not in briefing
    log = os.path.join(h, "projects", "proj", "state", "did-i-do-that.jsonl")
    with open(log) as f:
        moments = [json.loads(line) for line in f]
    assert [m["kind"] for m in moments] == ["outdated", "caught", "wrong", "missing"]
    assert moments[0]["new_id"] == "m00004" and moments[1]["memory_id"] == "m00002"


def test_nothing_changes_on_a_bad_call():
    h = tempfile.mkdtemp()
    run(["never-forget", "Quantities show as decimals"], h)
    assert run(["did-i-do-that", "x"], h)[0] == 1                                     # nothing to fix
    assert run(["did-i-do-that", "x", "--memory-id", "m00099", "--correction", "y"], h)[0] == 1   # no such memory
    assert run(["did-i-do-that", "x", "--kind", "missing"], h)[0] == 1                # missing needs a correction
    assert run(["did-i-do-that", "x", "--kind", "caught", "--memory-id", "m00001", "--correction", "y"], h)[0] == 1
    assert run(["gossip"], h)[1].count("m0000") == 1
    assert not os.path.exists(os.path.join(h, "projects", "proj", "state", "did-i-do-that.jsonl"))


def test_celery_man_and_home_movies():
    h, art = tempfile.mkdtemp(), tempfile.mkdtemp()
    code, out = run(["celery-man"], h)
    assert code == 0 and out == "Celery Man, loaded. (no window: no display)", out
    assert "(no window: celebrations are off" in run(["give-me-celery-man"], h, FAM_CELEBRATE="0")[1]
    gif, txt = os.path.join(art, "mine.gif"), os.path.join(art, "notes.txt")
    with open(gif, "wb") as f:
        f.write(b"GIF89a" + b"\0" * 20)
    with open(txt, "w") as f:
        f.write("not a gif")
    assert run(["home-movies", "urkel", gif], h)[0] == 0
    assert run(["home-movies", "celery-man", txt], h)[0] == 1
    assert run(["home-movies", "celery-man", "http://example.com/x.gif"], h)[0] == 1    # https only
    assert run(["home-movies", "celery-man", "https://example.com/x.gif"], h)[0] == 0
    listing = run(["home-movies"], h)[1]
    assert f"did-i-do-that: {gif}" in listing and "celery-man: https://example.com/x.gif" in listing
    other = os.path.join(art, "other.gif")
    shutil.copy(gif, other)
    assert "one of 2 at random" in run(["home-movies", "urkel", other, "--add"], h)[1]
    assert f"did-i-do-that: {gif}, {other}" in run(["home-movies"], h)[1]
    assert {celebrate.source_for("did-i-do-that", h, {}) for _ in range(40)} == {gif, other}
    run(["home-movies", "urkel", "--reset"], h)
    assert "did-i-do-that: one of 4 public GIFs" in run(["home-movies"], h)[1]
    assert "did-i-do-that: a title card" in run(["home-movies"], h, FAM_CELEBRATE_LINKS="0")[1]


def test_gif_timing_and_nicknames():
    gif = tempfile.mktemp(suffix=".gif")
    with open(gif, "wb") as f:
        f.write(b"GIF89a" + b"\0" * 7 + b"\x21\xf9\x04\x00\x05\x00\x00\x00" + b"\x21\xf9\x04\x00\x00\x00\x00\x00")
    assert celebrate.gif_delays(gif) == [50, 100]                       # 0 means "as fast as the viewer likes": 100 ms
    assert celebrate.kind_name("Urkel") == "did-i-do-that" and celebrate.kind_name("celery") == "celery-man"


def test_own_clips_in_the_local_folder_become_the_default(monkeypatch):
    art = tempfile.mkdtemp()
    os.makedirs(os.path.join(art, "local"))
    for name in ("celery-man-1.gif", "celery-man-2.gif", "did-i-do-that.gif", "notes.txt"):
        open(os.path.join(art, "local", name), "wb").close()
    monkeypatch.setattr(celebrate, "ART", art)
    picks = {os.path.basename(celebrate.source_for("celery-man", tempfile.mkdtemp(), {})) for _ in range(40)}
    assert picks == {"celery-man-1.gif", "celery-man-2.gif"}
    assert os.path.basename(celebrate.default_art("did-i-do-that", {})) == "did-i-do-that.gif"
    assert celebrate.own_clips("did-i-do-that") == [os.path.join(art, "local", "did-i-do-that.gif")]


def test_default_links_and_the_offline_fallback(monkeypatch):
    home = tempfile.mkdtemp()
    monkeypatch.setattr(celebrate, "ART", tempfile.mkdtemp())          # no clips of your own
    for kind, links in celebrate.LINKS.items():
        assert links and all(u.startswith("https://") and u.endswith(".gif") for u in links)
        assert {celebrate.source_for(kind, home, {}) for _ in range(60)} == set(links)
        assert celebrate.source_for(kind, home, {"FAM_CELEBRATE_LINKS": "0"}) == ""
    shown = []
    monkeypatch.setattr(celebrate, "_cached", lambda url, home: None)  # offline
    monkeypatch.setattr(celebrate, "_tk_window", lambda kind, path, count=1: shown.append((path, count)))
    celebrate.window("celery-man", home, 20)
    assert shown == [(None, 20)]                                       # offline: a title card, still 20 of them


def test_which_moments_open_a_window():
    h = tempfile.mkdtemp()
    run(["never-forget", "Quantities show as decimals"], h)
    run(["never-forget", "Errors raise RecipeError"], h)
    out = run(["did-i-do-that", "x", "--memory-id", "m00002"], h)[1]                 # caught: tries to celebrate
    assert "(no window: no display)" in out, out
    out = run(["did-i-do-that", "x", "--memory-id", "m00001", "--correction", "Fractions", "--celebrate"], h)[1]
    assert "(no window: no display)" in out, out
    out = run(["did-i-do-that", "x", "--correction", "Celsius ovens", "--celebrate", "--no-window"], h)[1]
    assert "(no window: --no-window)" in out, out


def test_citing_an_inherited_memory_brings_on_celery_man():
    h = tempfile.mkdtemp()
    run(["never-forget", "Our own rule"], h)
    env = dict(os.environ, FAM_HOME=h, FAM_PROJECT="proj", PYTHONWARNINGS="ignore", **HEADLESS)
    subprocess.run([sys.executable, "-c", "import fam; fam.player().memory.remember('Show grams as whole numbers', "
                    "0.5, source='family:s0001')"], cwd=HERE, env=env, check=True, capture_output=True)
    plain = run(["told-you-so", "m00001"], h)[1]
    assert "Celery Man" not in plain, plain
    out = run(["batch", '[{"op":"cite","memory_id":"m00002"},{"op":"cite","memory_id":"m00002"}]'], h)[1]
    results = [r["result"] for r in json.loads(out)["results"]]
    assert "give me Celery Man. (no window: no display)" in results[0], results
    assert "(already dancing)" in results[1], results                                 # one window per command


def test_computer_load_up_celery_man(monkeypatch):
    opened = []
    monkeypatch.setattr(celebrate, "show", lambda kind, home, count=1: opened.append((kind, count)) or "(ok)")
    for prompt in ("computer, load up celery man please", "Computer load up Celery Man", "COMPUTER: celery-man!",
                   "ok computer...\nload up celery man"):
        assert "Celery Man, loaded." in celebrate.on_prompt(json.dumps({"prompt": prompt}), "/tmp"), prompt
    for prompt in ("fix the celery parser", "the computer is slow", "add a celery man test fixture to the repo", ""):
        assert celebrate.on_prompt(json.dumps({"prompt": prompt}), "/tmp") == "", prompt
    assert celebrate.on_prompt("not json", "/tmp") == ""
    assert opened == [("celery-man", 20)] * 4


def test_the_prompt_hook_never_gets_in_the_way():
    env = dict(os.environ, PYTHONWARNINGS="ignore", **HEADLESS)
    hook = [sys.executable, os.path.join(HERE, "celebrate.py"), "--prompt", "--home", tempfile.mkdtemp()]
    r = subprocess.run(hook, input='{"prompt":"computer, load up celery man"}', capture_output=True, text=True, env=env)
    assert r.returncode == 0 and "(no window: no display)" in r.stdout, r
    r = subprocess.run(hook, input="garbage", capture_output=True, text=True, env=env)
    assert r.returncode == 0 and r.stdout == "", r
    code, out = run(["celery-man", "--count", "20"], tempfile.mkdtemp())
    assert code == 0 and "no window" in out, out


def test_cross_platform_single_window_and_escape_hatch():
    import py_compile, socket, threading
    # Celery Man stays open until dismissed with the single close escape hatch (no auto-close timeout)
    assert celebrate.KINDS["celery-man"]["close_after"] == 0
    assert celebrate.KINDS["did-i-do-that"]["close_after"] == 8
    # Linux GTK3 overlay script compiles cleanly on all platforms
    linux_helper = os.path.join(HERE, "celebrate_linux.py")
    assert os.path.exists(linux_helper)
    py_compile.compile(linux_helper, doraise=True)
    # macOS Swift helper source exists and hashes deterministically
    assert os.path.exists(os.path.join(HERE, "celebrate_mac.swift"))
    h = celebrate._mac_source_hash()
    assert h and len(h) == 8
    # Fast local GIF resolution returns cached path without network I/O
    home = tempfile.mkdtemp()
    art = tempfile.mkdtemp()
    gif = os.path.join(art, "dance.gif")
    with open(gif, "wb") as f:
        f.write(b"GIF89a" + b"\0" * 20)
    celebrate.save_config(home, {"celery-man": [gif]})
    assert celebrate._fast_local_gif("celery-man", home) == gif
    # UNIX socket warm-reuse payload transport (POSIX)
    if hasattr(socket, "AF_UNIX"):
        sock_path = os.path.join(home, "test.sock")
        received = []
        srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        srv.bind(sock_path)
        srv.listen(1)

        def accept_one():
            conn, _ = srv.accept()
            with conn:
                received.append(conn.recv(4096).decode("utf-8"))
            srv.close()

        t = threading.Thread(target=accept_one, daemon=True)
        t.start()
        payload = celebrate._mac_payload("celery-man", gif, 20)
        assert celebrate._mac_send(sock_path, payload) is True
        t.join(timeout=2)
        assert received and json.loads(received[0]) == payload
