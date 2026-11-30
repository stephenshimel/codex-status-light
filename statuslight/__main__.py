"""Show local Codex status on a configurable RGB device."""

import argparse
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import time

from .drivers import hex_rgb, make_output, parse_rgb
from .sessions import Monitor

DEFAULT_COLORS = {"red": (255, 0, 0), "yellow": (255, 170, 0), "green": (0, 255, 0)}


def interval(config, key, default):
    value = config.get(key, default)
    if type(value) not in (int, float) or not math.isfinite(value) or value < 0.25:
        raise ValueError(f"{key} must be at least 0.25 seconds")
    return value


def load_config(path):
    if path is None:
        return {}
    with path.open(encoding="utf-8") as file:
        config = json.load(file)
    if not isinstance(config, dict):
        raise ValueError("Configuration must be a JSON object")
    return config


def palette(config):
    overrides = config.get("colors", {})
    if not isinstance(overrides, dict) or overrides.keys() - DEFAULT_COLORS.keys():
        raise ValueError("colors accepts red, yellow, and green")
    return {**DEFAULT_COLORS, **{name: parse_rgb(rgb) for name, rgb in overrides.items()}}


def watch(monitor, output, colors, poll, refresh):
    desired = None
    applied = None
    next_send = 0.0
    last_message = None
    while True:
        try:
            color, counts = monitor.read()
            if color != desired:
                desired = color
                next_send = 0.0
            now = time.monotonic()
            if now >= next_send:
                connected = output.set_color(colors[color])
                applied = color if connected else None
                next_send = now + (refresh if connected else poll)
            message = (
                f"desired={color} applied={applied or 'disconnected'} "
                f"waiting={counts['red']} running={counts['yellow']}"
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            message = f"Retrying lighting update ({exc})"
        if message != last_message:
            print(message, flush=True)
            last_message = message
        time.sleep(poll)


def main():
    default_home = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")
    default_state_dir = Path.home() / ".local" / "state" / "codex-status-light"
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, help="JSON settings for the selected lighting backend")
    parser.add_argument("--sessions", type=Path, default=default_home / "sessions")
    parser.add_argument("--state-dir", type=Path, default=default_state_dir)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("watch", help="Watch local Codex sessions continuously")
    commands.add_parser("status", help="Print the aggregate state without changing the light")
    set_command = commands.add_parser("set", help="Send a named or hexadecimal color once")
    set_command.add_argument("color", help="red, yellow, green, or a six-digit RGB value")
    args = parser.parse_args()

    try:
        if args.command == "set":
            config = load_config(args.config)
            colors = palette(config)
            color = colors[args.color] if args.color in colors else parse_rgb(args.color)
            output = make_output(config, args.state_dir)
            if not output.set_color(color):
                parser.exit(3, "Configured light is unavailable.\n")
            print(f"Sent {hex_rgb(color)}.")
            return

        args.state_dir.mkdir(parents=True, exist_ok=True)
        baseline = args.state_dir / "installed-at"
        try:
            baseline.touch(exist_ok=False)
        except FileExistsError:
            pass
        monitor = Monitor(args.sessions, baseline.stat().st_mtime)
        if args.command == "status":
            color, counts = monitor.read()
            print(f"{color}: {counts['red']} waiting, {counts['yellow']} running")
            return
        config = load_config(args.config)
        watch(
            monitor, make_output(config, args.state_dir), palette(config),
            interval(config, "poll_seconds", 2), interval(config, "refresh_seconds", 20),
        )
    except KeyboardInterrupt:
        return
    except (OSError, ValueError, TypeError, subprocess.TimeoutExpired) as exc:
        parser.exit(1, f"Codex Status Light: {exc}\n")


if __name__ == "__main__":
    main()
