#!/usr/bin/env bash
# Install Family Matters for Claude Code.
#   ./install.sh            the `fam` command and the skills (family-matters, did-i-do-that, celery-man, and the night:
#                           thats-not-how-i-remember-it plus seven alias skills named after other family sayings)
#   ./install.sh --hook     also: family gossip (`fam --listen`) at the start of every Claude Code session, and a
#                           prompt hook: "computer, load up Celery Man" opens a cascade of Celery Man windows
#   ./install.sh --mcp      also: register `fam mcp` as an MCP server (user scope)
# Re-run any time to update. Nothing outside ~/.family-matters, ~/.local/bin/{fam,ens} and ~/.claude is touched.
#
# Upgrading from Ensemble: an existing ~/.ensemble is moved to ~/.family-matters (memories, family and
# all), with a symlink left behind; `ens` becomes a shim for `fam`; the old skills, SessionStart hook
# and MCP registration are swapped for the new ones. Old command names keep working as aliases.
set -euo pipefail
unset PYTHONPATH

SRC="$(cd "$(dirname "$0")" && pwd)"
OLD_HOME="$HOME/.ensemble"
HOME_DIR="${FAM_HOME:-${ENSEMBLE_HOME:-$HOME/.family-matters}}"
APP="$HOME_DIR/app"
VENV="$HOME_DIR/venv"
BIN="$HOME/.local/bin"
SKILLS="$HOME/.claude/skills"
PY="${PYTHON:-python3}"

# The app needs Python 3.10+ (it uses `X | None` annotations and current numpy wheels).
# Take the first available interpreter new enough; fail loudly if there is none.
needs_310() { "$1" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)' 2>/dev/null; }
if ! needs_310 "$PY"; then
  for c in python3.14 python3.13 python3.12 python3.11 python3.10; do
    if needs_310 "$c"; then PY="$c"; break; fi
  done
fi
if ! needs_310 "$PY"; then
  echo "!! no Python >= 3.10 found (tried $PY and python3.14..python3.10); install one or set PYTHON" >&2
  exit 1
fi

want_hook=0; want_mcp=0
for a in "$@"; do
  case "$a" in
    --hook) want_hook=1 ;;
    --mcp) want_mcp=1 ;;
    *) echo "unknown option $a"; exit 2 ;;
  esac
done

# --- moving out of ~/.ensemble (only with the default home, and only once)
if [ -z "${FAM_HOME:-}${ENSEMBLE_HOME:-}" ] && [ -d "$OLD_HOME" ] && [ ! -L "$OLD_HOME" ] && [ ! -e "$HOME_DIR" ]; then
  echo "-> moving $OLD_HOME to $HOME_DIR (the family is relocating; a symlink stays behind)"
  mv "$OLD_HOME" "$HOME_DIR"
  rm -rf "$HOME_DIR/venv" "$HOME_DIR/app"          # rebuilt below; a moved venv points at its old path
  ln -s "$HOME_DIR" "$OLD_HOME"
fi

echo "-> app in $APP"
mkdir -p "$APP" "$BIN" "$SKILLS"
for f in "$SRC"/*.py "$SRC"/*.swift "$SRC/requirements.txt" "$SRC/README.md"; do
  [ -e "$f" ] || continue
  case "$(basename "$f")" in test_*|simulate.py|compare.py|calibrate.py) continue ;; esac
  cp "$f" "$APP/"
done
rm -f "$APP/ens.py"                                 # renamed to fam.py
mkdir -p "$APP/celebrate/local"                     # your own celebration clips, if any
rm -f "$APP"/celebrate/did-i-do-that.gif "$APP"/celebrate/celery-man.gif   # drawn art from an earlier version
find "$SRC/celebrate/local" -maxdepth 1 -name '*.gif' -exec cp {} "$APP/celebrate/local/" \; 2>/dev/null || true

if [ "$(uname -s)" = "Darwin" ] && [ -f "$APP/celebrate_mac.swift" ] && command -v swiftc >/dev/null 2>&1; then
  MAC_HASH="$(shasum -a 256 "$APP/celebrate_mac.swift" | cut -c1-8)"
  MAC_BIN="$HOME_DIR/celebrate-cache/celebrate_mac-$MAC_HASH"
  if [ ! -x "$MAC_BIN" ]; then
    echo "-> compiling macOS transparent overlay helper"
    mkdir -p "$HOME_DIR/celebrate-cache"
    swiftc -O "$APP/celebrate_mac.swift" -o "$MAC_BIN.tmp" && mv "$MAC_BIN.tmp" "$MAC_BIN" || rm -f "$MAC_BIN.tmp"
  fi
fi

if [ ! -x "$VENV/bin/python" ] || ! needs_310 "$VENV/bin/python"; then
  [ -e "$VENV" ] && echo "-> rebuilding $VENV (its python is older than 3.10)"
  rm -rf "$VENV"
  echo "-> python environment in $VENV"
  "$PY" -m venv "$VENV"
fi
"$VENV/bin/python" -m pip install -q --upgrade pip
if [ "$want_mcp" = 1 ]; then
  "$VENV/bin/python" -m pip install -q -r "$APP/requirements.txt"
else
  "$VENV/bin/python" -m pip install -q numpy wordfreq
fi

echo "-> command $BIN/fam (and $BIN/ens, the old name, as a shim)"
cat > "$BIN/fam" <<EOF
#!/bin/sh
unset PYTHONPATH
exec "$VENV/bin/python" "$APP/fam.py" "\$@"
EOF
cat > "$BIN/ens" <<EOF
#!/bin/sh
# Ensemble is now Family Matters: \`ens\` is kept as a shim for \`fam\`. Old command names still work.
[ "\$1" = "--listen" ] || [ "\$1" = "mcp" ] || echo "(ens is now fam: Family Matters. Old commands still work.)" >&2
exec "$BIN/fam" "\$@"
EOF
chmod +x "$BIN/fam" "$BIN/ens"

echo "-> skills in $SKILLS (family-matters, did-i-do-that, celery-man, thats-not-how-i-remember-it and its aliases)"
for d in "$SRC"/claude/skills/*/; do
  s="$(basename "$d")"
  mkdir -p "$SKILLS/$s"
  cp "$d/SKILL.md" "$SKILLS/$s/SKILL.md"
  if [ -d "$HOME/.hermes/skills/family-matters/$s" ]; then
    cp "$d/SKILL.md" "$HOME/.hermes/skills/family-matters/$s/SKILL.md"
  fi
done
for s in ensemble ensemble-night family-therapy; do  # old skills, if an earlier version installed them
  if [ -f "$SKILLS/$s/SKILL.md" ] && grep -Eq '^allowed-tools: Bash\((ens|fam) \*\)' "$SKILLS/$s/SKILL.md"; then
    echo "-> removing old skill $s"
    rm -rf "${SKILLS:?}/$s"
  fi
done

if [ "$want_hook" = 1 ]; then
  echo "-> SessionStart hook in ~/.claude/settings.json (backup kept)"
  "$VENV/bin/python" - "$BIN/fam" "$BIN/ens" "$VENV/bin/python" "$APP/celebrate.py" "$HOME_DIR" <<'EOF'
import json, os, shutil, sys
path = os.path.expanduser("~/.claude/settings.json")
cmd, old = f"{sys.argv[1]} --listen", f"{sys.argv[2]} --listen"
prompt_cmd = f'"{sys.argv[3]}" "{sys.argv[4]}" --prompt --home "{sys.argv[5]}"'
data = {}
if os.path.exists(path):
    shutil.copy(path, path + ".bak-family-matters")
    with open(path) as f:
        data = json.load(f)
groups = data.setdefault("hooks", {}).setdefault("SessionStart", [])
for g in groups:                                   # swap Ensemble's old hook for the new one
    for h in g.get("hooks", []):
        if h.get("command") == old:
            h["command"] = cmd
seen = False
for g in groups:                                   # and keep exactly one
    keep = []
    for h in g.get("hooks", []):
        if h.get("command") == cmd:
            if seen:
                continue
            seen = True
        keep.append(h)
    g["hooks"] = keep
groups[:] = [g for g in groups if g.get("hooks")]
if not seen:
    groups.append({"hooks": [{"type": "command", "command": cmd}]})
prompts = data["hooks"].setdefault("UserPromptSubmit", [])   # "computer, load up Celery Man"
for g in prompts:
    g["hooks"] = [h for h in g.get("hooks", []) if not ("celebrate.py" in h.get("command", "") and "--prompt" in h.get("command", ""))]
prompts[:] = [g for g in prompts if g.get("hooks")]
prompts.append({"hooks": [{"type": "command", "command": prompt_cmd, "timeout": 5}]})
with open(path, "w") as f:
    json.dump(data, f, indent=2)
EOF
fi

if [ "$want_mcp" = 1 ]; then
  if command -v claude >/dev/null 2>&1; then
    echo "-> MCP server 'family-matters' (user scope)"
    claude mcp remove --scope user ensemble >/dev/null 2>&1 || true
    claude mcp add --transport stdio --scope user family-matters -- "$BIN/fam" mcp || true
  else
    echo "!! claude CLI not found; register later with:"
    echo "   claude mcp add --transport stdio --scope user family-matters -- $BIN/fam mcp"
  fi
fi

case ":$PATH:" in *":$BIN:"*) ;; *) echo "!! add $BIN to your PATH (e.g. in ~/.zshrc: export PATH=\"$BIN:\$PATH\")" ;; esac
echo "done. Try: fam help   then, in any project: fam gossip"
