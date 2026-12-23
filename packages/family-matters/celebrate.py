"""Celebrations: a small window with a GIF, for `fam did-i-do-that` and `fam celery-man`.

The window is a treat, never a requirement. It opens in a detached process, so the command returns at
once, and it is skipped quietly wherever nobody could see it: CI, an SSH session, a Linux box with no
display, or FAM_CELEBRATE=0. FAM_CELEBRATE=1 forces it on.

What it shows: the GIF you chose with `fam home-movies` (a local file or an https URL), else any GIF in
celebrate/local/ named after the celebration (git-ignored: your own clips go there), else one of the public
GIFs in LINKS (fetched on first use and cached; the repo stores links, never copies). When no GIF can be had
(offline, a dead link), the window shows a title card instead.

How it opens, best first:
- macOS: native AppKit/CoreAnimation single transparent overlay (`celebrate_mac.swift`, compiled once)
  with GPU-animated tiles and warm UNIX-socket process reuse (~2 ms repeat, ~0% CPU)
- Windows: single borderless Tk overlay using native DWM `-transparentcolor` transparency
- Linux: single RGBA composited GTK3 overlay (`celebrate_linux.py`, when PyGObject + compositor exist)
- Fallback everywhere: Tk windows, then a Chromium-family browser in app mode, then default browser.
Clicking any tile (or pressing Escape/Return/Space) closes the entire cascade in one action.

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
import socket
import subprocess
import sys
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ART = os.path.join(HERE, "celebrate")
_ACTIVE_HOME = None
_ACTIVE_OPTS = {}

KINDS = {
    "did-i-do-that": {"title": "Did I do that?", "box": (420, 420), "close_after": 8},
    "celery-man": {"title": "Celery Man", "box": (240, 360), "close_after": 0},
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


def _mac_source_path():
    p = os.path.join(HERE, "celebrate_mac.swift")
    return p if os.path.exists(p) else None


def _mac_source_hash():
    src = _mac_source_path()
    if not src:
        return None
    try:
        with open(src, "rb") as f:
            return hashlib.sha256(f.read()).hexdigest()[:8]
    except OSError:
        return None


def _mac_paths(home):
    h = _mac_source_hash()
    if not h:
        return None, None
    folder = os.path.join(home, "celebrate-cache")
    return os.path.join(folder, f"celebrate_mac-{h}"), os.path.join(folder, f"celebrate-{h}.sock")


def _mac_ensure_compiled(home):
    src = _mac_source_path()
    bin_path, _ = _mac_paths(home)
    if not src or not bin_path:
        return None
    if os.path.exists(bin_path) and os.access(bin_path, os.X_OK):
        return bin_path
    swiftc = shutil.which("swiftc")
    if not swiftc:
        return None
    os.makedirs(os.path.dirname(bin_path), exist_ok=True)
    tmp = f"{bin_path}.{os.getpid()}.tmp"
    try:
        r = subprocess.run([swiftc, "-O", src, "-o", tmp], capture_output=True, timeout=120)
        if r.returncode == 0 and os.path.exists(tmp):
            os.replace(tmp, bin_path)
            return bin_path
    except Exception:
        pass
    try:
        os.unlink(tmp)
    except OSError:
        pass
    return None


def _mac_send(sock_path, payload):
    if not sock_path or not os.path.exists(sock_path):
        return False
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        s.settimeout(0.25)
        s.connect(sock_path)
        s.sendall((json.dumps(payload) + "\n").encode("utf-8"))
        return True
    except OSError:
        return False
    finally:
        s.close()


def _fast_local_gif(kind, home):
    """Return a ready local GIF path (or '' for title card) without network I/O, or None if download is needed."""
    source = source_for(kind, home)
    if not source:
        return ""
    if is_url(source):
        path = os.path.join(home, "celebrate-cache", hashlib.sha256(source.encode()).hexdigest()[:16] + ".gif")
        return path if os.path.exists(path) else None
    return source if os.path.exists(source) else ""


def _all_local_gifs(kind, home, primary=None):
    """Return all locally ready/cached GIF paths for kind so multi-window collages mix clips like the sketch."""
    out = []
    if primary and os.path.exists(primary):
        out.append(primary)
    pool = sources(kind, home) or own_clips(kind) or (LINKS.get(kind, []) if default_art(kind) else [])
    for s in pool:
        if is_url(s):
            p = os.path.join(home, "celebrate-cache", hashlib.sha256(s.encode()).hexdigest()[:16] + ".gif")
        else:
            p = s
        if p and os.path.exists(p) and p not in out:
            out.append(p)
    return out


def _mac_payload(kind, local_path, count, gifs=None, message="", title=""):
    spec = KINDS[kind]
    w, h = spec["box"]
    gif_list = [p for p in (gifs or ([local_path] if local_path else [])) if p]
    return {"gif": local_path or "", "gifs": gif_list, "title": title or spec["title"], "w": w, "h": h,
            "count": count, "close_after": spec["close_after"], "message": message or ""}


def _mac_launch_detached(bin_path, sock_path, kind, local_path, count, gifs=None, message="", title=""):
    spec = KINDS[kind]
    w, h = spec["box"]
    gif_list = [p for p in (gifs or ([local_path] if local_path else [])) if p]
    args = [bin_path, "--daemon", sock_path, "\x1f".join(gif_list), title or spec["title"],
            str(w), str(h), str(count), str(spec["close_after"]), message or ""]
    subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL, close_fds=True, start_new_session=True)


def show(kind, home, count=1, message="", title=""):
    """Open the celebration window (count > 1: a Cinco 2.5 scattered collage) in the background. Returns one line
    saying what happened; never raises."""
    try:
        kind = kind_name(kind)
        ok, why = window_ok()
        if not ok:
            return f"(no window: {why})"
        count = max(1, min(int(count), 40))
        # Fast path on macOS: reuse warm native overlay via UNIX socket (~2 ms), or spawn compiled helper directly
        if sys.platform == "darwin":
            bin_path, sock_path = _mac_paths(home)
            local = _fast_local_gif(kind, home)
            if local is not None and sock_path:
                gifs = _all_local_gifs(kind, home, primary=local) if count > 1 else ([local] if local else [])
                payload = _mac_payload(kind, local, count, gifs=gifs, message=message, title=title)
                if _mac_send(sock_path, payload):
                    return "(a window just opened)" if count == 1 else f"({count} windows are loading)"
                if bin_path and os.path.exists(bin_path) and os.access(bin_path, os.X_OK):
                    _mac_launch_detached(bin_path, sock_path, kind, local, count, gifs=gifs, message=message, title=title)
                    return "(a window just opened)" if count == 1 else f"({count} windows are loading)"
        py = sys.executable or "python3"
        args = [py, os.path.abspath(__file__), "--window", kind, "--home", home, "--count", str(count)]
        if message:
            args += ["--message", message]
        if title:
            args += ["--title", title]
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


def _mac_window(kind, path, count, home):
    """macOS: single transparent GPU-composited Cinco 2.5 NSWindow overlay with warm UDS daemon reuse."""
    bin_path = _mac_ensure_compiled(home)
    _, sock_path = _mac_paths(home)
    if not bin_path or not sock_path:
        return False
    gifs = _all_local_gifs(kind, home, primary=path) if count > 1 else ([path] if path else [])
    msg = _ACTIVE_OPTS.get("message", "")
    title = _ACTIVE_OPTS.get("title", "")
    payload = _mac_payload(kind, path, count, gifs=gifs, message=msg, title=title)
    if _mac_send(sock_path, payload):
        return True
    _mac_launch_detached(bin_path, sock_path, kind, path, count, gifs=gifs, message=msg, title=title)
    return True


def _linux_gtk_window(kind, path, count, home=None):
    """Linux: single RGBA transparent Cinco 2.5 GTK3 overlay (X11 composited & Wayland). Returns False to fall back."""
    script = os.path.join(HERE, "celebrate_linux.py")
    if not os.path.exists(script):
        return False
    spec = KINDS[kind]
    w, h = spec["box"]
    gifs = _all_local_gifs(kind, home, primary=path) if (home and count > 1) else ([path] if path else [])
    msg = _ACTIVE_OPTS.get("message", "")
    title = _ACTIVE_OPTS.get("title", "") or spec["title"]
    candidates = []
    for exe in ("/usr/bin/python3", shutil.which("python3"), sys.executable):
        if exe and os.path.exists(exe) and exe not in candidates:
            candidates.append(exe)
    for py in candidates:
        try:
            r = subprocess.run(
                [py, script, "\x1f".join(gifs), title, str(w), str(h), str(count), str(spec["close_after"]), msg],
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
            if r.returncode == 0:
                return True
        except OSError:
            continue
    return False


def _decode_tk_frames(root, path, spec):
    """Decode and fit GIF frames for Tk, or return ([], [100], card_w, card_h) when path is None."""
    import tkinter as tk
    if not path:
        return [], [100], CARD[0], CARD[1]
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
    return frames, gif_delays(path) or [100], w, h


_CINCO_SLOTS = [
    (0.50, 0.28, False), (0.71, 0.48, True),  (0.30, 0.50, True),  (0.18, 0.42, True),
    (0.82, 0.38, True),  (0.45, 0.52, False), (0.28, 0.24, False), (0.72, 0.24, False),
    (0.58, 0.58, True),  (0.22, 0.64, False), (0.78, 0.64, False), (0.40, 0.22, True),
    (0.61, 0.28, True),  (0.34, 0.62, True),  (0.67, 0.60, True),  (0.50, 0.56, False),
    (0.20, 0.28, True),  (0.80, 0.50, True),  (0.38, 0.40, False), (0.62, 0.42, False),
]


def _win_tk_window(kind, path, count=1, home=None):
    """Windows: single borderless Cinco 2.5 Tk overlay using DWM `-transparentcolor` transparency."""
    import tkinter as tk
    spec = KINDS[kind]
    title_text = _ACTIVE_OPTS.get("title", "") or spec["title"]
    msg_text = _ACTIVE_OPTS.get("message", "") or "Yes, Paul."
    KEY = "#010203"
    root = tk.Tk()
    root.withdraw()
    root.overrideredirect(True)
    root.attributes("-topmost", True)
    root.attributes("-transparentcolor", KEY)
    root.configure(bg=KEY)

    gif_paths = _all_local_gifs(kind, home, primary=path) if (home and count > 1) else ([path] if path else [])
    clips = []
    for gp in gif_paths[:4]:
        try:
            fr, dl, gw, gh = _decode_tk_frames(root, gp, {"box": (260, 290)})
            if fr:
                clips.append((fr, dl, gw, gh))
        except Exception:
            pass
    if not clips and path:
        fr, dl, gw, gh = _decode_tk_frames(root, path, spec)
        if fr:
            clips.append((fr, dl, gw, gh))

    sw, sh = root.winfo_screenwidth(), root.winfo_screenheight()
    root.geometry(f"{sw}x{sh}+0+0")

    title_h = 22
    show_terminal = (count > 1) or bool(_ACTIVE_OPTS.get("message"))
    usable_h = max(260, sh - 210) if show_terminal else sh - 48
    tile_labels = []   # (label, clip_idx)
    tile_bars = []     # (bar, tlbl, b_left, b_dn, b_up)
    state = {"spawned": count, "four_d": 0}
    term_widgets = []

    def dismiss(_e=None):
        try:
            root.destroy()
        except tk.TclError:
            pass

    def bind_all(widget, fn):
        widget.bind("<Button-1>", fn)
        for child in widget.winfo_children():
            bind_all(child, fn)

    def make_cinco_box(x, y, w, h, title, active=True):
        # Black 1px outline -> raised #ccc bevel -> white/gray 22px titlebar + inset content
        frame = tk.Frame(root, width=w, height=h, bg="#000000", bd=0, cursor="hand2")
        frame.pack_propagate(False)
        frame.place(x=x, y=y)
        bevel = tk.Frame(frame, bg="#cccccc", relief="raised", bd=2)
        bevel.pack(fill="both", expand=True, padx=1, pady=1)

        bar_bg = "#ffffff" if active else "#cccccc"
        txt_fg = "#000000" if active else "#666666"
        bar = tk.Frame(bevel, height=title_h, bg=bar_bg)
        bar.pack(fill="x")
        bar.pack_propagate(False)
        tk.Frame(bevel, height=1, bg="#000000").pack(fill="x")

        b_left = tk.Label(bar, text="—", font=("Arial", 9, "bold"), fg="#000000", bg=bar_bg, width=3)
        b_left.pack(side="left", fill="y")
        tk.Frame(bar, width=1, bg="#888888").pack(side="left", fill="y")
        tlbl = tk.Label(bar, text=title, font=("Arial", 9), fg=txt_fg, bg=bar_bg, anchor="w", padx=6)
        tlbl.pack(side="left", fill="both", expand=True)
        tk.Frame(bar, width=1, bg="#888888").pack(side="left", fill="y")
        b_dn = tk.Label(bar, text="▼", font=("Arial", 7), fg="#000000", bg=bar_bg, width=3)
        b_dn.pack(side="left", fill="y")
        tk.Frame(bar, width=1, bg="#888888").pack(side="left", fill="y")
        b_up = tk.Label(bar, text="▲", font=("Arial", 7), fg="#000000", bg=bar_bg, width=3)
        b_up.pack(side="left", fill="y")

        wrap = tk.Frame(bevel, bg="#666666")
        wrap.pack(fill="both", expand=True, padx=3, pady=3)
        content = tk.Frame(wrap, bg="#ffffff")
        content.pack(fill="both", expand=True, padx=1, pady=1)
        return frame, content, (bar, tlbl, b_left, b_dn, b_up)

    def raise_terminal():
        for w in term_widgets:
            try:
                w.lift()
            except tk.TclError:
                pass

    def spawn_tile(i):
        if tile_bars:
            pb, pt, pl, pd, pu = tile_bars[-1]
            for w in (pb, pl, pd, pu):
                try:
                    w.configure(bg="#cccccc")
                except tk.TclError:
                    pass
            try:
                pt.configure(bg="#cccccc", fg="#666666")
            except tk.TclError:
                pass

        if count == 1 and state["four_d"] == 0:
            cw = max(180, clips[0][2]) if clips else CARD[0]
            ch = max(140, clips[0][3]) if clips else CARD[1]
            tw, th = cw + 14, ch + title_h + 14
            x, y = max(12, (sw - tw) // 2), max(40, sh // 5)
        else:
            slot = _CINCO_SLOTS[i % len(_CINCO_SLOTS)]
            ring = i // len(_CINCO_SLOTS)
            tw = (206 if slot[2] else 296)
            th = (296 if slot[2] else 224)
            tw = min(tw, max(160, sw - 40))
            th = min(th, max(160, usable_h - 10))
            jx = int(((ring * 31 + i * 7) % 45 - 22) * (1.4 if ring > 0 else 0.4))
            jy = int(((ring * 23 + i * 11) % 35 - 17) * (1.4 if ring > 0 else 0.4))
            x = min(max(12, int(slot[0] * sw - tw / 2 + jx)), max(12, sw - tw - 12))
            y = min(max(12, int(slot[1] * usable_h - th / 2 + jy)), max(12, usable_h - th + 30))

        frame, content, bar_tuple = make_cinco_box(x, y, tw, th, title_text, active=True)
        tile_bars.append(bar_tuple)
        if clips:
            cidx = i % len(clips)
            lbl = tk.Label(content, image=clips[cidx][0][0], borderwidth=0, background="#ffffff", cursor="hand2")
            lbl.pack(fill="both", expand=True)
            tile_labels.append((lbl, cidx))
        else:
            content.configure(bg="#1F2A44")
            tk.Label(content, text=title_text, font=("Georgia", 24, "bold italic"),
                     foreground="#F6C448", background="#1F2A44").pack(expand=True)
        bind_all(frame, dismiss)
        raise_terminal()

    term_lbl = None
    if show_terminal:
        tw = min(660, sw - 48)
        th = 100
        tx = (sw - tw) // 2
        ty = max(12, sh - 48 - th - 52)
        tframe, tcontent, _ = make_cinco_box(tx, ty, tw, th, "Paul's COMPUTER", active=True)
        tcontent.configure(bg="#000000")
        term_lbl = tk.Label(tcontent, text=msg_text, font=("Consolas", 14), fg="#ffffff", bg="#000000",
                            anchor="nw", justify="left", padx=10, pady=8)
        term_lbl.pack(fill="both", expand=True)
        bind_all(tframe, dismiss)
        term_widgets.append(tframe)

        def kick_4d(_e=None):
            state["four_d"] += 1
            if term_lbl is not None:
                m = "4d3d3d3 engaged." if state["four_d"] == 1 else f"4d3d3d3 MAXIMUM (x{state['four_d']})."
                term_lbl.configure(text=m)
            start = state["spawned"]
            state["spawned"] += 8
            for k in range(8):
                root.after(55 * k, spawn_tile, start + k)

        by = ty + th + 8
        b1 = tk.Button(root, text="Kick up the 4d3d3d3", font=("Arial", 9, "bold"),
                       bg="#cccccc", fg="#000000", relief="raised", bd=2, padx=10, pady=4,
                       command=kick_4d, cursor="hand2")
        b2 = tk.Button(root, text="Dismiss (Esc)", font=("Arial", 9, "bold"),
                       bg="#cccccc", fg="#000000", relief="raised", bd=2, padx=10, pady=4,
                       command=dismiss, cursor="hand2")
        b1.place(x=sw // 2 - 155, y=by)
        b2.place(x=sw // 2 + 25, y=by)
        term_widgets.extend([b1, b2])

    for ev in ("<Escape>", "<Return>", "<space>"):
        root.bind(ev, dismiss)

    root.deiconify()
    root.attributes("-topmost", True)
    root.lift()
    spawn_tile(0)
    try:
        root.focus_force()
    except tk.TclError:
        pass
    for i in range(1, count):
        root.after(70 * i, spawn_tile, i)

    if clips:
        def make_stepper(cidx):
            frames, delays, _, _ = clips[cidx]
            def step(n=0):
                for lbl, idx in tile_labels:
                    if idx == cidx:
                        try:
                            lbl.configure(image=frames[n % len(frames)])
                        except tk.TclError:
                            pass
                root.after(delays[n % len(delays)], step, n + 1)
            return step
        for cidx in range(len(clips)):
            make_stepper(cidx)()

    if spec["close_after"]:
        root.after(spec["close_after"] * 1000, dismiss)
    root.mainloop()


def _tk_window(kind, path, count=1):
    """Best available native/transparent single-window overlay, falling back to classic Tk windows."""
    home = _ACTIVE_HOME or os.path.expanduser(os.environ.get("FAM_HOME") or "~/.family-matters")
    if sys.platform == "darwin":
        try:
            if _mac_window(kind, path, count, home):
                return
        except Exception:
            pass
    elif os.name == "nt":
        try:
            _win_tk_window(kind, path, count, home=home)
            return
        except Exception:
            pass
    elif sys.platform.startswith("linux"):
        try:
            if _linux_gtk_window(kind, path, count, home=home):
                return
        except Exception:
            pass

    import tkinter as tk
    spec = KINDS[kind]
    root = tk.Tk()
    frames, delays, w, h = _decode_tk_frames(root, path, spec)
    sw, sh = root.winfo_screenwidth(), root.winfo_screenheight()
    dx, dy = (28, 22) if count > 1 else (0, 0)                          # a cascade, each window a step down-right
    x0 = max(0, (sw - w - dx * (count - 1)) // 2)
    y0 = max(20, (sh - h - dy * (count - 1)) // 2) if count > 1 else max(40, sh // 5)
    labels = []

    def dismiss(_e=None):
        try:
            root.destroy()
        except tk.TclError:
            pass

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
        win.protocol("WM_DELETE_WINDOW", dismiss)
        win.bind("<Button-1>", dismiss)                                 # single close escape hatch: 1 click closes all
        for ev in ("<Escape>", "<Return>", "<space>"):                  # keys close the whole cascade
            win.bind(ev, dismiss)

    open_one(0)
    try:
        root.focus_force()
    except tk.TclError:
        pass
    for i in range(1, count):
        root.after(60 * i, open_one, i)                                 # loading... loading... loading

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
        root.after(spec["close_after"] * 1000, dismiss)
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


def window(kind, home, count=1, message="", title=""):
    global _ACTIVE_HOME, _ACTIVE_OPTS
    _ACTIVE_HOME = home
    _ACTIVE_OPTS = {"message": message, "title": title}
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
            window(a[1], home, int(_arg(a, "--count", "1")),
                   message=_arg(a, "--message", "") or "",
                   title=_arg(a, "--title", "") or "")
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
