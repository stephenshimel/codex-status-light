#!/usr/bin/env python3
"""Read the lifecycle of local Codex turns from their rollout logs."""

from dataclasses import dataclass, field
from datetime import datetime
import json
from pathlib import Path
import re
import time

RUN_SILENCE_SECONDS = 2 * 60 * 60
LIFECYCLE_START = re.compile(
    rb'(?m)^\{[^\n]{0,480}?"type"\s*:\s*"event_msg"[^\n]{0,96}?'
    rb'"type"\s*:\s*"(?:task_started|turn_started)"'
)
RELEVANT_RECORD = re.compile(
    rb'"type"\s*:\s*"(task_started|turn_started|task_complete|turn_complete|'
    rb'task_aborted|turn_aborted|function_call(?:_output)?|custom_tool_call(?:_output)?)"'
)
DIRECT_QUESTION = re.compile(
    r"(?:\b(?:can|could|would|will) you\b|\bwhich\b.{0,120}\byou\b"
    r"|(?:请|需要)(?:你|您)?(?:帮我)?(?:确认|提供|选择|告诉|回复|补充|上传)"
    r"|(?:你|您)(?:想|能|希望|是否|可以)|可以.{0,90}吗)[^?？]*[?？]",
    re.IGNORECASE,
)
EXPLICIT_BLOCK = re.compile(
    r"(?:\bI need you to\b|\bplease (?:confirm|choose|provide|reply|attach|upload)\b"
    r"|(?:需要|请)(?:你|您)?(?:先)?(?:确认|提供|选择|回复|补充|上传))",
    re.IGNORECASE,
)


def timestamp(record):
    try:
        return datetime.fromisoformat(record["timestamp"].replace("Z", "+00:00")).timestamp()
    except (ValueError, KeyError, AttributeError):
        return 0


def asks_for_reply(message):
    if not isinstance(message, str):
        return False
    lines = [line.strip() for line in message.rstrip().splitlines() if line.strip()]
    if not lines:
        return False
    last = lines[-1]
    if last.startswith(("```", "http", ">")):
        return False
    return bool(DIRECT_QUESTION.search(last) or EXPLICIT_BLOCK.match(last.lstrip("* ")))


@dataclass
class Turn:
    active: bool = False
    awaiting_reply: bool = False
    asynchronous_question: bool = False
    pending_calls: set = field(default_factory=set)
    last_activity: float = 0
    turn_id: str = ""

    def process(self, record, installed_at):
        payload = record.get("payload", {})
        if not isinstance(payload, dict):
            return
        kind = payload.get("type")
        category = record.get("type")
        if category == "event_msg" and kind in {"task_started", "turn_started"}:
            self.active = True
            self.awaiting_reply = False
            self.asynchronous_question = False
            self.pending_calls.clear()
            self.turn_id = payload.get("turn_id", "")
            self.last_activity = timestamp(record)
            return

        if not self.active:
            return
        event_time = timestamp(record)
        self.last_activity = max(self.last_activity, event_time)
        if category == "event_msg" and kind in {"turn_aborted", "task_aborted"}:
            self.active = False
            self.awaiting_reply = False
            self.pending_calls.clear()
            return
        if category == "event_msg" and kind in {"task_complete", "turn_complete"}:
            if payload.get("turn_id") and self.turn_id and payload["turn_id"] != self.turn_id:
                return
            self.active = False
            self.pending_calls.clear()
            self.awaiting_reply = event_time >= installed_at and (
                self.asynchronous_question or asks_for_reply(payload.get("last_agent_message"))
            )
            return

        if event_time < installed_at or category != "response_item":
            return
        if kind in {"function_call", "custom_tool_call"}:
            name = payload.get("name", "").split(".")[-1].rsplit("__", 1)[-1].lower()
            if name == "request_user_input_async":
                self.asynchronous_question = True
            elif name in {"request_user_input", "askuserquestion", "ask_user_question"}:
                call_id = payload.get("call_id")
                if call_id:
                    self.pending_calls.add(call_id)
        elif kind in {"function_call_output", "custom_tool_call_output"}:
            self.pending_calls.discard(payload.get("call_id"))

    def status(self, now):
        if self.awaiting_reply:
            return "red"
        if self.active and now - self.last_activity < RUN_SILENCE_SECONDS:
            return "red" if self.pending_calls else "yellow"
        return "green"


def most_recent_turn(stream):
    """Search from the tail with bounded memory, even after large tool results."""
    window = 128 * 1024
    overlap = b""
    end = stream.seek(0, 2)
    while end:
        start = max(0, end - window)
        stream.seek(start - 1 if start else 0)
        leading_byte = stream.read(1) if start else b"\n"
        block = stream.read(end - start) + overlap
        for match in reversed(list(LIFECYCLE_START.finditer(block))):
            if match.start() or leading_byte == b"\n":
                return start + match.start()
        overlap = block[:640]
        end = start
    return 0


def decode(line):
    try:
        return json.loads(line)
    except (ValueError, UnicodeError):
        return None


@dataclass
class Rollout:
    inode: int
    turn: Turn = field(default_factory=Turn)
    offset: int = 0
    observed: tuple = ()

    def read(self, path, stat, installed_at):
        signature = (stat.st_size, stat.st_mtime_ns)
        if signature == self.observed:
            return

        with path.open("rb") as stream:
            if not self.offset:
                self.offset = most_recent_turn(stream)
            stream.seek(self.offset)
            for line in stream:
                if not line.endswith(b"\n"):
                    break  # Codex may still be writing this record.
                self.offset += len(line)
                record_type = RELEVANT_RECORD.search(line[:640])
                if not record_type:
                    continue
                if record_type[1].endswith(b"_output") and not self.turn.pending_calls:
                    continue
                record = decode(line)
                if isinstance(record, dict):
                    self.turn.process(record, installed_at)
            if self.turn.active:
                self.turn.last_activity = max(self.turn.last_activity, stat.st_mtime)
        self.observed = signature


class Monitor:
    def __init__(self, sessions, installed_at):
        self.sessions = sessions
        self.installed_at = installed_at
        self.rollouts = {}

    def read(self):
        now = time.time()
        paths = set()
        counts = {"red": 0, "yellow": 0}
        for path in self.sessions.glob("*/*/*/rollout-*.jsonl"):
            try:
                stat = path.stat()
                if stat.st_mtime < min(self.installed_at, now - RUN_SILENCE_SECONDS):
                    continue
                paths.add(path)
                rollout = self.rollouts.get(path)
                if rollout is None or rollout.inode != stat.st_ino or stat.st_size < rollout.offset:
                    rollout = self.rollouts[path] = Rollout(stat.st_ino)
                rollout.read(path, stat, self.installed_at)
                color = rollout.turn.status(now)
                if color in counts:
                    counts[color] += 1
            except FileNotFoundError:
                continue  # The Desktop app may archive a thread during a scan.
        self.rollouts = {path: self.rollouts[path] for path in paths if path in self.rollouts}
        color = next((key for key in counts if counts[key]), "green")
        return color, counts
