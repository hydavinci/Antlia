"""Validate an Antlia JSON file against its schema.

Usage:
    vpython3 ${PLUGIN_TOOLS}/scripts/validate_json.py \
        --file <path> --schema <path>

Returns: 'ok' on success, exits 1 with VALIDATION_ERROR on failure.

Supports a subset of JSON Schema Draft-07:
    - required, properties, type (including union), enum
    - pattern (regex), format (date-time), minimum/maximum
    - additionalProperties, nested objects, array items
"""
import argparse
import json
import re
import sys
from typing import Any, Dict, List, Tuple, Union


TYPE_MAP: Dict[str, Union[type, Tuple[type, ...]]] = {
    'string': str, 'integer': int, 'boolean': bool,
    'array': list, 'object': dict, 'number': (int, float),
}

# ISO 8601 date-time pattern (simplified)
_DATETIME_RE = re.compile(
    r'^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}(\.\d+)?(Z|[+-]\d{2}:\d{2})?$'
)

# Cache compiled regex patterns from schemas to avoid recompilation on repeated validations
_PATTERN_CACHE: Dict[str, 're.Pattern[str]'] = {}


def _get_pattern(pattern_str: str) -> 're.Pattern[str]':
    """Get a compiled regex pattern, using cache to avoid recompilation."""
    if pattern_str not in _PATTERN_CACHE:
        _PATTERN_CACHE[pattern_str] = re.compile(pattern_str)
    return _PATTERN_CACHE[pattern_str]


def _resolve_ref(schema: Dict[str, Any], root_schema: Dict[str, Any]) -> Dict[str, Any]:
    """Resolve a local JSON Schema $ref such as #/properties/foo/items."""
    ref = schema.get('$ref') if isinstance(schema, dict) else None
    if not ref:
        return schema
    if not isinstance(ref, str) or not ref.startswith('#/'):
        raise ValueError(f'unsupported $ref: {ref}')

    target: Any = root_schema
    for raw_part in ref[2:].split('/'):
        part = raw_part.replace('~1', '/').replace('~0', '~')
        if not isinstance(target, dict) or part not in target:
            raise ValueError(f'unresolved $ref: {ref}')
        target = target[part]
    if not isinstance(target, dict):
        raise ValueError(f'$ref does not resolve to a schema object: {ref}')
    return target


def _type_errors(value: Any, type_spec: Any, path: str) -> List[str]:
    """Return schema type validation errors for a value."""
    errors: List[str] = []
    if not type_spec:
        return errors

    types = type_spec if isinstance(type_spec, list) else [type_spec]
    allow_null = 'null' in types
    non_null_types = [t for t in types if t != 'null']
    allowed_types = tuple(
        t for name in non_null_types
        for t in (TYPE_MAP.get(name, ()),)
        if t
    )

    if value is None and not allow_null:
        errors.append(f'{path}: got null but null not allowed')
    elif value is not None and allowed_types and not isinstance(value, allowed_types):
        expected_label = types[0] if len(types) == 1 else types
        errors.append(f'{path}: expected {expected_label}, got {type(value).__name__}')
    # null-only type: only None is valid
    elif value is not None and not non_null_types and allow_null:
        errors.append(f'{path}: expected null, got {type(value).__name__}')
    # bool/int disambiguation: Python bool is a subclass of int,
    # so isinstance(True, int) is True. Reject bool when integer
    # is expected and reject int when boolean is expected.
    elif value is not None:
        if isinstance(value, bool) and 'boolean' not in non_null_types and 'integer' in non_null_types:
            errors.append(f'{path}: expected integer, got bool')
        elif isinstance(value, int) and not isinstance(value, bool) and 'boolean' in non_null_types and 'integer' not in non_null_types:
            errors.append(f'{path}: expected boolean, got int')

    return errors


def validate(
    data: Any,
    schema: Dict[str, Any],
    path: str = '',
    _depth: int = 0,
    _root_schema: Dict[str, Any] = None,
) -> List[str]:
    """Validate data against a JSON schema (subset of Draft-07).

    Args:
        _depth: Internal recursion depth counter to prevent stack overflow
                on malformed/deeply nested JSON (max 50 levels).
    """
    errors: List[str] = []
    root_schema = _root_schema or schema
    if _depth > 50:
        errors.append(f'{path}: exceeded max nesting depth (50)')
        return errors
    try:
        schema = _resolve_ref(schema, root_schema)
    except ValueError as e:
        errors.append(f'{path or "$"}: {e}')
        return errors
    current_path = path or '$'

    # Constraints on the current schema. Property validation below keeps its
    # direct checks for scalar properties, but these root-level checks are
    # needed when validate() is called recursively for additionalProperties or
    # array items.
    if 'enum' in schema and data not in schema['enum']:
        errors.append(f'{current_path}={data} not in {schema["enum"]}')
    if 'pattern' in schema and isinstance(data, str):
        if not _get_pattern(schema['pattern']).search(data):
            errors.append(f'{current_path}: "{data}" does not match pattern /{schema["pattern"]}/')
    if schema.get('format') == 'date-time' and isinstance(data, str):
        if not _DATETIME_RE.match(data):
            errors.append(f'{current_path}: "{data}" is not a valid date-time')
    if isinstance(data, (int, float)):
        if 'minimum' in schema and data < schema['minimum']:
            errors.append(f'{current_path}: {data} < minimum {schema["minimum"]}')
        if 'maximum' in schema and data > schema['maximum']:
            errors.append(f'{current_path}: {data} > maximum {schema["maximum"]}')

    errors.extend(_type_errors(data, schema.get('type'), path or '$'))
    if isinstance(data, list) and 'items' in schema:
        item_schema = schema['items']
        for i, item in enumerate(data):
            item_path = f'{current_path}[{i}]' if current_path != '$' else f'$[{i}]'
            errors.extend(validate(item, item_schema, item_path, _depth + 1, root_schema))
        return errors
    if not isinstance(data, dict):
        return errors

    # Required fields
    for r in schema.get('required', []):
        if r not in data:
            errors.append(f'{path}.{r}: missing required field')

    # Property validation
    props = schema.get('properties', {})
    for key, prop in props.items():
        if key not in data:
            continue
        try:
            prop = _resolve_ref(prop, root_schema)
        except ValueError as e:
            errors.append(f'{path}.{key}: {e}')
            continue
        val = data[key]
        field_path = f'{path}.{key}'

        # Enum check
        if 'enum' in prop and val not in prop['enum']:
            errors.append(f'{field_path}={val} not in {prop["enum"]}')

        # Type check (supports union types via list)
        errors.extend(_type_errors(val, prop.get('type'), field_path))

        # Pattern check (regex) — uses cache to avoid recompilation
        if 'pattern' in prop and isinstance(val, str):
            if not _get_pattern(prop['pattern']).search(val):
                errors.append(f'{field_path}: "{val}" does not match pattern /{prop["pattern"]}/')

        # Format check (date-time)
        if prop.get('format') == 'date-time' and isinstance(val, str):
            if not _DATETIME_RE.match(val):
                errors.append(f'{field_path}: "{val}" is not a valid date-time')

        # Minimum / maximum (numbers)
        if isinstance(val, (int, float)):
            if 'minimum' in prop and val < prop['minimum']:
                errors.append(f'{field_path}: {val} < minimum {prop["minimum"]}')
            if 'maximum' in prop and val > prop['maximum']:
                errors.append(f'{field_path}: {val} > maximum {prop["maximum"]}')

        # Recurse into nested objects
        if isinstance(val, dict) and ('properties' in prop or 'additionalProperties' in prop):
            errors.extend(validate(val, prop, field_path, _depth + 1, root_schema))

        # Validate array items
        if isinstance(val, list) and 'items' in prop:
            item_schema = prop['items']
            for i, item in enumerate(val):
                item_path = f'{field_path}[{i}]'
                errors.extend(validate(item, item_schema, item_path, _depth + 1, root_schema))

    # additionalProperties check
    additional = schema.get('additionalProperties')
    if additional is False:
        defined_keys = set(props.keys())
        extra = set(data.keys()) - defined_keys
        for k in extra:
            errors.append(f'{path}.{k}: unexpected additional property')
    elif isinstance(additional, dict):
        defined_keys = set(props.keys())
        for k, v in data.items():
            if k not in defined_keys:
                field_path = f'{path}.{k}' if path else f'.{k}'
                errors.extend(validate(v, additional, field_path, _depth + 1, root_schema))

    return errors


def main() -> None:
    """Parse args and run schema validation on a JSON file."""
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
