"""Celebrations: a small window with a GIF, for `fam did-i-do-that` and `fam celery-man`.

The window is a treat, never a requirement. It opens in a detached process, so the command returns at
once, and it is skipped quietly wherever nobody could see it: CI, an SSH session, a Linux box with no
display, or FAM_CELEBRATE=0. FAM_CELEBRATE=1 forces it on.

What it shows: the GIF you chose with `fam home-movies` (a local file or an https URL), else any GIF in
celebrate/local/ named after the celebration (git-ignored: your own clips go there), else one of the public
GIFs in LINKS (fetched on first use and cached; the repo stores links, never copies), else the original art
in celebrate/, which is also what shows when a GIF can't be fetched.

How it opens, best first: a Tk window (animated, sized to fit, always on top); a Chromium-family
browser in app mode (a small chromeless window); a new browser window. Only the standard library.

    python celebrate.py --window did-i-do-that --home ~/.family-matters     (what `show` runs, detached)
"""
import hashlib
import html
import json
import os
import pathlib
import random
import shutil
import subprocess
import sys
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ART = os.path.join(HERE, "celebrate")

KINDS = {
    "did-i-do-that": {"title": "Did I do that?", "art": "did-i-do-that.gif", "box": (420, 420), "close_after": 8},
    "celery-man": {"title": "Celery Man", "art": "celery-man.gif", "box": (240, 360), "close_after": 0},
}
# Public GIFs the windows link to by default (downloaded once on first use, then cached). The repo stores
# only these links, never copies. If none can be fetched (offline, a link went away), the original art shows.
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


def original_art(kind):
    return os.path.join(ART, KINDS[kind]["art"])


def default_art(kind, environ=None):
    """Your clips in celebrate/local/, else one of the default links (FAM_CELEBRATE_LINKS=0 turns those off),
    else the original art."""
    e = os.environ if environ is None else environ
    clips = own_clips(kind)
    if clips:
        return random.choice(clips)
    if LINKS.get(kind) and (e.get("FAM_CELEBRATE_LINKS") or "1").strip().lower() not in OFF:
        return random.choice(LINKS[kind])
    return original_art(kind)


def show(kind, home):
    """Open the celebration window in the background. Returns one line saying what happened; never raises."""
    try:
        kind = kind_name(kind)
        ok, why = window_ok()
        if not ok:
            return f"(no window: {why})"
        py = sys.executable or "python3"
        args = [py, os.path.abspath(__file__), "--window", kind, "--home", home]
        opts = dict(stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, close_fds=True)
        if os.name == "nt":
            quiet = os.path.join(os.path.dirname(py), "pythonw.exe")    # no console window flashing up
            if os.path.exists(quiet):
                args[0] = quiet
            opts["creationflags"] = 0x00000008 | 0x00000200             # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
        else:
            opts["start_new_session"] = True                            # outlives the command and Claude's Bash call
        subprocess.Popen(args, **opts)
        return "(a window just opened)"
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


def _tk_window(kind, path):
    import tkinter as tk
    spec = KINDS[kind]
    root = tk.Tk()
    root.title(spec["title"])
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
    label = tk.Label(root, image=frames[0], borderwidth=0, background="black", cursor="hand2")
    label.pack()
    root.resizable(False, False)
    x = (root.winfo_screenwidth() - w) // 2
    y = max(40, root.winfo_screenheight() // 5)
    root.geometry(f"{w}x{h}+{x}+{y}")
    root.attributes("-topmost", True)
    root.lift()
    try:
        root.focus_force()
    except tk.TclError:
        pass
    for ev in ("<Button-1>", "<Escape>", "<Return>", "<space>"):
        root.bind(ev, lambda _e: root.destroy())

    def step(n=0):
        label.configure(image=frames[n % len(frames)])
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
    if not is_url(source):
        source = pathlib.Path(os.path.abspath(source)).as_uri()
    page = f"""<!DOCTYPE html><html><head><meta charset="utf-8"><title>{html.escape(spec["title"])}</title>
<style>html,body{{margin:0;height:100%;background:#000;display:flex;align-items:center;justify-content:center;
overflow:hidden;cursor:pointer}}img{{max-width:{w}px;max-height:{h}px;width:auto;height:auto}}</style></head>
<body onclick="window.close()"><img src="{html.escape(source)}" alt="{html.escape(spec["title"])}">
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


def window(kind, home):
    kind = kind_name(kind)
    source = source_for(kind, home)
    if is_url(source):
        local = _cached(source, home)
        if local is None and source in LINKS.get(kind, []):       # a default link: try one more before giving up
            spare = [u for u in LINKS[kind] if u != source]
            local = _cached(random.choice(spare), home) if spare else None
    else:
        local = source if os.path.exists(source) else None
    local = local or original_art(kind)                           # offline, a dead link, or a missing file
    try:
        _tk_window(kind, local)
    except Exception:
        _browser_window(kind, local, home)


if __name__ == "__main__":
    a = sys.argv[1:]
    if len(a) == 4 and a[0] == "--window" and a[2] == "--home":
        try:
            window(a[1], a[3])
        except Exception:
            pass                                                        # nobody is watching this process
    else:
        print(__doc__)
