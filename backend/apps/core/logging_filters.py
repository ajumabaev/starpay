import logging
import re


class RedactSensitiveFilter(logging.Filter):
    """Strip secrets from log lines (never log raw tokens, initData, cookies)."""

    REPLACEMENTS: tuple[tuple[re.Pattern[str], str], ...] = (
        (re.compile(r"(?i)(token|authorization|password|secret|cookie|init[_-]?data|hash)\s*[=:]\s*[^\s,&\"']+"), "[REDACTED_KV]"),
        (re.compile(r"(?i)\bbearer\s+[a-z0-9._\-+/=]+"), "Bearer [REDACTED]"),
        (re.compile(r"(?i)x-internal-token\s*:\s*[^\s,]+"), "X-Internal-Token: [REDACTED]"),
        (re.compile(r"(?i)x-telegram-init-data\s*:\s*[^\s,]+"), "X-Telegram-Init-Data: [REDACTED]"),
        (re.compile(r"(?i)(starpay_access|starpay_refresh)=[^;\s]+"), "[REDACTED_COOKIE]"),
        # Bot API puts the token in the path: /bot<token>/method — no word boundary before digits.
        (
            re.compile(r"(?i)(https?://api\.telegram\.org/(?:file/)?bot)[^\s/?#]+"),
            r"\1[REDACTED_BOT_TOKEN]",
        ),
        (
            re.compile(r"(?<![A-Za-z0-9_])\d{5,15}:[A-Za-z0-9_-]{20,}(?![A-Za-z0-9_-])"),
            "[REDACTED_BOT_TOKEN]",
        ),
        (re.compile(r"\bgAAAA[A-Za-z0-9_\-+/=]{20,}\b"), "[REDACTED_FERNET]"),
        (re.compile(r"\beyJ[A-Za-z0-9_\-+/=]+\.[A-Za-z0-9_\-+/=]+\.[A-Za-z0-9_\-+/=]+\b"), "[REDACTED_JWT]"),
        # Avoid dumping long Fragment page URLs with query/hash in error text.
        (
            re.compile(r"https?://(?:www\.)?fragment\.com/[^\s\"']+"),
            "https://fragment.com/[redacted-path]",
        ),
    )

    def filter(self, record: logging.LogRecord) -> bool:
        msg = str(record.getMessage())
        for pattern, repl in self.REPLACEMENTS:
            msg = pattern.sub(repl, msg)
        record.msg = msg
        record.args = ()
        return True
