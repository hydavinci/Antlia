"""Validate an Antlia JSON file against its schema.

Usage:
    vpython3 ${PLUGIN_TOOLS}/scripts/validate_json.py \
        --file <path> --schema <path>

Returns: 'ok' on success, exits 1 with VALIDATION_ERROR on failure.
"""
import argparse
import json
import sys


TYPE_MAP = {
    'string': str, 'integer': int, 'boolean': bool,
    'array': list, 'object': dict, 'number': (int, float),
}


def validate(data, schema, path=''):
    """Validate data against a JSON schema (subset of Draft-07)."""
    errors = []
    # Required fields
    for r in schema.get('required', []):
        if r not in data:
            errors.append(f'{path}.{r}: missing required field')
    # Property validation
    props = schema.get('properties', {})
    for key, prop in props.items():
        if key not in data:
            continue
        val = data[key]
        field_path = f'{path}.{key}'
        # Enum check
        if 'enum' in prop and val not in prop['enum']:
            errors.append(f'{field_path}={val} not in {prop["enum"]}')
        # Type check (supports union types via list)
        type_spec = prop.get('type')
        if type_spec:
            types = type_spec if isinstance(type_spec, list) else [type_spec]
            allowed_types = tuple(
                t for name in types if name != 'null'
                for t in (TYPE_MAP.get(name, ()),)
                if t  # skip unknown type names
            )
            allow_null = 'null' in types
            if val is None and not allow_null:
                errors.append(f'{field_path}: got null but null not allowed')
            elif val is not None and allowed_types and not isinstance(val, allowed_types):
                errors.append(f'{field_path}: expected {types}, got {type(val).__name__}')
        # Recurse into nested objects
        if isinstance(val, dict) and 'properties' in prop:
            errors.extend(validate(val, prop, field_path))
        # Validate array items
        if isinstance(val, list) and 'items' in prop:
            item_schema = prop['items']
            for i, item in enumerate(val):
                if isinstance(item, dict) and 'properties' in item_schema:
                    errors.extend(validate(item, item_schema, f'{field_path}[{i}]'))
    return errors


def main():
    parser = argparse.ArgumentParser(description='Validate Antlia JSON against schema')
    parser.add_argument('--file', required=True, help='Path to JSON file to validate')
    parser.add_argument('--schema', required=True, help='Path to JSON schema file')
    args = parser.parse_args()

    try:
        with open(args.file) as f:
            data = json.load(f)
        with open(args.schema) as f:
            schema = json.load(f)
    except Exception as e:
        print(f'VALIDATION_ERROR: Cannot read files: {e}', file=sys.stderr)
        sys.exit(1)

    errors = validate(data, schema)
    if errors:
        for e in errors[:10]:
            print(f'VALIDATION_ERROR: {e}', file=sys.stderr)
        sys.exit(1)

    print('ok')


if __name__ == '__main__':
    main()
