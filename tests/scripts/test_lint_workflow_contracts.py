"""Tests for workflow contract linting."""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', 'tools', 'scripts'))
import lint_workflow_contracts


class TestWorkflowContractLint(unittest.TestCase):
    def _write_state_schema(self, root: Path, statuses):
        schema_path = root / 'schemas' / 'state.schema.json'
        schema_path.parent.mkdir(parents=True)
        schema = {
            'properties': {
                'issues': {
                    'additionalProperties': {
                        'properties': {
                            'status': {'enum': statuses},
                        },
                    },
                },
            },
        }
        schema_path.write_text(json.dumps(schema), encoding='utf-8')

    def test_reports_documented_status_missing_from_state_schema(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._write_state_schema(root, ['pending', 'fixed'])
            tools_dir = root / 'tools'
            tools_dir.mkdir()
            (tools_dir / 'reference-codes.md').write_text(
                '**Terminal states:** `fixed`, `disabled_test`\n',
                encoding='utf-8',
            )

            errors = lint_workflow_contracts.lint_repo(root)

            self.assertTrue(any('disabled_test' in e for e in errors))

    def test_reports_missing_script_references(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._write_state_schema(root, ['pending', 'fixed'])
            tools_dir = root / 'tools'
            tools_dir.mkdir()
            (tools_dir / 'reference-codes.md').write_text(
                '**Terminal states:** `fixed`\nRun `tools/scripts/missing.py`.\n',
                encoding='utf-8',
            )

            errors = lint_workflow_contracts.lint_repo(root)

            self.assertTrue(any('tools/scripts/missing.py' in e for e in errors))

    def test_current_repo_workflow_contracts_are_consistent(self):
        repo_root = Path(__file__).resolve().parents[2]

        errors = lint_workflow_contracts.lint_repo(repo_root)

        self.assertEqual(errors, [])


if __name__ == '__main__':
    unittest.main()
