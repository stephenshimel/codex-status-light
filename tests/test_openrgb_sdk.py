"""Exercise the optional SDK client against a local simulated LED controller."""

from importlib.util import find_spec
import json
import os
from pathlib import Path
from queue import Queue
import socketserver
import struct
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Thread
import unittest

from statuslight.drivers import make_output

HEADER = struct.Struct("<4sIII")


class SDKHandler(socketserver.StreamRequestHandler):
    def handle(self):
        while header := self.rfile.read(HEADER.size):
            magic, device_index, kind, size = HEADER.unpack(header)
            if magic != b"ORGB":
                return
            data = self.rfile.read(size)
            reply = None
            if kind == 40:
                reply = struct.pack("<I", 1)
            elif kind == 0:
                reply = struct.pack("<I", len(self.server.devices))
            elif kind == 1:
                reply = self.server.devices[device_index].pack(1)
            elif kind == 1050:
                self.server.updates.put((device_index, data))
            if reply is not None:
                self.wfile.write(HEADER.pack(b"ORGB", device_index, kind, len(reply)) + reply)


def controller(serial):
    from openrgb.utils import (
        ControllerData, DeviceType, LEDData, MetaData, ModeColors, ModeData, ModeFlags, RGBColor,
    )

    mode = ModeData(
        id=0, name="Direct", value=0, flags=ModeFlags.HAS_PER_LED_COLOR,
        speed_min=None, speed_max=None, brightness_min=None, brightness_max=None,
        colors_min=None, colors_max=None, speed=None, brightness=None, direction=None,
        color_mode=ModeColors.PER_LED, colors=None,
    )
    return ControllerData(
        name="Fixture RGB Light", metadata=MetaData("Fixture", "", "", serial, ""),
        device_type=DeviceType.LIGHT, leds=[LEDData("LED 1", 0)], zones=[],
        modes=[mode], colors=[RGBColor(0, 0, 0)], active_mode=0,
    )


@unittest.skipUnless(find_spec("openrgb"), "optional OpenRGB SDK client is not installed")
class OpenRGBTests(unittest.TestCase):
    def test_list_and_set_address_only_the_selected_device(self):
        with socketserver.ThreadingTCPServer(("127.0.0.1", 0), SDKHandler) as server:
            server.daemon_threads = True
            server.devices = [controller("first"), controller("second")]
            server.updates = Queue()
            thread = Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                port = server.server_address[1]
                listed = subprocess.run(
                    [sys.executable, "-m", "statuslight.openrgb_driver", "--list", "--port", str(port)],
                    capture_output=True, text=True, check=True, timeout=8,
                    env={**os.environ, "PYTHONUNBUFFERED": "1"},
                )
                self.assertEqual([device["serial"] for device in json.loads(listed.stdout)], ["first", "second"])
                with TemporaryDirectory() as root:
                    output = make_output({
                        "backend": "openrgb", "port": port, "device": "Fixture RGB Light",
                        "serial": "second",
                    }, Path(root))
                    self.assertTrue(output.set_color((255, 170, 0)))
                device_index, data = server.updates.get(timeout=2)
                self.assertEqual(device_index, 1)
                self.assertEqual(data, b"\x0a\x00\x00\x00\x01\x00\xff\xaa\x00\x00")
                self.assertTrue(server.updates.empty())
            finally:
                server.shutdown()
                thread.join(timeout=2)


if __name__ == "__main__":
    unittest.main()
