"""Shared platform mapping constants and helpers for Antlia scripts.

Canonical platform names: 'windows', 'mac', 'linux', 'android', 'ios'.
Source of truth: tools/platform-map.json (shared across Python, JS, and Bash).
"""

import json
import os
from typing import Dict


def _load_platform_map() -> Dict[str, str]:
    """Load the canonical platform prefix map from the shared JSON file."""
    map_path = os.path.join(
        os.path.dirname(__file__), '..', 'platform-map.json'
    )
    with open(map_path) as f:
        data = json.load(f)
    return data['platformPrefixMap']


PLATFORM_PREFIX_MAP: Dict[str, str] = _load_platform_map()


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
