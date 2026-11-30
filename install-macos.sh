#!/bin/sh
set -eu

source_dir=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)
install_dir="${CODEX_STATUS_LIGHT_DIR:-$HOME/Library/Application Support/Codex Status Light}"
label="${CODEX_STATUS_LIGHT_LABEL:-io.github.codex-status-light}"
python="${CODEX_STATUS_LIGHT_PYTHON:-/usr/bin/python3}"
agent_dir="$HOME/Library/LaunchAgents"
plist="$agent_dir/$label.plist"
domain="gui/$(/usr/bin/id -u)"
codex_dir="${CODEX_HOME:-$HOME/.codex}"

if [ "$(uname -s)" != Darwin ]; then
    printf '%s\n' 'Use python -m statuslight on this platform.' >&2
    exit 1
fi
"$python" -c 'import sys; sys.exit(sys.version_info < (3, 9))'
mkdir -p "$install_dir" "$agent_dir"
chmod 700 "$install_dir"
staging=$(/usr/bin/mktemp -d "$install_dir/staging.XXXXXX")
trap 'rm -rf "$staging"' EXIT HUP INT TERM

/usr/bin/clang -Wall -Wextra -Werror -O2 "$source_dir/native/razer_hid.c" \
    -framework IOKit -framework CoreFoundation -o "$staging/razer-hid"
mkdir "$staging/statuslight"
for file in "$source_dir"/statuslight/*.py; do
    /usr/bin/install -m 600 "$file" "$staging/statuslight/"
done
if [ ! -f "$install_dir/config.json" ]; then
    /usr/bin/install -m 600 "$source_dir/examples/razer.json" "$install_dir/config.json"
fi

"$python" - "$staging/agent.plist" "$install_dir" "$label" "$python" "$codex_dir" <<'PY'
from pathlib import Path
import plistlib
import sys

plist, directory, label, python, codex_dir = sys.argv[1:]
app = Path(directory)
with open(plist, "wb") as file:
    plistlib.dump({
        "Label": label,
        "ProgramArguments": [
            python, "-m", "statuslight", "--config", str(app / "config.json"),
            "--state-dir", directory, "--sessions", str(Path(codex_dir) / "sessions"), "watch",
        ],
        "RunAtLoad": True,
        "KeepAlive": True,
        "ThrottleInterval": 10,
        "StandardOutPath": str(app / "status.log"),
        "StandardErrorPath": str(app / "error.log"),
        "WorkingDirectory": directory,
    }, file)
PY

if /bin/launchctl print "$domain/$label" >/dev/null 2>&1; then
    /bin/launchctl bootout "$domain/$label"
fi
/bin/mv "$staging/razer-hid" "$install_dir/"
mkdir -p "$install_dir/statuslight"
/bin/mv "$staging/statuslight/"*.py "$install_dir/statuslight/"
/bin/mv "$staging/agent.plist" "$plist"
/bin/launchctl enable "$domain/$label"
/bin/launchctl bootstrap "$domain" "$plist"
printf 'Started %s\n' "$label"
