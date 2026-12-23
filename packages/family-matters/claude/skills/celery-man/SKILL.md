---
name: celery-man
description: Give me Celery Man — opens a small window with the Celery Man GIF; fires on /celery-man and on the typed "computer, load up Celery Man" (a cascade).
disable-model-invocation: true
allowed-tools: Bash(fam *)
---

# Celery Man

Two ways in, one GIF:

- `/celery-man` typed as a command: run `fam celery-man` once — one window — and answer with one short
  line, such as "Celery Man, loaded."
- "computer, load up Celery Man" typed as a phrase (any wording with *computer* + *load up* + *celery
  man*): run `fam celery-man --count 20` — the cascade — and answer with one short line in character as
  that computer ("Celery Man, loaded."), and do nothing else for this request.

If the output says no window opened (no display, SSH, CI or FAM_CELEBRATE=0), pass that reason on in a
few words. Nothing else: don't touch memory, and don't run anything more.

To show a different GIF: `fam home-movies celery-man PATH_OR_HTTPS_URL` (and `--preview` to see it).