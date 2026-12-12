"""Tiny helper: write `like this` in a message and it becomes tap-to-copy <code> in Telegram, everything else escaped."""
from __future__ import annotations

import html
import re


def to_html(text: str) -> str:
    parts = re.split(r"`([^`]+)`", text)
    return "".join(f"<code>{html.escape(p)}</code>" if i % 2 else html.escape(p) for i, p in enumerate(parts)).replace("\n", "\n")


def code(s: str) -> str:
    return f"`{s}`"
