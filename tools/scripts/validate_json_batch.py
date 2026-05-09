"""Batch-validate multiple Antlia JSON files against their schemas in one vpython3 call.

Usage:
    vpython3 ${PLUGIN_TOOLS}/scripts/validate_json_batch.py \
        --pairs <file1>:<schema_name1> <file2>:<schema_name2> ... \
        --schema-dir <path_to_schemas_dir>

Returns: 'ok' if all pass, otherwise prints VALIDATION_ERROR lines and exits 1.

This avoids N separate vpython3 cold starts (400-700ms each) by validating
all files in a single process invocation.
"""
import argparse
import json
import sys
from typing import List

# Reuse the existing validation logic
from validate_json import validate


def main() -> None:
    parser = argparse.ArgumentParser(description='Batch validate Antlia JSON files')
    parser.add_argument('--pairs', nargs='+', required=True,
                        help='file:schema_name pairs (e.g. /path/to/notes.json:notes)')
    parser.add_argument('--schema-dir', required=True,
                        help='Directory containing <schema_name>.schema.json files')
    args = parser.parse_args()

    all_errors: List[str] = []
    schema_cache = {}

    for pair in args.pairs:
        if ':' not in pair:
            all_errors.append(f'VALIDATION_ERROR: invalid pair format: {pair} (expected file:schema_name)')
            continue

        file_path, schema_name = pair.rsplit(':', 1)

        # Cache schemas to avoid re-reading
        if schema_name not in schema_cache:
            schema_path = f'{args.schema_dir}/{schema_name}.schema.json'
            try:
                with open(schema_path) as f:
                    schema_cache[schema_name] = json.load(f)
            except Exception as e:
                all_errors.append(f'VALIDATION_ERROR: {file_path}: cannot read schema {schema_path}: {e}')
                continue

        try:
            with open(file_path) as f:
                data = json.load(f)
        except Exception as e:
            all_errors.append(f'VALIDATION_ERROR: {file_path}: cannot read: {e}')
            continue

        errors = validate(data, schema_cache[schema_name])
        for err in errors[:5]:  # limit per file
            all_errors.append(f'VALIDATION_ERROR: {file_path}: {err}')

    if all_errors:
        for e in all_errors:
            print(e, file=sys.stderr)
        sys.exit(1)

    print('ok')


if __name__ == '__main__':
    main()
