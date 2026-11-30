from dataclasses import replace
from datetime import datetime, timezone
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
from types import SimpleNamespace
import unittest

from statuslight.__main__ import palette
from statuslight.drivers import make_output, parse_rgb
from statuslight.openrgb_driver import select_device
from statuslight.sessions import Monitor, most_recent_turn


def event(category, kind, **fields):
    row = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "type": category,
        "payload": {"type": kind, **fields},
    }
    return json.dumps(row).encode() + b"\n"


def append(path, data):
    with path.open("ab") as file:
        file.write(data)


class SessionTests(unittest.TestCase):
    def setUp(self):
        scope = TemporaryDirectory()
        self.addCleanup(scope.cleanup)
        self.root = Path(scope.name)
        day = self.root / "2026/01/01"
        day.mkdir(parents=True)
        self.first = day / "rollout-first.jsonl"
        self.second = day / "rollout-second.jsonl"
        self.baseline = time.time() - 5
        self.monitor = Monitor(self.root, self.baseline)

    def check(self, color, waiting=0, running=0):
        self.assertEqual(self.monitor.read(), (color, {"red": waiting, "yellow": running}))

    def test_parallel_sessions_questions_and_cancellation(self):
        self.check("green")
        append(self.first, event("event_msg", "task_started", turn_id="first"))
        append(self.second, event("event_msg", "task_started", turn_id="second"))
        self.check("yellow", running=2)
        question = event("response_item", "function_call", name="request_user_input", call_id="q")
        append(self.first, question[:-1])
        self.check("yellow", running=2)
        append(self.first, question[-1:])
        self.check("red", waiting=1, running=1)
        append(self.first, event("response_item", "function_call_output", call_id="q"))
        self.check("yellow", running=2)
        append(self.first, event("event_msg", "task_complete", turn_id="first"))
        append(self.second, event("event_msg", "turn_aborted", turn_id="second"))
        self.check("green")

    def test_async_question_stays_red_until_next_turn(self):
        append(self.first, event("event_msg", "task_started", turn_id="first"))
        append(self.first, event("response_item", "custom_tool_call", name="request_user_input_async"))
        self.check("yellow", running=1)
        append(self.first, event("event_msg", "task_complete", turn_id="first"))
        self.check("red", waiting=1)
        self.monitor = Monitor(self.root, self.baseline)
        self.check("red", waiting=1)
        append(self.first, event("event_msg", "task_started", turn_id="second"))
        self.check("yellow", running=1)
        self.first.unlink()
        self.check("green")

    def test_old_question_is_not_reopened(self):
        append(self.first, event("event_msg", "task_started"))
        append(self.first, event("event_msg", "task_complete", last_agent_message="Can you confirm?"))
        self.monitor = Monitor(self.root, time.time() + 5)
        self.check("green")

    def test_direct_question(self):
        append(self.first, event("event_msg", "task_started"))
        append(self.first, event("event_msg", "task_complete", last_agent_message="请先确认你的选择？"))
        self.check("red", waiting=1)

    def test_restart_and_large_record(self):
        with self.first.open("wb") as file:
            file.write(event("event_msg", "task_started", turn_id="earlier"))
            file.write(event("event_msg", "task_complete", turn_id="earlier"))
            offset = file.tell()
            file.write(event("event_msg", "task_started", turn_id="current"))
            file.write(event("response_item", "function_call_output", output="x" * 2_000_000))
        with self.first.open("rb") as file:
            self.assertEqual(most_recent_turn(file), offset)
        self.check("yellow", running=1)


class DriverTests(unittest.TestCase):
    def test_palette(self):
        self.assertEqual(palette({})["yellow"], (255, 170, 0))
        self.assertEqual(palette({"colors": {"yellow": "FFC100"}})["yellow"], (255, 193, 0))
        with self.assertRaises(ValueError):
            parse_rgb("bad-color")

    def test_command_keeps_rgb_values_as_distinct_arguments(self):
        with TemporaryDirectory() as workspace:
            folder = Path(workspace)
            path = folder / "received arguments.json"
            driver = make_output({
                "backend": "command",
                "command": [
                    sys.executable, "-c",
                    "import json, pathlib, sys; "
                    "pathlib.Path(sys.argv[1]).write_text(json.dumps(sys.argv[2:]))",
                    str(path), "{hex}", "{r}", "{g}", "{b}",
                ],
            }, folder)
            self.assertTrue(driver.set_color((255, 170, 0)))
            self.assertEqual(json.loads(path.read_text()), ["#FFAA00", "255", "170", "0"])

    def test_command_unavailable_and_error(self):
        folder = Path.cwd()
        driver = make_output({
            "backend": "command",
            "command": [sys.executable, "-c", "raise SystemExit(3)", "{hex}"],
        }, folder)
        self.assertFalse(driver.set_color((1, 2, 3)))
        with self.assertRaises(ValueError):
            make_output({"backend": "command", "command": ["some-tool", "{other}"]}, folder)
        slow_driver = make_output({
            "backend": "command",
            "command": [sys.executable, "-c", "import time; time.sleep(2)", "{hex}"],
        }, folder)
        with self.assertRaises(subprocess.TimeoutExpired):
            replace(slow_driver, timeout=0.01).set_color((1, 2, 3))

    def test_openrgb_exact_matching(self):
        left = SimpleNamespace(name="RGB controller", metadata=SimpleNamespace(serial="left"))
        right = SimpleNamespace(name="RGB controller", metadata=SimpleNamespace(serial="right"))
        self.assertIsNone(select_device([left, right], "RGB", None))
        with self.assertRaises(ValueError):
            select_device([left, right], "RGB controller", None)
        self.assertIs(select_device([left, right], "RGB controller", "right"), right)


if __name__ == "__main__":
    unittest.main()
