"""Bounded worker process for the optional OpenRGB SDK backend."""

import argparse
import json
import sys

from .drivers import parse_rgb


def select_device(devices, name, serial):
    matches = [
        device for device in devices
        if device.name == name and (serial is None or device.metadata.serial == serial)
    ]
    if len(matches) > 1:
        raise ValueError("Multiple OpenRGB devices match. Set serial to target one device.")
    return matches[0] if matches else None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", default=6742, type=int)
    parser.add_argument("--device")
    parser.add_argument("--serial")
    parser.add_argument("--color", type=parse_rgb)
    parser.add_argument("--list", action="store_true")
    args = parser.parse_args()
    if not args.list and (args.device is None or args.color is None):
        parser.error("--device and --color are required unless --list is used")

    try:
        from openrgb import OpenRGBClient
        from openrgb.utils import ModeColors, RGBColor

        client = OpenRGBClient(args.host, args.port, name="Codex Status Light")
        try:
            if args.list:
                print(json.dumps([
                    {"name": device.name, "serial": device.metadata.serial}
                    for device in client.devices
                ], indent=2))
                return 0
            device = select_device(client.devices, args.device, args.serial)
            if device is None:
                return 3
            if not 0 <= device.active_mode < len(device.modes):
                raise ValueError("The active OpenRGB mode is unavailable")
            mode = device.modes[device.active_mode]
            if mode.color_mode not in {ModeColors.MODE_SPECIFIC, ModeColors.PER_LED}:
                raise ValueError("Choose a direct or static color mode in OpenRGB")
            device.set_color(RGBColor(*args.color), fast=True)
            return 0
        finally:
            client.disconnect()
    except (ImportError, OSError, ValueError) as exc:
        print(f"OpenRGB: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
