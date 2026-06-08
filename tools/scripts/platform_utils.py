"""Shared platform mapping constants and helpers for Antlia scripts.

Canonical platform names: 'windows', 'mac', 'linux', 'android', 'ios'.
These MUST stay in sync with detect_platform() in common-init-branch.md.
"""

from typing import Dict


PLATFORM_PREFIX_MAP: Dict[str, str] = {
    'android': 'android',
    'ios': 'ios',
    'win': 'windows',
    'windows': 'windows',
    'mac': 'mac',
    'macos': 'mac',
    'linux': 'linux',
    'chromeos': 'linux',
}


def platform_mapper(platform_str: str) -> str:
    """Map a platform string to a canonical platform name.

    Canonical names match those produced by detect_platform() in
    common-init-branch.md: windows, mac, linux, android, ios.
    """
    p = (platform_str or "").lower()
    for prefix, name in PLATFORM_PREFIX_MAP.items():
        if p.startswith(prefix):
            return name
    return "unknown"
