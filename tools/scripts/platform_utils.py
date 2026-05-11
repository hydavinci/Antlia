"""Shared platform mapping constants and helpers for Antlia scripts."""

from typing import Dict


PLATFORM_PREFIX_MAP: Dict[str, str] = {
    'android': 'android',
    'ios': 'ios',
    'win': 'windows',
    'windows': 'windows',
    'mac': 'mac',
    'macos': 'mac',
    'linux': 'linux',
}


def platform_mapper(platform_str: str) -> str:
    """Map a platform string to a canonical platform name."""
    p = (platform_str or "").lower()
    for prefix, name in PLATFORM_PREFIX_MAP.items():
        if p.startswith(prefix):
            return name
    return "unknown"
