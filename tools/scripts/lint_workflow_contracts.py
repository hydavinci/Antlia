"""Lint Antlia workflow docs against checked-in runtime contracts."""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Iterable, List, Set


ACTIVE_ISSUE_STATUSES = {'pending', 'in_progress'}
STATUS_LITERAL_RE = re.compile(r'"status"\s*:\s*"([a-z][a-z0-9_-]*)"')
BACKTICK_RE = re.compile(r'`([^`]+)`')
PATH_RE = re.compile(r'^(tools/scripts/[^`\s]+|hooks/[^`\s]+|schemas/[^`\s]+)$')


def _issue_status_enum(schema_path: Path) -> Set[str]:
    with schema_path.open(encoding='utf-8') as f:
        schema = json.load(f)
    try:
        values = schema['properties']['issues']['additionalProperties']['properties']['status']['enum']
    except KeyError as e:
        raise ValueError(f'{schema_path}: cannot find issues.*.status enum: {e}') from e
    return set(values)


def _markdown_files(repo_root: Path) -> List[Path]:
    roots = [repo_root / 'tools', repo_root / 'skills']
    result: List[Path] = []
    for root in roots:
        if root.exists():
            result.extend(sorted(root.rglob('*.md')))
    return result


def _terminal_statuses_from_reference(text: str) -> Set[str]:
    statuses: Set[str] = set()
    for line in text.splitlines():
        if 'Terminal states' in line:
            segment = line
        elif 'terminal state' in line:
            segment = line.split('terminal state', 1)[1]
        else:
            continue
        for token in BACKTICK_RE.findall(segment):
            if re.fullmatch(r'[a-z][a-z0-9_-]*', token):
                statuses.add(token)
    return statuses


def _status_literals(text: str) -> Set[str]:
    statuses: Set[str] = set()
    for line in text.splitlines():
        if 'state' not in line.lower():
            continue
        statuses.update(STATUS_LITERAL_RE.findall(line))
    return statuses


def _referenced_paths(text: str) -> Set[str]:
    paths: Set[str] = set()
    for token in BACKTICK_RE.findall(text):
        cleaned = token.strip()
        if PATH_RE.match(cleaned):
            paths.add(cleaned)
    return paths


def _read_text(path: Path) -> str:
    return path.read_text(encoding='utf-8')


def lint_repo(repo_root: Path) -> List[str]:
    repo_root = Path(repo_root)
    errors: List[str] = []
    try:
        issue_statuses = _issue_status_enum(repo_root / 'schemas' / 'state.schema.json')
    except (OSError, ValueError, json.JSONDecodeError) as e:
        return [str(e)]

    documented_terminals: Set[str] = set()
    status_literals: Set[str] = set()
    referenced_paths: Set[str] = set()
    for md_path in _markdown_files(repo_root):
        try:
            text = _read_text(md_path)
        except OSError as e:
            errors.append(f'{md_path}: cannot read: {e}')
            continue
        documented_terminals.update(_terminal_statuses_from_reference(text))
        status_literals.update(_status_literals(text))
        referenced_paths.update(_referenced_paths(text))

    missing_documented = sorted(documented_terminals - issue_statuses)
    for status in missing_documented:
        errors.append(f'state.schema.json issues.*.status enum is missing documented terminal state: {status}')

    missing_literals = sorted(status_literals - issue_statuses)
    for status in missing_literals:
        errors.append(f'state.schema.json issues.*.status enum is missing documented status literal: {status}')

    documented_terminal_reference = documented_terminals - ACTIVE_ISSUE_STATUSES
    schema_terminals = issue_statuses - ACTIVE_ISSUE_STATUSES
    missing_from_reference = sorted(schema_terminals - documented_terminal_reference)
    for status in missing_from_reference:
        errors.append(f'tools/reference-codes.md terminal states do not document schema terminal status: {status}')

    for rel_path in sorted(referenced_paths):
        if not (repo_root / rel_path).exists():
            errors.append(f'documented path does not exist: {rel_path}')

    return errors


def main(argv: Iterable[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description='Lint Antlia workflow docs against schemas and script paths')
    parser.add_argument('--repo-root', default=Path(__file__).resolve().parents[2], type=Path)
    args = parser.parse_args(list(argv) if argv is not None else None)

    errors = lint_repo(args.repo_root)
    if errors:
        for error in errors:
            print(f'WORKFLOW_CONTRACT_ERROR: {error}', file=sys.stderr)
        return 1
    print('ok')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
