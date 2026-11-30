"""The repo is public, so Actions logs are public too: nothing private may reach them."""

from __future__ import annotations

import logging
import re

_RULES = [
    (re.compile(r"postgres(?:ql)?://\S+"), "postgresql://***"),
    (re.compile(r"\b[\w.-]+\.neon\.tech\b"), "***.neon.tech"),
    (re.compile(r"\b(?:bot)?\d{8,12}:AA[\w-]{20,}"), "***bot-token***"),
    (re.compile(r"\b(?:github_pat_|gh[pousr]_)\w{10,}"), "***github-token***"),
    (re.compile(r"\b(?:(?:25[0-5]|2[0-4]\d|1?\d?\d)\.){3}(?:25[0-5]|2[0-4]\d|1?\d?\d)\b"), "***ip***"),
    (re.compile(r"(?<![\w:])(?:[0-9a-f]{1,4}:){3,7}(?::?[0-9a-f]{1,4})+(?![\w:])", re.I), "***ip***"),
    (re.compile(r'(user|role|password|database)( name)?( authentication failed for user)? "[^"]*"', re.I), r'\1 "***"'),
]


def redact(text: str) -> str:
    for pattern, replacement in _RULES:
        text = pattern.sub(replacement, text)
    return text


class RedactingFormatter(logging.Formatter):
    """Covers messages and tracebacks alike."""

    def format(self, record: logging.LogRecord) -> str:
        return redact(super().format(record))
