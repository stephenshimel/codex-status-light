"""Translate one RGB value into a command for the selected lighting backend."""

from dataclasses import dataclass
import importlib.util
from pathlib import Path
import re
import string
import subprocess
import sys

RGB = tuple[int, int, int]
HEX_COLOR = re.compile(r"#?[0-9a-fA-F]{6}\Z")


def parse_rgb(value: str) -> RGB:
    if not isinstance(value, str) or not HEX_COLOR.fullmatch(value):
        raise ValueError(f"Expected a six-digit RGB color, got {value!r}")
    digits = value.lstrip("#")
    return int(digits[:2], 16), int(digits[2:4], 16), int(digits[4:], 16)


def hex_rgb(color: RGB) -> str:
    return "#{:02X}{:02X}{:02X}".format(*color)


@dataclass(frozen=True)
class Output:
    command: tuple[str, ...]
    unavailable_code: int = 3
    timeout: float = 5

    def set_color(self, color: RGB) -> bool:
        red, green, blue = map(str, color)
        values = dict(r=red, g=green, b=blue, hex=hex_rgb(color))
        command = [arg.format_map(values) for arg in self.command]
        result = subprocess.run(command, capture_output=True, timeout=self.timeout, check=False)
        if result.returncode == self.unavailable_code:
            return False
        if result.returncode:
            detail = result.stderr.decode(errors="replace").strip()[:300]
            raise OSError(detail or f"Lighting command exited with {result.returncode}")
        return True


def literal(value: str) -> str:
    return value.replace("{", "{{").replace("}", "}}")


def make_output(config: dict, state_dir: Path) -> Output:
    name = config.get("backend", "razer")
    if name == "razer":
        if sys.platform != "darwin":
            raise ValueError("The native Razer backend requires macOS")
        path = Path(config.get("helper", str(state_dir / "razer-hid"))).expanduser()
        if not path.is_file():
            raise ValueError("The Razer helper is missing. Run ./install-macos.sh or set helper.")
        return Output((literal(str(path.resolve())), "{r}", "{g}", "{b}"))

    if name == "openrgb":
        if importlib.util.find_spec("openrgb") is None:
            raise ValueError("Install the OpenRGB backend with python -m pip install '.[openrgb]'")
        host = config.get("host", "127.0.0.1")
        port = config.get("port", 6742)
        device = config.get("device")
        serial = config.get("serial")
        if not isinstance(host, str) or not host.strip():
            raise ValueError("OpenRGB host must be a nonempty string")
        if type(port) is not int or not 1 <= port <= 65535:
            raise ValueError("OpenRGB port must be between 1 and 65535")
        if not isinstance(device, str) or not device.strip():
            raise ValueError("Set device to the exact OpenRGB device name")
        if serial is not None and (not isinstance(serial, str) or not serial):
            raise ValueError("OpenRGB serial must be a nonempty string")
        command = [
            literal(sys.executable), "-m", "statuslight.openrgb_driver",
            f"--host={literal(host)}", f"--port={port}", f"--device={literal(device)}",
            "--color={hex}",
        ]
        if serial is not None:
            command.append(f"--serial={literal(serial)}")
        return Output(tuple(command), timeout=8)

    if name == "command":
        command = config.get("command")
        if not isinstance(command, list) or not command or not all(
            isinstance(arg, str) for arg in command
        ) or not command[0]:
            raise ValueError("command must be a nonempty array of strings")
        fields = set()
        for arg in command:
            for _, field, spec, conversion in string.Formatter().parse(arg):
                if field is None:
                    continue
                if field not in {"r", "g", "b", "hex"} or spec or conversion:
                    raise ValueError("Use only {r}, {g}, {b} and {hex} in command arguments")
                fields.add(field)
        if not fields:
            raise ValueError("The command must include at least one RGB placeholder")
        return Output(tuple(command))
    raise ValueError(f"Unknown backend {name!r}. Choose razer, openrgb, or command.")
