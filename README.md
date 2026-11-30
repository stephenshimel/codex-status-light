# Codex Status Light

Turn an RGB light into an at-a-glance indicator for local Codex sessions.

| Light | Meaning |
| --- | --- |
| 🔴 Red | A session is waiting for your input |
| 🟡 Golden yellow | At least one session is running |
| 🟢 Green | All monitored sessions are idle |

Red takes priority when several sessions are active. The monitor reads local Codex logs, processes new records incrementally, and sends only an RGB value to its selected driver. It has no telemetry.

## Choose a light

| Backend | Supported hardware | Setup |
| --- | --- | --- |
| Native Razer | Razer Leviathan V2 X over USB on macOS | Built into the macOS installer |
| OpenRGB | RGB hardware exposed by a local or reachable OpenRGB SDK server | [Check device support](https://openrgb.org/devices.html) and install the optional Python dependency |
| Command | RGB hardware with a script or command-line utility that sets color | Configure a command and pass it an RGB value |

A light needs a software-accessible color control interface. Power-only USB lights and fixed-color LEDs cannot be controlled by these drivers.

## Native Razer on macOS

Clone this repository. With Python 3.9+ and Xcode Command Line Tools installed, run this from the repository:

```sh
sh ./install-macos.sh
```

The installer builds the USB helper and starts a per-user LaunchAgent at macOS login. Its configuration and logs are in `~/Library/Application Support/Codex Status Light/`. The service checks session changes every two seconds by default and periodically resends the color to handle USB reconnection.

Check status from the repository:

```sh
python3 -m statuslight --state-dir "$HOME/Library/Application Support/Codex Status Light" status
```

Pause and resume the default service:

```sh
launchctl bootout "gui/$(id -u)/io.github.codex-status-light"
launchctl bootstrap "gui/$(id -u)" "$HOME/Library/LaunchAgents/io.github.codex-status-light.plist"
```

## OpenRGB or a custom driver

Use Python 3.9+ and an environment with the project's dependencies installed. The monitor and command adapter can run in a terminal on macOS, Linux, or Windows. The macOS login installer builds the native Razer driver.

For OpenRGB, start the SDK server in OpenRGB and install the adapter:

```sh
python -m pip install '.[openrgb]'
python -m statuslight.openrgb_driver --list
```

Copy `examples/openrgb.json` to `config.json` and set `device` to the exact name shown by the list command. If more than one device has that name, set `serial` as well. In OpenRGB, select a mode that accepts a fixed color, such as Direct or Static. The default server address is the local computer.

For a custom light, copy `examples/command.json` to `config.json` and replace the example with your local RGB command. Supply one JSON array element per argument. The adapter substitutes `{hex}` with a value such as `#FFAA00` and `{r}`, `{g}`, and `{b}` with decimal values. It launches the executable directly. Return exit code 3 for a temporarily unavailable device.

Try the configuration, then watch Codex:

```sh
python -m statuslight --config config.json set yellow
python -m statuslight --config config.json watch
```

Optional configuration fields include `poll_seconds`, `refresh_seconds`, and `colors`. For example, `"colors": {"yellow": "#FFAA00"}` changes the running color. Use `--sessions` for a custom Codex log directory. With no override, the monitor uses the `sessions` directory under `CODEX_HOME` or `~/.codex`.

## Status detection

This version monitors local Codex session logs. Structured questions are detected when present in the logs. A small rule set recognizes direct requests for a reply at the end of English and Chinese responses. The logs can omit UI-only prompts and can change across Codex versions. Remote sessions need a local log source to be monitored.

A running session expires after two hours without new log activity. Pending questions are cleared when the next turn starts or the session is archived. The first run ignores older completed questions to avoid importing an existing backlog.

## Development

```sh
python -m unittest discover -s tests -v
```

The native Razer path has been exercised on a real Leviathan V2 X. The OpenRGB adapter is covered by automated tests and needs an OpenRGB-supported device for a hardware test. Contributions for other RGB controllers are welcome.

Released under the [MIT License](LICENSE).
