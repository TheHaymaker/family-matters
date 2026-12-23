---
name: celery-man
description: Give me Celery Man — opens a transparent floating overlay with the Celery Man GIF; fires on /celery-man and on the typed "computer, load up Celery Man" (a 20-tile cascade).
disable-model-invocation: true
allowed-tools: Bash(fam *)
---

# Celery Man

Two ways in, one GIF:

- `/celery-man` typed as a command: run `fam celery-man` once — one window — and answer with one short
  line, such as "Celery Man, loaded."
- "computer, load up Celery Man" typed as a phrase (any wording with *computer* + *load up* + *celery
  man*): run `fam celery-man --count 20` — the 20-tile cascade — and answer with one short line in
  character as that computer ("Celery Man, loaded."), and do nothing else for this request.

## Overlay & Dismissal

- Renders as a single transparent floating overlay with staggered mini-window tiles: native GPU-composited
  AppKit overlay with warm socket reuse on macOS (`celebrate_mac.swift`), DWM `-transparentcolor` Tk overlay
  on Windows, and RGBA composited GTK3 overlay on Linux (`celebrate_linux.py`), with Tk/browser fallback.
- No auto-close timeout on Celery Man: **click any tile** (or its close button) or press **Escape / Return
  / Space** to dismiss the entire cascade in one action.

If the output says no window opened (no display, SSH, CI or FAM_CELEBRATE=0), pass that reason on in a
few words. Nothing else: don't touch memory, and don't run anything more.

To show a different GIF: `fam home-movies celery-man PATH_OR_HTTPS_URL` (and `--preview` to see it).