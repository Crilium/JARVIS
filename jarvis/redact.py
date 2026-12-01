"""
Hides passwords, API keys and tokens before text is written somewhere it could
leak from: the log file, long-term memory, and messages sent to the phone.

It works by spotting the shapes secrets usually have (a Claude key starts with
"sk-ant-", a GitHub token with "ghp_", and so on) and replacing them with a
label such as [hidden api key]. It can't catch every secret, only the common
kinds, so it's a safety net, not a guarantee.
"""

import logging
import re

# (label, pattern). Each pattern matches one kind of secret.
PATTERNS = [
    ("api key", re.compile(r"\bsk-(?:ant-|proj-)?[A-Za-z0-9_\-]{20,}")),   # Claude, OpenAI
    ("aws key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("github token", re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{36,}\b")),
    ("github token", re.compile(r"\bgithub_pat_[A-Za-z0-9_]{40,}\b")),
    ("slack token", re.compile(r"\bxox[abprs]-[A-Za-z0-9\-]{10,}")),
    ("google key", re.compile(r"\bAIza[0-9A-Za-z_\-]{35}\b")),
    ("google token", re.compile(r"\bya29\.[0-9A-Za-z_\-]{20,}")),
    ("telegram token", re.compile(r"\b\d{8,10}:[A-Za-z0-9_\-]{35}\b")),
    ("private key", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?"
                               r"(?:-----END [A-Z ]*PRIVATE KEY-----|$)", re.S)),
    ("token", re.compile(r"\bBearer\s+[A-Za-z0-9_\-.=]{20,}", re.I)),
    # "password: hunter2", "api_key=abc123..." (keeps the name, hides the value)
    ("secret", re.compile(r"(?i)\b((?:password|passwd|pwd|secret|api[_ -]?key|token)"
                          r"\s*[:=]\s*)([^\s,;'\"]{6,})")),
]


def strip(text):
    """The text with any secrets it contains replaced by a label."""
    if not text:
        return text
    text = str(text)
    for label, pattern in PATTERNS:
        if label == "secret":
            text = pattern.sub(lambda m: m.group(1) + "[hidden]", text)
        else:
            text = pattern.sub(f"[hidden {label}]", text)
    return text


def has_secret(text):
    """True if the text seems to contain a secret."""
    return strip(text) != str(text or "")


class LogFormatter(logging.Formatter):
    """A log formatter that hides secrets in everything it writes, error details
    (tracebacks) included."""

    def format(self, record):
        return strip(super().format(record))
