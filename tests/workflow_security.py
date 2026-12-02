#!/usr/bin/env python3
"""Static GitHub Actions least-privilege and Native host-device policy gate."""
from pathlib import Path
import ast
import os
import re
import shlex
import stat
import subprocess
import unittest

ROOT = Path(__file__).resolve().parents[1]


class WorkflowSecurity(unittest.TestCase):
    def installer_commands(self, text, job_name):
        """Read direct installer commands from unconditional steps in one job."""
        # A custom default shell can remove Actions' fail-fast behavior.
        self.assertNotRegex(text, r'(?m)^defaults:')
        jobs = text.split('\njobs:', 1)[1]
        job = re.search(
            rf'(?ms)^  {re.escape(job_name)}:\s*\n(.*?)(?=^  [\w-]+:\s*$|\Z)',
            jobs,
        )
        self.assertIsNotNone(job, job_name)
        job = job.group(1)
        self.assertNotRegex(job, r'(?m)^    (?:if|continue-on-error|defaults):')
        scripts = {
            'tests/native_installer.py', 'tests/native_installer_multidisk.py',
            'tests/native_installer_clone_negative.py', 'tests/native_installer_negative.py',
        }
        commands = []
        for step in re.split(r'(?m)^      - ', job)[1:]:
            lines = step.splitlines()
            for index, line in enumerate(lines):
                match = re.fullmatch(r'        run: (.+)', line)
                if not match:
                    continue
                if match.group(1) == '|':
                    run_lines = []
                    for run_line in lines[index + 1:]:
                        if run_line and not run_line.startswith('          '):
                            break
                        run_lines.append(run_line.strip())
                else:
                    run_lines = [match.group(1)]
                parsed = [shlex.split(item, comments=True) for item in run_lines if item.strip()]
                parsed = [item for item in parsed if item]
                if not any(len(item) >= 2 and item[0] == 'python3'
                           and item[1] in scripts for item in parsed):
                    continue
                self.assertNotRegex(step, r'(?m)^        (?:if|continue-on-error|shell):')
                for item in parsed:
                    self.assertGreaterEqual(len(item), 2)
                    self.assertEqual(item[0], 'python3')
                    self.assertIn(item[1], scripts)
                    self.assertEqual(len(item[2:]) % 2, 0, item)
                    args = dict(zip(item[2::2], item[3::2]))
                    self.assertEqual(len(args) * 2, len(item[2:]), item)
                    self.assertTrue(all(re.fullmatch(r'[\w./-]+', value)
                                        for value in args.values()), item)
                    expected = {'--qemu'}
                    if item[1] != 'tests/native_installer_negative.py':
                        expected.add('--boot')
                        self.assertIn(args.get('--boot'), {'bios', 'uefi'}, item)
                        if args['--boot'] == 'uefi':
                            expected.update({'--uefi-code', '--uefi-vars'})
                    self.assertEqual(set(args), expected, item)
                    commands.append((item[1], args.get('--boot')))
        return commands

    def test_actions_are_immutable_and_untrusted_prs_are_read_only(self):
        for workflow in (ROOT / '.github/workflows').glob('*.yml'):
            text = workflow.read_text()
            self.assertNotIn('pull_request_target:', text, workflow)
            for action in re.findall(r'^\s*uses:\s*([^\s#]+)', text, re.MULTILINE):
                if action.startswith('./'):
                    continue
                self.assertRegex(action, r'^[^@]+@[0-9a-f]{40}$', workflow)
            if 'pull_request:' in text:
                before_jobs = text.split('\njobs:', 1)[0]
                self.assertNotRegex(before_jobs, r'contents:\s*write', workflow)

    def test_native_workflows_never_target_host_block_devices(self):
        for workflow in (ROOT / '.github/workflows').glob('native-*.yml'):
            text = workflow.read_text()
            self.assertNotRegex(text, r'/dev/(?:sd[a-z]|nvme\d+n\d+|loop\d+)', workflow)
            self.assertNotIn('pull_request_target:', text, workflow)
            self.assertNotIn('secrets.', text, workflow)

    def test_installer_build_changes_trigger_dynamic_gates(self):
        for name in [
            'native-installer-e2e.yml',
            'native-installer-adversarial.yml',
            'native-cross-host.yml',
            'native-reproducibility.yml',
        ]:
            text = (ROOT / '.github/workflows' / name).read_text()
            triggers = re.search(
                r'(?ms)^on:[ \t]*\n(.*?)(?=^[\w-]+:[ \t]*(?:\n|$)|\Z)', text
            )
            self.assertIsNotNone(triggers, name)
            event = re.search(r'(?m)^  pull_request:[ \t]*\n((?:^    .*\n|^\n)*)',
                              triggers.group(1))
            self.assertIsNotNone(event, name)
            paths = re.search(r'(?m)^    paths: (\[[^\n]*\])\s*$', event.group(1))
            self.assertIsNotNone(paths, name)
            patterns = ast.literal_eval(paths.group(1))
            # Do not approximate Actions' ordered negative-glob semantics.
            self.assertFalse(any(pattern.startswith('!') for pattern in patterns), name)
            for path in ['Cargo.toml', 'Cargo.lock', 'rust-toolchain.toml',
                         'native/installer/**', 'configs/**', 'patches/**',
                         'system/overlay/**', 'system/native/**', 'system/native-installer/**',
                         'scripts/build.sh', 'scripts/prepare-buildroot-tree.sh',
                         'scripts/clean-buildroot-git-cache.sh',
                         'scripts/validate-release-rootfs.py']:
                self.assertIn(path, patterns, name)
            if name in ('native-installer-e2e.yml', 'native-installer-adversarial.yml'):
                for path in ['scripts/check-native-installer-sandbox.py',
                             'scripts/prepare-ci-bubblewrap.sh', 'tests/qemu_smoke.py']:
                    self.assertIn(path, patterns, name)
                self.assertIn('tests/native_*', patterns, name)
            if name == 'native-reproducibility.yml':
                self.assertIn('tests/native_installer_fat_order.py', patterns, name)

    def test_installer_sandbox_probe_runs_before_the_build(self):
        for name in ('native-installer-e2e.yml', 'native-installer-adversarial.yml'):
            text = (ROOT / '.github/workflows' / name).read_text()
            job = text.split('\njobs:', 1)[1]
            self.assertNotRegex(job, r'(?m)^    (?:if|continue-on-error|defaults):')
            steps = re.split(r'(?m)^      - ', job)[1:]
            commands = ['sh scripts/prepare-ci-bubblewrap.sh',
                        'python3 scripts/check-native-installer-sandbox.py',
                        'python3 tests/native_qemu_firmware.py --qemu /usr/bin/qemu-system-x86_64',
                        './scripts/build.sh --target native-installer --jobs 4']
            positions = []
            for command in commands:
                matching = [index for index, step in enumerate(steps)
                            if re.search(r'(?m)^        run: ' + re.escape(command) + r'$', step)]
                self.assertEqual(len(matching), 1, (name, command))
                step = steps[matching[0]]
                self.assertNotRegex(step, r'(?m)^        (?:if|continue-on-error|shell):')
                positions.append(matching[0])
            self.assertEqual(positions, sorted(positions), name)

    def test_both_base_installs_exist_before_multidisk_acceptance(self):
        text = (ROOT / '.github/workflows/native-installer-e2e.yml').read_text()
        commands = self.installer_commands(text, 'bios-uefi')
        installs = [('tests/native_installer.py', mode) for mode in ('bios', 'uefi')]
        consumers = [(script, mode)
                     for script in ('tests/native_installer_multidisk.py',
                                    'tests/native_installer_clone_negative.py')
                     for mode in ('bios', 'uefi')]
        for command in installs + consumers:
            self.assertEqual(commands.count(command), 1, command)
        for install in installs:
            for consumer in consumers:
                self.assertLess(commands.index(install), commands.index(consumer))

    def test_adversarial_negative_has_a_bios_install_first(self):
        text = (ROOT / '.github/workflows/native-installer-adversarial.yml').read_text()
        commands = self.installer_commands(text, 'negative')
        install = ('tests/native_installer.py', 'bios')
        negative = ('tests/native_installer_negative.py', None)
        self.assertEqual(commands.count(install), 1)
        self.assertEqual(commands.count(negative), 1)
        self.assertLess(commands.index(install), commands.index(negative))

    def test_policy_checks_committed_diff_and_generated_boundaries(self):
        text = (ROOT / '.github/workflows/native-security-policy.yml').read_text()
        event_header = text.split('\njobs:', 1)[0]
        self.assertIn('fetch-depth: 0', text)
        self.assertIn('git diff --check "origin/$GITHUB_BASE_REF...HEAD"', text)
        self.assertIn('PUSH_BEFORE: ${{ github.event.before }}', text)
        self.assertIn('DEFAULT_BRANCH: ${{ github.event.repository.default_branch }}', text)
        self.assertIn('git hash-object -t tree /dev/null', text)
        self.assertNotRegex(event_header, r'(?m)^\s+paths:')

    def test_tracked_tree_excludes_generated_outputs_and_credentials(self):
        raw = subprocess.run(['git', 'ls-files', '-z'], cwd=ROOT, check=True,
                             capture_output=True).stdout
        tracked = [os.fsdecode(path) for path in raw.split(b'\0') if path]
        root_outputs = {
            'buildroot', 'output', 'host-tools', 'dl', 'images', 'qemu-run',
            'target', 'staging', 'sysroot', 'target-rootfs', 'build',
        }
        generated_directories = {
            '.build', 'deriveddata', 'xcuserdata', '.venv', 'venv',
            '.cache', '__pycache__', 'target',
        }
        generated_suffixes = {
            '.ext2', '.img', '.qcow2', '.raw', '.bzimage', '.o', '.obj',
            '.a', '.so', '.log', '.pid', '.sock', '.pyc', '.xcuserstate',
            '.efi', '.fd', '.elf', '.dll', '.dylib', '.exe', '.class',
        }
        credential_suffixes = {
            '.key', '.p12', '.pfx', '.mobileprovision', '.provisionprofile',
        }
        violations = []
        private_key_re = re.compile(
            re.escape(b'-----' + b'BEGIN ') +
            rb'(?:(?:RSA|DSA|EC|OPENSSH|ENCRYPTED) )?PRIVATE KEY' +
            re.escape(b'-----')
        )
        for label in (b'', b'RSA ', b'EC ', b'OPENSSH ', b'ENCRYPTED '):
            self.assertIsNotNone(private_key_re.search(
                b'-----' + b'BEGIN ' + label + b'PRIVATE KEY' + b'-----'
            ))
        for name in tracked:
            parts = name.split('/')
            folded = [part.casefold() for part in parts]
            base = folded[-1]
            if (folded[0] in root_outputs or
                    (len(parts) == 1 and base in {'moos-admin-release.tar', 'moos-admin-release.tar.sig'}) or
                    any(part in {item.casefold() for item in generated_directories}
                        for part in folded[:-1]) or
                    any(base.endswith(suffix) for suffix in generated_suffixes) or
                    re.search(r'\.so\.\d', base) or
                    any(base == item or base.startswith(item + '.')
                        for item in ('id_rsa', 'id_ed25519')) or
                    base.endswith(tuple(credential_suffixes)) or
                    'secrets' in folded or 'credentials' in folded or
                    (base.startswith('.env') and base != '.env.example')):
                violations.append(name)
                continue
            path = ROOT.joinpath(*parts)
            info = path.lstat()
            if info.st_size <= 4 * 1024 * 1024 and stat.S_ISREG(info.st_mode):
                if private_key_re.search(path.read_bytes()):
                    violations.append(name)
        self.assertEqual(violations, [], 'tracked generated/credential inputs: ' + repr(violations))

        ignored_tracked = subprocess.run(
            ['git', 'ls-files', '-ci', '--exclude-standard', '-z'], cwd=ROOT,
            check=True, capture_output=True
        ).stdout
        self.assertEqual(ignored_tracked, b'', 'tracked files match generated/secret ignore rules')

        ignore = (ROOT / '.gitignore').read_text()
        for rule in ['/buildroot/', '/output/', '/host-tools/', '/dl/', '/images/',
                     '/qemu-run/', '/target/', '/staging/', '/sysroot/',
                     '/target-rootfs/', '/build/', '*.ext2', '*.img', '*.qcow2',
                     '*.raw', '*.bzImage', '*.o', '*.obj', '*.a', '*.so', '*.so.*',
                     '*.pyc', '*.log', '*.pid', '*.sock', '*.swp', '*.swo',
                     '.cache/', '.pytest_cache/', '__pycache__/', '*.xcuserstate',
                     '/moos-admin-release.tar', '/moos-admin-release.tar.sig',
                     '*.key', '*.p12', '*.pfx', '*.mobileprovision',
                     '*.provisionprofile', 'secrets/', 'credentials/', '.env',
                     '*.pem']:
            self.assertIn(rule, ignore.splitlines(), 'missing ignore rule: ' + rule)


if __name__ == '__main__':
    unittest.main()
