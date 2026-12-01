---
name: celery-man
description: Give me Celery Man. Opens a small window with the Celery Man GIF, and nothing else.
disable-model-invocation: true
allowed-tools: Bash(fam *)
---

# Celery Man

Run `fam celery-man` once, then answer with one short line, such as "Celery Man, loaded." If the output
says no window opened (no display, SSH, CI or FAM_CELEBRATE=0), pass that reason on in a few words.
Nothing else: don't touch memory, and don't run anything more.

To show a different GIF: `fam home-movies celery-man PATH_OR_HTTPS_URL` (and `--preview` to see it).
