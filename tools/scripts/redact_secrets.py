"""Shared secret redaction for Antlia hooks and tests."""
from __future__ import annotations

import re
import sys


_PATTERNS = [
    (
        re.compile(r'((?:Authorization["\':\s]*[=:]?\s*)?Bearer\s+)[A-Za-z0-9._~+/=-]+', re.IGNORECASE),
        r'\1<redacted>',
    ),
    (
        re.compile(r'((?:ado_token|pump_token|access_token|refresh_token|token)[^A-Za-z0-9]{0,4})[A-Za-z0-9._~+/=-]{12,}', re.IGNORECASE),
        r'\1<redacted>',
    ),
]


def redact_text(text: str) -> str:
    redacted = text
    for pattern, replacement in _PATTERNS:
        redacted = pattern.sub(replacement, redacted)
    return redacted


def main() -> int:
    sys.stdout.write(redact_text(sys.stdin.read()))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
