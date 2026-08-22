"""Log redaction for the bot process (no Django dependency)."""

from __future__ import annotations

import logging
import re


class RedactSensitiveFilter(logging.Filter):
    REPLACEMENTS: tuple[tuple[re.Pattern[str], str], ...] = (
        (re.compile(r"(?i)(token|authorization|password|secret)\s*[=:]\s*[^\s,&\"']+"), "[REDACTED_KV]"),
        (
            re.compile(r"(?i)(https?://api\.telegram\.org/(?:file/)?bot)[^\s/?#]+"),
            r"\1[REDACTED_BOT_TOKEN]",
        ),
        (
            re.compile(r"(?<![A-Za-z0-9_])\d{5,15}:[A-Za-z0-9_-]{20,}(?![A-Za-z0-9_-])"),
            "[REDACTED_BOT_TOKEN]",
        ),
    )

    def filter(self, record: logging.LogRecord) -> bool:
        msg = str(record.getMessage())
        for pattern, repl in self.REPLACEMENTS:
            msg = pattern.sub(repl, msg)
        record.msg = msg
        record.args = ()
        return True
