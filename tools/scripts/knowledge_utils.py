"""Shared knowledge base update logic for Antlia fix knowledge."""

import json
import os
import time
from typing import Any, Dict, List, Optional

MAX_KB_PATTERNS = 50
ERROR_SAMPLE_MAX_LEN = 100


def merge_fix_pattern(
    kb: Dict[str, Any],
    error_category: str,
    fix_summary: str,
    notes: Dict[str, Any],
    files_changed: Optional[List[str]] = None,
) -> None:
    """Merge a fix pattern into the knowledge base, deduplicating by category+summary.

    Mutates kb in-place. Caller is responsible for file I/O and locking.
    """
    patterns = kb.setdefault('patterns', [])

    # Deduplicate: same error_category + fix_summary -> increment success_count
    for p in patterns:
        if (p.get('error_category') == error_category and
                p.get('fix_summary') == fix_summary):
            p['success_count'] = p.get('success_count', 1) + 1
            p['last_used'] = time.time()
            new_sample = (notes.get('error_output', '') or '')[:ERROR_SAMPLE_MAX_LEN]
            if len(new_sample) > len(p.get('error_sample', '')):
                p['error_sample'] = new_sample
            break
    else:
        patterns.append({
            'error_category': error_category,
            'error_sample': (notes.get('error_output', '') or '')[:ERROR_SAMPLE_MAX_LEN],
            'fix_summary': fix_summary,
            'files_changed': files_changed or notes.get('files_changed', []),
            'approach': notes.get('approach', ''),
            'success_count': 1,
        })

    # Keep top N by success_count
    patterns.sort(key=lambda x: x.get('success_count', 0), reverse=True)
    kb['patterns'] = patterns[:MAX_KB_PATTERNS]
