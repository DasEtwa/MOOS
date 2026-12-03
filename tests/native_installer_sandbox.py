#!/usr/bin/env python3
"""The preflight must reject failed and ineffective sandbox executables."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
PROBE = ROOT / 'scripts/check-native-installer-sandbox.py'
PREPARE = ROOT / 'scripts/prepare-ci-bubblewrap.sh'


class InstallerSandboxProbe(unittest.TestCase):
    def test_failed_or_ineffective_bwrap_fails_closed(self):
        with tempfile.TemporaryDirectory(prefix='moos-sandbox-probe-test-') as directory:
            fake = Path(directory) / 'bwrap'
            env = os.environ.copy()
            env['PATH'] = directory + os.pathsep + env.get('PATH', '')
            for body in ('exit 1', 'exit 0'):
                with self.subTest(body=body):
                    fake.write_text('#!/bin/sh\n' + body + '\n')
                    fake.chmod(0o755)
                    result = subprocess.run([sys.executable, str(PROBE)], env=env,
                                            capture_output=True, text=True, timeout=10)
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn('sandbox unavailable', result.stderr)

    def test_unverified_archive_is_not_extracted_or_added_to_path(self):
        with tempfile.TemporaryDirectory(prefix='moos-bwrap-source-test-') as directory:
            root = Path(directory)
            fake_bin = root / 'bin'
            fake_bin.mkdir()
            fake_curl = fake_bin / 'curl'
            fake_curl.write_text(
                '#!/bin/sh\n'
                'while [ "$#" -gt 0 ]; do\n'
                '  if [ "$1" = -o ]; then printf tampered > "$2"; exit 0; fi\n'
                '  shift\n'
                'done\nexit 1\n'
            )
            fake_tar = fake_bin / 'tar'
            fake_tar.write_text('#!/bin/sh\nprintf extracted > "$TEST_MARKER"\nexit 1\n')
            fake_curl.chmod(0o755)
            fake_tar.chmod(0o755)
            github_path = root / 'github-path'
            github_path.write_text('')
            marker = root / 'extracted'
            env = os.environ.copy()
            env.update(PATH=str(fake_bin) + os.pathsep + env.get('PATH', ''),
                       RUNNER_TEMP=str(root), GITHUB_PATH=str(github_path),
                       TEST_MARKER=str(marker))
            result = subprocess.run(['sh', str(PREPARE)], env=env,
                                    capture_output=True, text=True, timeout=10)
            self.assertNotEqual(result.returncode, 0)
            self.assertFalse(marker.exists(), 'unverified archive was extracted')
            self.assertEqual(github_path.read_text(), '')


if __name__ == '__main__':
    unittest.main()
