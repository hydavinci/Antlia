"""Tests for validate_json.py schema validation logic."""
import json
import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', 'tools', 'scripts'))
from validate_json import validate


class TestTypeValidation(unittest.TestCase):
    """Test type checking in schema validation."""

    def test_string_type_pass(self):
        schema = {'properties': {'name': {'type': 'string'}}}
        errors = validate({'name': 'hello'}, schema)
        self.assertEqual(errors, [])

    def test_string_type_fail(self):
        schema = {'properties': {'name': {'type': 'string'}}}
        errors = validate({'name': 123}, schema)
        self.assertTrue(any('expected' in e for e in errors))

    def test_integer_type_pass(self):
        schema = {'properties': {'count': {'type': 'integer'}}}
        errors = validate({'count': 42}, schema)
        self.assertEqual(errors, [])

    def test_integer_rejects_bool(self):
        """bool is a subclass of int in Python — schema validation must reject it."""
        schema = {'properties': {'count': {'type': 'integer'}}}
        errors = validate({'count': True}, schema)
        self.assertTrue(any('bool' in e for e in errors))

    def test_boolean_type_pass(self):
        schema = {'properties': {'flag': {'type': 'boolean'}}}
        errors = validate({'flag': True}, schema)
        self.assertEqual(errors, [])

    def test_boolean_rejects_int(self):
        """int should not pass boolean validation."""
        schema = {'properties': {'flag': {'type': 'boolean'}}}
        errors = validate({'flag': 1}, schema)
        self.assertTrue(any('int' in e for e in errors))

    def test_union_type_integer_or_null(self):
        schema = {'properties': {'val': {'type': ['integer', 'null']}}}
        self.assertEqual(validate({'val': 42}, schema), [])
        self.assertEqual(validate({'val': None}, schema), [])

    def test_union_type_integer_or_boolean(self):
        """When both integer and boolean are in the union, both should pass."""
        schema = {'properties': {'val': {'type': ['integer', 'boolean']}}}
        self.assertEqual(validate({'val': 42}, schema), [])
        self.assertEqual(validate({'val': True}, schema), [])

    def test_number_type_accepts_float(self):
        schema = {'properties': {'score': {'type': 'number'}}}
        errors = validate({'score': 3.14}, schema)
        self.assertEqual(errors, [])

    def test_array_type(self):
        schema = {'properties': {'items': {'type': 'array'}}}
        errors = validate({'items': [1, 2, 3]}, schema)
        self.assertEqual(errors, [])

    def test_object_type(self):
        schema = {'properties': {'meta': {'type': 'object'}}}
        errors = validate({'meta': {'a': 1}}, schema)
        self.assertEqual(errors, [])

    def test_top_level_type_fail(self):
        schema = {'type': 'object', 'properties': {}}
        errors = validate([], schema)
        self.assertTrue(any('expected' in e for e in errors))


class TestRequiredFields(unittest.TestCase):
    """Test required field validation."""

    def test_missing_required_field(self):
        schema = {'required': ['name', 'age'], 'properties': {}}
        errors = validate({'name': 'test'}, schema)
        self.assertTrue(any('age' in e and 'missing' in e for e in errors))

    def test_all_required_present(self):
        schema = {'required': ['name'], 'properties': {'name': {'type': 'string'}}}
        errors = validate({'name': 'test'}, schema)
        self.assertEqual(errors, [])


class TestEnumValidation(unittest.TestCase):
    """Test enum constraint validation."""

    def test_valid_enum_value(self):
        schema = {'properties': {'status': {'enum': ['ok', 'error']}}}
        errors = validate({'status': 'ok'}, schema)
        self.assertEqual(errors, [])

    def test_invalid_enum_value(self):
        schema = {'properties': {'status': {'enum': ['ok', 'error']}}}
        errors = validate({'status': 'unknown'}, schema)
        self.assertTrue(any('not in' in e for e in errors))


class TestPatternValidation(unittest.TestCase):
    """Test regex pattern validation."""

    def test_matching_pattern(self):
        schema = {'properties': {'slug': {'type': 'string', 'pattern': r'^[a-z_]+$'}}}
        errors = validate({'slug': 'hello_world'}, schema)
        self.assertEqual(errors, [])

    def test_non_matching_pattern(self):
        schema = {'properties': {'slug': {'type': 'string', 'pattern': r'^[a-z_]+$'}}}
        errors = validate({'slug': 'Hello World!'}, schema)
        self.assertTrue(any('pattern' in e for e in errors))

    def test_pattern_cache_reuse(self):
        """Calling validate twice with same pattern should use cache."""
        schema = {'properties': {'s': {'type': 'string', 'pattern': r'^\d+$'}}}
        validate({'s': '123'}, schema)
        errors = validate({'s': 'abc'}, schema)
        self.assertTrue(any('pattern' in e for e in errors))


class TestMinMaxValidation(unittest.TestCase):
    """Test minimum/maximum numeric constraints."""

    def test_minimum_pass(self):
        schema = {'properties': {'age': {'type': 'integer', 'minimum': 0}}}
        errors = validate({'age': 5}, schema)
        self.assertEqual(errors, [])

    def test_minimum_fail(self):
        schema = {'properties': {'age': {'type': 'integer', 'minimum': 0}}}
        errors = validate({'age': -1}, schema)
        self.assertTrue(any('minimum' in e for e in errors))

    def test_maximum_fail(self):
        schema = {'properties': {'score': {'type': 'integer', 'maximum': 100}}}
        errors = validate({'score': 101}, schema)
        self.assertTrue(any('maximum' in e for e in errors))


class TestNestedValidation(unittest.TestCase):
    """Test nested object and array item validation."""

    def test_nested_object(self):
        schema = {
            'properties': {
                'meta': {
                    'type': 'object',
                    'required': ['version'],
                    'properties': {
                        'version': {'type': 'string'}
                    }
                }
            }
        }
        errors = validate({'meta': {}}, schema)
        self.assertTrue(any('version' in e and 'missing' in e for e in errors))

    def test_array_items_validation(self):
        schema = {
            'properties': {
                'items': {
                    'type': 'array',
                    'items': {
                        'required': ['id'],
                        'properties': {'id': {'type': 'integer'}}
                    }
                }
            }
        }
        errors = validate({'items': [{'id': 1}, {}]}, schema)
        self.assertTrue(any('missing' in e for e in errors))

    def test_array_primitive_item_type_validation(self):
        schema = {
            'properties': {
                'items': {
                    'type': 'array',
                    'items': {'type': 'string'}
                }
            }
        }
        errors = validate({'items': ['ok', 42]}, schema)
        self.assertTrue(any('items[1]' in e and 'expected' in e for e in errors))

    def test_array_object_item_type_validation(self):
        schema = {
            'properties': {
                'items': {
                    'type': 'array',
                    'items': {
                        'type': 'object',
                        'properties': {'id': {'type': 'integer'}}
                    }
                }
            }
        }
        errors = validate({'items': [{'id': 1}, 'bad']}, schema)
        self.assertTrue(any('items[1]' in e and 'expected' in e for e in errors))

    def test_array_items_local_ref_resolves(self):
        schema = {
            'type': 'object',
            'properties': {
                'definitions': {
                    'type': 'object',
                    'properties': {
                        'item': {
                            'type': 'object',
                            'required': ['name'],
                            'properties': {'name': {'type': 'string'}},
                        }
                    },
                },
                'items': {
                    'type': 'array',
                    'items': {'$ref': '#/properties/definitions/properties/item'},
                },
            },
        }

        errors = validate({'definitions': {'item': {}}, 'items': [{}]}, schema)

        self.assertTrue(any('.items[0].name: missing required field' in e for e in errors))

    def test_max_depth_exceeded(self):
        """Deeply nested structures should be capped at 50 levels."""
        # Build a deeply nested schema and data
        schema = {'properties': {'a': {'type': 'object', 'properties': {}}}}
        data = {'a': {}}
        inner_schema = schema['properties']['a']
        inner_data = data['a']
        for _ in range(55):
            inner_schema['properties'] = {'a': {'type': 'object', 'properties': {}}}
            inner_data['a'] = {}
            inner_schema = inner_schema['properties']['a']
            inner_data = inner_data['a']

        errors = validate(data, schema)
        self.assertTrue(any('depth' in e for e in errors))


class TestAdditionalProperties(unittest.TestCase):
    """Test additionalProperties validation."""

    def test_additional_properties_false(self):
        schema = {
            'properties': {'name': {'type': 'string'}},
            'additionalProperties': False,
        }
        errors = validate({'name': 'test', 'extra': 'bad'}, schema)
        self.assertTrue(any('additional' in e for e in errors))

    def test_additional_properties_typed(self):
        schema = {
            'properties': {'name': {'type': 'string'}},
            'additionalProperties': {'type': 'integer'},
        }
        errors = validate({'name': 'test', 'count': 'not_int'}, schema)
        self.assertTrue(any('expected integer' in e for e in errors))

    def test_additional_properties_schema_is_validated_recursively(self):
        schema = {
            'type': 'object',
            'additionalProperties': {
                'type': 'object',
                'required': ['status'],
                'properties': {
                    'status': {'type': 'string', 'enum': ['pending', 'fixed']},
                },
            },
        }

        missing_errors = validate({'issue1': {}}, schema)
        enum_errors = validate({'issue1': {'status': 'disabled_test'}}, schema)

        self.assertTrue(any('issue1.status' in e and 'missing' in e for e in missing_errors))
        self.assertTrue(any('issue1.status=disabled_test not in' in e for e in enum_errors))


class TestNullHandling(unittest.TestCase):
    """Test null value handling."""

    def test_null_allowed(self):
        schema = {'properties': {'val': {'type': ['string', 'null']}}}
        errors = validate({'val': None}, schema)
        self.assertEqual(errors, [])

    def test_null_not_allowed(self):
        schema = {'properties': {'val': {'type': 'string'}}}
        errors = validate({'val': None}, schema)
        self.assertTrue(any('null' in e for e in errors))


class TestDateTimeFormat(unittest.TestCase):
    """Test date-time format validation."""

    def test_valid_datetime(self):
        schema = {'properties': {'ts': {'type': 'string', 'format': 'date-time'}}}
        errors = validate({'ts': '2024-01-15T10:30:00Z'}, schema)
        self.assertEqual(errors, [])

    def test_invalid_datetime(self):
        schema = {'properties': {'ts': {'type': 'string', 'format': 'date-time'}}}
        errors = validate({'ts': 'not-a-date'}, schema)
        self.assertTrue(any('date-time' in e for e in errors))


class TestCheckedInSchemas(unittest.TestCase):
    """Regression tests for checked-in schema features used by Antlia."""

    def test_state_schema_accepts_documented_disabled_test_status(self):
        repo_root = Path(__file__).resolve().parents[2]
        with open(repo_root / 'schemas' / 'state.schema.json') as f:
            schema = json.load(f)

        data = {
            'pr_id': 123,
            'branch': 'feature/test',
            'phase': 'test_failure',
            'last_poll': '2026-06-24T10:30:00Z',
            'parallel': 2,
            'orchestrator': {
                'slots': [{'id': 0, 'status': 'idle'}],
                'fix_queue': [],
                'active_fixers': {'builder': [], 'tester': []},
                'active_reviewers': [],
            },
            'issues': {
                'TF;browser_tests.exe': {
                    'status': 'disabled_test',
                    'issue_type': 'test_failure',
                    'pipeline_group': 'Blocking',
                    'attempts': 1,
                    'error_category': 'assertion_failure',
                }
            },
        }

        self.assertEqual(validate(data, schema), [])

    def test_state_schema_rejects_unknown_issue_status(self):
        repo_root = Path(__file__).resolve().parents[2]
        with open(repo_root / 'schemas' / 'state.schema.json') as f:
            schema = json.load(f)

        data = {
            'pr_id': 123,
            'branch': 'feature/test',
            'phase': 'build_break',
            'last_poll': '2026-06-24T10:30:00Z',
            'parallel': 1,
            'orchestrator': {
                'slots': [{'id': 0, 'status': 'idle'}],
                'fix_queue': [],
                'active_fixers': {'builder': [], 'tester': []},
                'active_reviewers': [],
            },
            'issues': {'BB;foo.obj': {'status': 'surprise'}},
        }

        errors = validate(data, schema)

        self.assertTrue(any('issues.BB;foo.obj.status=surprise not in' in e for e in errors))

    def test_checked_in_schema_golden_samples_are_valid(self):
        repo_root = Path(__file__).resolve().parents[2]
        samples = {
            'issue.schema.json': {
                'uniqueLookup': 'Build;foo.obj',
                'description': 'compile failed',
                'pipeline_group': 'Blocking',
                'platform_match': True,
                'build_target_hint': {
                    'target': 'foo.obj',
                    'error': 'compile failed',
                    'error_category': 'unknown',
                },
            },
            'notes.schema.json': {
                'issue_key': 'Build;foo.obj',
                'issue_slug': 'Build_foo.obj',
                'issue_type': 'build_break',
                'branch': 'feature/test',
                'reproduced': True,
                'fix_summary': 'Updated include.',
                'files_changed': ['src/foo.cc'],
            },
            'investigation.schema.json': {
                'issue_key': 'Build;foo.obj',
                'issue_slug': 'Build_foo.obj',
                'issue_type': 'build_break',
                'reproduced': True,
            },
            'review.schema.json': {
                'verdict': 'approved',
                'feedback': 'Looks correct.',
                'confidence': 'high',
                'score': 95,
                'grade': 'A',
                'risk_level': 'low',
                'dimensions': {
                    'fix_accuracy_correctness': 'pass',
                    'safety': 'pass',
                    'minimality': 'pass',
                    'readability_style': 'pass',
                    'build_platform': 'pass',
                },
            },
            'pull_result.schema.json': {
                'platform': 'windows',
                'fetched_at': '2026-06-24T10:30:00Z',
                'build_breaks': [
                    {
                        'uniqueLookup': 'Build;foo.obj',
                        'uniqueLookupNormalized': 'build;foo.obj',
                        'description': 'compile failed',
                        'pipeline_group': 'Blocking',
                        'platform_match': True,
                        'build_target_hint': {
                            'target': 'foo.obj',
                            'error': 'compile failed',
                            'error_category': 'unknown',
                        },
                    },
                ],
                'test_failures': [],
            },
        }

        for schema_name, sample in samples.items():
            with self.subTest(schema=schema_name):
                with open(repo_root / 'schemas' / schema_name) as f:
                    schema = json.load(f)
                self.assertEqual(validate(sample, schema), [])

    def test_pull_result_schema_requires_target_hint_for_test_failures(self):
        repo_root = Path(__file__).resolve().parents[2]
        with open(repo_root / 'schemas' / 'pull_result.schema.json') as f:
            schema = json.load(f)

        data = {
            'platform': 'windows',
            'fetched_at': '2026-06-24T10:30:00Z',
            'build_breaks': [],
            'test_failures': [
                {
                    'uniqueLookup': 'Test;browser_tests.exe',
                    'uniqueLookupNormalized': 'test;browser_tests.exe',
                    'description': 'failure',
                    'pipeline_group': 'Blocking',
                    'platform_match': True,
                }
            ],
        }

        errors = validate(data, schema)

        self.assertTrue(any('test_failures[0].build_target_hint' in e for e in errors))


if __name__ == '__main__':
    unittest.main()
