"""Celebrations: a small window with a GIF, for `fam did-i-do-that` and `fam celery-man`.

The window is a treat, never a requirement. It opens in a detached process, so the command returns at
once, and it is skipped quietly wherever nobody could see it: CI, an SSH session, a Linux box with no
display, or FAM_CELEBRATE=0. FAM_CELEBRATE=1 forces it on.

What it shows: the GIF you chose with `fam home-movies` (a local file or an https URL), else any GIF in
celebrate/local/ named after the celebration (git-ignored: your own clips go there), else one of the public
GIFs in LINKS (fetched on first use and cached; the repo stores links, never copies). When no GIF can be had
(offline, a dead link), the window shows a title card instead.

How it opens, best first: a Tk window (animated, sized to fit, always on top); a Chromium-family
browser in app mode (a small chromeless window); a new browser window. Only the standard library.

    python celebrate.py --window did-i-do-that --home ~/.family-matters [--count 20]   (what `show` runs, detached)
    python celebrate.py --prompt --home ~/.family-matters    UserPromptSubmit hook: "computer, load up Celery Man"
"""
import hashlib
import html
import json
import os
import pathlib
import random
import re
import shutil
import subprocess
import sys
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ART = os.path.join(HERE, "celebrate")

KINDS = {
    "did-i-do-that": {"title": "Did I do that?", "box": (420, 420), "close_after": 8},
    "celery-man": {"title": "Celery Man", "box": (240, 360), "close_after": 20},
}
# Public GIFs the windows link to by default (downloaded once on first use, then cached). The repo stores
# only these links, never copies. If none can be fetched (offline, a link went away), a title card shows.
LINKS = {
    "did-i-do-that": [
        "https://tvovermind.com/wp-content/uploads/2012/11/steve-urkel-gif-15.gif",
        "https://media.giphy.com/media/3o6ozqsBFj3hSL95Go/giphy.gif",
        "https://media.giphy.com/media/DzzdoIlW38Ody/giphy.gif",
        "https://media.giphy.com/media/lflKHYkWqF33y/giphy.gif",
    ],
    "celery-man": [
        "https://media.tenor.com/gQBM94Hh9CsAAAAM/dance-dancing.gif",
        "https://media.tenor.com/1iOUXZFLpBgAAAAM/dance-dancing.gif",
        "https://i.gifer.com/origin/a6/a66e2cfa32ed09b76eb55bc7a446c518_w200.gif",
        "https://media.tenor.com/-jwpqNtyGDMAAAAM/paul-rudd-dancing.gif",
    ],
}
NICKNAMES = {"urkel": "did-i-do-that", "did_i_do_that": "did-i-do-that", "celery": "celery-man",
             "celery_man": "celery-man"}
OFF = ("0", "off", "false", "no", "never")
ON = ("1", "on", "true", "yes", "always", "force")


def kind_name(which):
    k = (which or "").strip().lower()
    k = NICKNAMES.get(k, k)
    if k not in KINDS:
        raise ValueError(f"unknown celebration {which!r}: use {' or '.join(KINDS)}")
    return k


def window_ok(environ=None, platform=None):
    """(True, "") when a window could be seen by someone, else (False, why). Never raises."""
    e = os.environ if environ is None else environ
    p = platform or sys.platform
    setting = (e.get("FAM_CELEBRATE") or e.get("ENSEMBLE_CELEBRATE") or "").strip().lower()
    if setting in OFF:
        return False, "celebrations are off (FAM_CELEBRATE=0)"
    if setting in ON:
        return True, ""
    if e.get("CI"):
        return False, "running in CI"
    ssh = any(e.get(k) for k in ("SSH_CONNECTION", "SSH_CLIENT", "SSH_TTY"))
    if p == "darwin" or p.startswith("win"):
        if ssh:
            return False, "an SSH session (the window would open on the other machine's screen)"
        return True, ""
    if not (e.get("DISPLAY") or e.get("WAYLAND_DISPLAY")):        # Linux, BSD: X11 forwarding counts as a display
        return False, "no display"
    return True, ""


def config_path(home):
    return os.path.join(home, "celebrate.json")


def load_config(home):
    try:
        with open(config_path(home)) as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_config(home, data):
    os.makedirs(home, exist_ok=True)
    with open(config_path(home), "w") as f:
        json.dump(data, f, indent=2)


def is_url(source):
    return source.startswith(("https://", "http://"))


def sources(kind, home):
    """The GIFs chosen with `fam home-movies` for a celebration (one or several)."""
    chosen = load_config(home).get(kind) or []
    return [chosen] if isinstance(chosen, str) else [c for c in chosen if isinstance(c, str)]


def source_for(kind, home, environ=None):
    """The GIF to show: FAM_<KIND>_GIF, then `fam home-movies` (one at random when there are several),
    then our own art."""
    e = os.environ if environ is None else environ
    env_key = "FAM_" + kind.upper().replace("-", "_") + "_GIF"
    chosen = e.get(env_key) or (random.choice(sources(kind, home)) if sources(kind, home) else "")
    return chosen or default_art(kind, e)


def own_clips(kind):
    """GIFs dropped into celebrate/local/ named after the celebration (celery-man-2.gif, ...). That folder
    is git-ignored: it is where your own clips go, and they become the default without any setup."""
    folder = os.path.join(ART, "local")
    try:
        return sorted(os.path.join(folder, f) for f in os.listdir(folder)
                      if f.lower().endswith(".gif") and f.lower().startswith(kind))
    except OSError:
        return []


def default_art(kind, environ=None):
    """Your clips in celebrate/local/, else one of the default links (FAM_CELEBRATE_LINKS=0 turns those off).
    "" when there is neither: the window shows a title card."""
    e = os.environ if environ is None else environ
    clips = own_clips(kind)
    if clips:
        return random.choice(clips)
    if LINKS.get(kind) and (e.get("FAM_CELEBRATE_LINKS") or "1").strip().lower() not in OFF:
        return random.choice(LINKS[kind])
    return ""


def show(kind, home, count=1):
    """Open the celebration window (count > 1: a cascade of them) in the background. Returns one line saying
    what happened; never raises."""
    try:
        kind = kind_name(kind)
        ok, why = window_ok()
        if not ok:
            return f"(no window: {why})"
        py = sys.executable or "python3"
        count = max(1, min(int(count), 40))
        args = [py, os.path.abspath(__file__), "--window", kind, "--home", home, "--count", str(count)]
        opts = dict(stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, close_fds=True)
        if os.name == "nt":
            quiet = os.path.join(os.path.dirname(py), "pythonw.exe")    # no console window flashing up
            if os.path.exists(quiet):
                args[0] = quiet
            opts["creationflags"] = 0x00000008 | 0x00000200             # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
        else:
            opts["start_new_session"] = True                            # outlives the command and Claude's Bash call
        subprocess.Popen(args, **opts)
        return "(a window just opened)" if count == 1 else f"({count} windows are loading)"
    except Exception as err:                                            # a celebration must never fail a command
        return f"(no window: {type(err).__name__}: {err})"


# ------------------------------------------------------------------ the window process

def _cached(url, home):
    """Download a GIF URL once into home/celebrate-cache; the cached path, or None."""
    folder = os.path.join(home, "celebrate-cache")
    path = os.path.join(folder, hashlib.sha256(url.encode()).hexdigest()[:16] + ".gif")
    if os.path.exists(path):
        return path
    try:
        os.makedirs(folder, exist_ok=True)
        req = urllib.request.Request(url, headers={"User-Agent": "family-matters"})
        with urllib.request.urlopen(req, timeout=10) as r:
            data = r.read(20_000_000)
        if not data.startswith(b"GIF8"):
            return None
        with open(path, "wb") as f:
            f.write(data)
        return path
    except Exception:
        return None


def gif_delays(path):
    """Per-frame delays in ms, read from the GIF's graphic control extensions (Tk can't tell us)."""
    try:
        with open(path, "rb") as f:
            data = f.read()
    except OSError:
        return []
    out, i = [], data.find(b"\x21\xf9\x04")
    while i != -1:
        delay = int.from_bytes(data[i + 4:i + 6], "little") * 10
        out.append(delay if delay >= 20 else 100)                       # browsers treat 0-10 as 100 ms too
        i = data.find(b"\x21\xf9\x04", i + 8)
    return out


CARD = (360, 200)


def _tk_window(kind, path, count=1):
    """The window (count > 1: a cascade of them) playing the GIF at path, or a title card when path is None."""
    import tkinter as tk
    spec = KINDS[kind]
    root = tk.Tk()
    frames, delays = [], [100]
    if path:
        frames = []
        while True:
            try:
                frames.append(tk.PhotoImage(master=root, file=path, format=f"gif -index {len(frames)}"))
            except tk.TclError:
                break
            if len(frames) > 600:
                break
        if not frames:
            root.destroy()
            raise ValueError("not a GIF Tk can read")
        w, h = frames[0].width(), frames[0].height()
        whole = [frames[0]]                    # most GIFs store later frames as patches: paint each over the last
        for fr in frames[1:]:
            img = tk.PhotoImage(master=root, width=w, height=h)
            img.tk.call(img, "copy", whole[-1])
            img.tk.call(img, "copy", fr, "-compositingrule", "overlay")
            whole.append(img)
        frames = whole
        bw, bh = spec["box"]
        shrink = max(1, -(-w // bw), -(-h // bh))                           # integer subsample to fit the box
        if shrink > 1:
            frames = [fr.subsample(shrink) for fr in frames]
            w, h = frames[0].width(), frames[0].height()
        delays = gif_delays(path) or [100]
    else:                                  # nothing to show (offline, a dead link): a title card instead
        w, h = CARD
    sw, sh = root.winfo_screenwidth(), root.winfo_screenheight()
    dx, dy = (28, 22) if count > 1 else (0, 0)                          # a cascade, each window a step down-right
    x0 = max(0, (sw - w - dx * (count - 1)) // 2)
    y0 = max(20, (sh - h - dy * (count - 1)) // 2) if count > 1 else max(40, sh // 5)
    labels = []

    def open_one(i):
        win = root if i == 0 else tk.Toplevel(root)
        win.title(spec["title"])
        if frames:
            label = tk.Label(win, image=frames[0], borderwidth=0, background="black", cursor="hand2")
            label.pack()
            labels.append(label)
        else:
            card = tk.Frame(win, width=w, height=h, background="#1F2A44", cursor="hand2")
            card.pack_propagate(False)
            card.pack()
            tk.Label(card, text=spec["title"], font=("Georgia", 26, "bold italic"), foreground="#F6C448",
                     background="#1F2A44").pack(expand=True)
        win.resizable(False, False)
        win.geometry(f"{w}x{h}+{x0 + dx * i}+{y0 + dy * i}")
        win.attributes("-topmost", True)
        win.lift()
        win.bind("<Button-1>", lambda _e: win.destroy() if win is not root else root.withdraw())
        for ev in ("<Escape>", "<Return>", "<space>"):                  # keys close the whole cascade
            win.bind(ev, lambda _e: root.destroy())

    open_one(0)
    try:
        root.focus_force()
    except tk.TclError:
        pass
    for i in range(1, count):
        root.after(150 * i, open_one, i)                                 # loading... loading... loading

    def step(n=0):
        if not frames:
            return
        for label in labels:
            try:
                label.configure(image=frames[n % len(frames)])
            except tk.TclError:                                         # that window was closed
                pass
        root.after(delays[n % len(delays)], step, n + 1)
    step()
    if spec["close_after"]:
        root.after(spec["close_after"] * 1000, root.destroy)
    root.mainloop()


def _browsers():
    """Chromium-family browsers that can open a small app-mode window."""
    found = []
    if sys.platform == "darwin":
        for app in ("Google Chrome", "Microsoft Edge", "Brave Browser", "Chromium", "Arc"):
            exe = f"/Applications/{app}.app/Contents/MacOS/{app}"
            if os.path.exists(exe):
                found.append(exe)
    elif os.name == "nt":
        roots = [os.environ.get(k, "") for k in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA")]
        for rel in (r"Google\Chrome\Application\chrome.exe", r"Microsoft\Edge\Application\msedge.exe",
                    r"BraveSoftware\Brave-Browser\Application\brave.exe"):
            for r in roots:
                if r and os.path.exists(os.path.join(r, rel)):
                    found.append(os.path.join(r, rel))
    for name in ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "microsoft-edge",
                 "brave-browser", "chrome", "msedge"):
        exe = shutil.which(name)
        if exe:
            found.append(exe)
    return found


def _browser_window(kind, source, home):
    spec = KINDS[kind]
    w, h = spec["box"]
    if source and not is_url(source):
        source = pathlib.Path(os.path.abspath(source)).as_uri()
    shown = (f'<img src="{html.escape(source)}" alt="{html.escape(spec["title"])}">' if source else
             f'<i style="font:bold italic 30px Georgia,serif;color:#F6C448">{html.escape(spec["title"])}</i>')
    page = f"""<!DOCTYPE html><html><head><meta charset="utf-8"><title>{html.escape(spec["title"])}</title>
<style>html,body{{margin:0;height:100%;background:{"#000" if source else "#1F2A44"};display:flex;align-items:center;justify-content:center;
overflow:hidden;cursor:pointer}}img{{max-width:{w}px;max-height:{h}px;width:auto;height:auto}}</style></head>
<body onclick="window.close()">{shown}
<script>try{{window.resizeTo({w + 16},{h + 60})}}catch(e){{}}
document.onkeydown=function(){{window.close()}};
{f"setTimeout(function(){{window.close()}},{spec['close_after'] * 1000});" if spec["close_after"] else ""}</script>
</body></html>"""
    folder = os.path.join(home, "celebrate-cache")
    os.makedirs(folder, exist_ok=True)
    page_path = os.path.join(folder, kind + ".html")
    with open(page_path, "w") as f:
        f.write(page)
    url = pathlib.Path(os.path.abspath(page_path)).as_uri()
    for exe in _browsers():
        try:
            subprocess.Popen([exe, f"--app={url}", f"--window-size={w + 16},{h + 60}", "--new-window"],
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return
        except OSError:
            continue
    import webbrowser
    webbrowser.open(url, new=1)


def window(kind, home, count=1):
    kind = kind_name(kind)
    source = source_for(kind, home)
    if is_url(source):
        local = _cached(source, home)
        if local is None and source in LINKS.get(kind, []):       # a default link: try one more before giving up
            spare = [u for u in LINKS[kind] if u != source]
            local = _cached(random.choice(spare), home) if spare else None
    else:
        local = source if source and os.path.exists(source) else None
    try:                                                          # no GIF (offline, a dead link): a title card
        _tk_window(kind, local, count)
    except Exception:
        _browser_window(kind, local, home)


# ------------------------------------------------------------------ "computer, load up Celery Man"

CELERY_PROMPT = re.compile(r"\bcomputer\b.*\bcelery[\s-]*man\b|\bload(?:ing)?\s+up\s+(?:the\s+)?celery[\s-]*man\b",
                           re.IGNORECASE | re.DOTALL)
CASCADE = 20


def on_prompt(raw, home):
    """The UserPromptSubmit hook: when the user asks the computer to load up Celery Man, a cascade of
    windows opens. Returns the context line for Claude ("" for every other prompt)."""
    try:
        prompt = json.loads(raw or "{}").get("prompt") or ""
    except (ValueError, AttributeError):
        return ""
    if not isinstance(prompt, str) or not CELERY_PROMPT.search(prompt):
        return ""
    shown = show("celery-man", home, CASCADE)
    return (f"Family Matters: the user asked the computer to load up Celery Man {shown}. Answer in one short line, "
            f"in character as that computer (for example \"Celery Man, loaded.\"), and do nothing else for this request.")


def _arg(a, name, default=None):
    return a[a.index(name) + 1] if name in a and a.index(name) + 1 < len(a) else default


if __name__ == "__main__":
    a = sys.argv[1:]
    home = _arg(a, "--home") or os.path.expanduser(os.environ.get("FAM_HOME") or "~/.family-matters")
    if a[:1] == ["--window"] and len(a) >= 2:
        try:
            window(a[1], home, int(_arg(a, "--count", "1")))
        except Exception:
            pass                                                        # nobody is watching this process
    elif a[:1] == ["--prompt"]:
        try:
            line = on_prompt(sys.stdin.read() if not sys.stdin.isatty() else "", home)
            if line:
                print(line)
        except Exception:
            pass                                                        # never get in the way of a prompt
    else:
        print(__doc__)
