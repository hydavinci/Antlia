"""Tests for Antlia hook log redaction.

These tests execute the bash hooks only when bash and jq are available. Windows
machines without a functional bash skip them; CI Linux covers the behavior.
"""
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[2]


def _require_bash_with_jq():
    bash = shutil.which('bash')
    if not bash:
        raise unittest.SkipTest('bash is not available')
    try:
        subprocess.run(
            [bash, '-lc', 'command -v jq >/dev/null'],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=5,
        )
    except Exception as exc:
        raise unittest.SkipTest(f'bash/jq unavailable: {exc}') from exc
    return bash


class TestHookRedaction(unittest.TestCase):
    def test_pre_and_post_hooks_redact_tokens_from_logs(self):
        bash = _require_bash_with_jq()
        secret = 'eyJhbGciOiJSUzI1NiJ9.secret-token-value'
        post_secret = 'pump-token-value-1234567890'

        with tempfile.TemporaryDirectory() as tmp:
            env = os.environ.copy()
            env['ANTLIA_HOOKS'] = '1'
            env['REPO_ROOT'] = tmp
            env['HOME'] = tmp

            pre_input = {
                'tool_name': 'Bash',
                'tool_input': {
                    'command': f'curl -H "Authorization: Bearer {secret}" https://example.test',
                    'description': f'ado_token={secret}',
                },
            }
            post_input = {
                'tool_name': 'antlia_poll',
                'tool_input': {'pr_id': '123', 'pump_token': post_secret},
                'tool_output': {'status': 'ok', 'result': f'Bearer {post_secret}'},
            }

            subprocess.run(
                [bash, str(REPO_ROOT / 'hooks' / 'pre-tool-use')],
                input=json.dumps(pre_input),
                text=True,
                check=True,
                env=env,
                timeout=10,
            )
            subprocess.run(
                [bash, str(REPO_ROOT / 'hooks' / 'post-tool-use')],
                input=json.dumps(post_input),
                text=True,
                check=True,
                env=env,
                timeout=10,
            )

            log_text = '\n'.join(p.read_text() for p in Path(tmp, '.antlia').glob('*'))

        self.assertNotIn(secret, log_text)
        self.assertNotIn(post_secret, log_text)
        self.assertIn('<redacted>', log_text)


if __name__ == '__main__':
    unittest.main()
