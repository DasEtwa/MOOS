#!/usr/bin/env python3
"""Native profile and executable launcher boundary regressions (no VM needed)."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

import native_boot
import native_disk

ROOT = Path(__file__).resolve().parents[1]
RUNNER = ROOT / "scripts/run-native-qemu.sh"


class NativePolicy(unittest.TestCase):
    def test_generated_output_links_rejected_before_writes(self):
        with tempfile.TemporaryDirectory() as temporary:
            workspace = Path(temporary)
            victim = workspace / 'unrelated-file'
            victim.write_bytes(b'preserve this file')
            environment = dict(os.environ, BINARIES_DIR=str(workspace), BUILD_DIR='not-used')
            for name in ['native-data.ext4', 'native-device.map', 'moos-native-x86_64.img']:
                output = workspace / name
                for link_type in ['symlink', 'hardlink']:
                    if link_type == 'symlink':
                        output.symlink_to(victim)
                    else:
                        output.hardlink_to(victim)
                    result = subprocess.run(['sh', str(ROOT / 'scripts/native-post-image.sh')],
                                            env=environment, capture_output=True, text=True)
                    self.assertEqual(result.returncode, 1)
                    self.assertIn('unsafe generated Native output', result.stderr)
                    self.assertEqual(victim.read_bytes(), b'preserve this file')
                    output.unlink()

    def test_release_only_build(self):
        result = subprocess.run(["sh", str(ROOT / "scripts/build.sh"), "--target", "native", "--profile", "development"], capture_output=True, text=True)
        self.assertEqual(result.returncode, 2)
        self.assertIn("locked release profile", result.stderr)
        config = (ROOT / "configs/moos_native_x86_64_defconfig").read_text()
        self.assertIn("# BR2_TARGET_ENABLE_ROOT_LOGIN is not set", config)
        self.assertNotIn('BR2_TARGET_GENERIC_ROOT_PASSWD=', config)
        self.assertIn('BR2_REPRODUCIBLE=y', config)
        self.assertIn('BR2_DOWNLOAD_FORCE_CHECK_HASHES=y', config)
        self.assertIn('BR2_TARGET_GRUB2_I386_PC=y', config)
        self.assertIn('BR2_TARGET_GRUB2_X86_64_EFI=y', config)
        self.assertNotIn('BR2_PACKAGE_PYTHON', config)

    def test_launcher_arguments_and_rejections(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "bin").mkdir()
            (root / "lib").mkdir()
            (root / "share/qemu").mkdir(parents=True)
            bios = root / "share/qemu/bios-256k.bin"
            bios.write_bytes(b"test BIOS")
            qemu = root / "bin/qemu-system-x86_64"
            qemu.write_text("#!/bin/sh\nexit 99\n")
            qemu.chmod(0o755)
            image = root / "disk with spaces.img"
            image.write_bytes(b"test")
            code, variables = root / "code.fd", root / "vars.fd"
            code.touch(); variables.touch()
            bwrap = root / "bin/bwrap"
            bwrap.write_text(
                '#!/bin/sh\nprintf "%s\\n" "$@" > "$NATIVE_CAPTURE"\n'
                'if [ -n "${NATIVE_SWAP_BIOS:-}" ]; then\n'
                '  mv "$NATIVE_SWAP_BIOS" "$NATIVE_SWAP_BIOS.pinned"\n'
                '  ln -s "$NATIVE_SWAP_TARGET" "$NATIVE_SWAP_BIOS"\n'
                '  cat <&3 > "$NATIVE_CAPTURE.bios"\n'
                'fi\n'
            )
            bwrap.chmod(0o755)
            capture = root / "capture"
            environment = dict(os.environ, PATH=str(root / "bin") + ":" + os.environ["PATH"], NATIVE_CAPTURE=str(capture))
            base = ["sh", str(RUNNER), "--qemu", str(qemu), "--image", str(image)]
            for boot in ["bios", "uefi"]:
                options = ["--boot", boot]
                if boot == "uefi":
                    options += ["--uefi-code", str(code), "--uefi-vars", str(variables)]
                subprocess.run(base + options, env=environment, check=True)
                arguments = capture.read_text().splitlines()
                for denied in ["-kernel", "-append", "--share-net", "--bind", "-enable-kvm"]:
                    self.assertNotIn(denied, arguments)
                self.assertIn("--unshare-all", arguments)
                self.assertIn("--unshare-cgroup", arguments)
                self.assertIn("stdio,id=native-console,mux=on,signal=off", arguments)
                self.assertIn("chardev:native-console", arguments)
                self.assertEqual(arguments[arguments.index("-monitor") + 1], "none")
                self.assertIn("file=/moos/native.img,if=virtio,snapshot=on,format=raw", arguments)
                self.assertIn(str(image), arguments)
                self.assertNotIn(str(ROOT), arguments)
                if boot == "uefi":
                    self.assertIn("if=pflash,format=raw,snapshot=on,file=/moos/vars.fd", arguments)
                    self.assertNotIn("-bios", arguments)
                else:
                    self.assertEqual(arguments[arguments.index("-bios") + 1], "/moos/bios.bin")
                    bios_index = arguments.index("/moos/bios.bin")
                    self.assertEqual(arguments[bios_index - 2:bios_index + 1],
                                     ["--ro-bind-fd", "3", "/moos/bios.bin"])
            swap_environment = dict(environment, NATIVE_SWAP_BIOS=str(bios),
                                    NATIVE_SWAP_TARGET=str(image))
            subprocess.run(base, env=swap_environment, check=True)
            self.assertEqual(capture.with_suffix(".bios").read_bytes(), b"test BIOS")
            bios.unlink()
            bios.with_name(bios.name + ".pinned").rename(bios)
            bios_link = bios.with_name("bios-hardlink")
            bios_link.hardlink_to(bios)
            self.assertEqual(subprocess.run(base, env=environment, capture_output=True).returncode, 1)
            bios_link.unlink()
            bios.rename(bios_link)
            bios.symlink_to(bios_link)
            self.assertEqual(subprocess.run(base, env=environment, capture_output=True).returncode, 1)
            bios.unlink()
            bios_link.rename(bios)
            subprocess.run(base + ["--network", "user"], env=environment, check=True)
            arguments = capture.read_text()
            self.assertIn("--share-net", arguments)
            self.assertNotIn("hostfwd", arguments)
            for options in [["--direct"], ["-kernel", "bad"], ["--network", "bridge"], ["--boot", "uefi"], ["--boot", "invalid"]]:
                self.assertEqual(subprocess.run(base + options, env=environment, capture_output=True).returncode, 2)
            self.assertEqual(subprocess.run(base + ['--test-writable-copy', str(ROOT)], env=environment, capture_output=True).returncode, 2)
            with tempfile.TemporaryDirectory(prefix='moos-native-persistence-', dir='/tmp') as disposable:
                workspace = Path(disposable)
                copy = workspace / 'disk.img'
                copy.write_bytes(b'disposable')
                copy.chmod(0o600)
                (workspace / '.disposable-native-copy').write_text('disposable-native-copy-v1\n')
                writable = ['sh', str(RUNNER), '--qemu', str(qemu), '--test-writable-copy', disposable]
                subprocess.run(writable, env=environment, check=True)
                arguments = capture.read_text().splitlines()
                self.assertEqual(arguments.count('--bind'), 1)
                self.assertEqual(arguments[arguments.index('--bind') + 1:arguments.index('--bind') + 3], [str(copy), '/moos/native.img'])
                self.assertIn('file=/moos/native.img,if=virtio,snapshot=off,format=raw', arguments)
                link = workspace / 'second.img'
                link.hardlink_to(copy)
                self.assertEqual(subprocess.run(writable, env=environment, capture_output=True).returncode, 2)
                link.unlink()
                copy.unlink()
                copy.symlink_to(image)
                self.assertEqual(subprocess.run(writable, env=environment, capture_output=True).returncode, 2)
            fake_id = root / "bin/id"
            fake_id.write_text("#!/bin/sh\nprintf '0\\n'\n")
            fake_id.chmod(0o755)
            self.assertEqual(subprocess.run(base, env=environment, capture_output=True).returncode, 2)
            build = subprocess.run(["sh", str(ROOT / "scripts/build.sh"), "--target", "native"], env=environment, capture_output=True, text=True)
            self.assertEqual(build.returncode, 2)
            self.assertIn("unprivileged user", build.stderr)

    def test_non_bootable_and_truncated_disks_fail(self):
        with tempfile.TemporaryDirectory() as temporary:
            image = Path(temporary) / "bad.img"
            with image.open('wb') as stream:
                stream.truncate(native_disk.DISK_SIZE)
            with self.assertRaisesRegex(ValueError, "boot signature"):
                native_boot.inspect_disk(image, Path("missing-debugfs"))
            image.write_bytes(bytes(512))
            with self.assertRaisesRegex(ValueError, "truncated"):
                native_boot.inspect_disk(image, Path("missing-debugfs"))


class NativeStatePolicy(unittest.TestCase):
    """Unprivileged end-to-end regressions for S20moos-state mount-flag enforcement."""

    GENERATED_UUID = '11111111-2222-4333-8444-555555555555'
    EXISTING_UUID = 'aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee'

    def _run_state_script(self, *, existing_identity=None, mount_behavior='busybox', umount_behavior='ok',
                          optional_fields='', fault_phase='', malformed_record=''):
        script_path = ROOT / 'system/native/overlay/etc/init.d/S20moos-state'
        source = script_path.read_text(encoding='utf-8')
        with tempfile.TemporaryDirectory(prefix='moos-native-state-test-') as temporary:
            root = Path(temporary)
            bin_dir = root / 'bin'
            bin_dir.mkdir()
            state_dir = root / 'state'
            state_dir.mkdir(mode=0o700)
            state_dir.chmod(0o700)
            state_version = state_dir / 'state-version'
            state_version.write_text('1\n', encoding='utf-8')
            state_version.chmod(0o600)
            if existing_identity is not None:
                identity_dir = state_dir / 'identity'
                identity_dir.mkdir(mode=0o700)
                identity_dir.chmod(0o700)
                identity_file = identity_dir / 'installation-id'
                identity_file.write_text(existing_identity + '\n', encoding='utf-8')
                identity_file.chmod(0o600)

            status_file = root / 'status'
            mountinfo = root / 'mountinfo'
            mountinfo.write_text('1 0 253:3 / / rw,relatime - ext4 /dev/vda3 rw\n', encoding='utf-8')
            mount_log = root / 'mount.log'
            mount_log.write_text('', encoding='utf-8')
            umount_count = root / 'umount.count'
            umount_count.write_text('0\n', encoding='utf-8')

            disk_dir = root / 'sys/devices/vda'
            part3 = disk_dir / 'vda3'
            part5 = disk_dir / 'vda5'
            part3.mkdir(parents=True)
            part5.mkdir(parents=True)
            (part3 / 'partition').write_text('3\n', encoding='utf-8')
            (part3 / 'uevent').write_text('PARTNAME=SYSTEM_A\n', encoding='utf-8')
            (part5 / 'partition').write_text('5\n', encoding='utf-8')
            (part5 / 'uevent').write_text('PARTNAME=DATA\n', encoding='utf-8')

            sys_block = root / 'sys/dev/block'
            sys_block.mkdir(parents=True)
            (sys_block / '253:3').symlink_to(part3)

            dev_dir = root / 'dev'
            dev_dir.mkdir()
            (dev_dir / 'vda5').write_bytes(b'')

            uuid_file = root / 'kernel-uuid'
            uuid_file.write_text(self.GENERATED_UUID + '\n', encoding='utf-8')

            uid = os.getuid()
            gid = os.getgid()
            real_stat = '/usr/bin/stat' if Path('/usr/bin/stat').exists() else '/bin/stat'
            (bin_dir / 'stat').write_text(
                f'#!/bin/sh\nout=$({real_stat} "$@")\n'
                f'printf "%s\\n" "$out" | sed "s/^{uid}:{gid}:/0:0:/"\n',
                encoding='utf-8',
            )
            (bin_dir / 'blkid').write_text(
                '#!/bin/sh\n'
                'printf \'%s: LABEL="MOOS_DATA" UUID="4d4f4f53-0000-4000-8000-000000000005" TYPE="ext4"\\n\' "$1"\n',
                encoding='utf-8',
            )
            (bin_dir / 'sync').write_text('#!/bin/sh\nexit 0\n', encoding='utf-8')
            (bin_dir / 'mountpoint').write_text(
                '#!/bin/sh\n'
                'target=$2\n'
                f'awk -v t="$target" \'$5 == t {{ found = 1 }} END {{ exit !found }}\' "{mountinfo}"\n',
                encoding='utf-8',
            )
            (bin_dir / 'umount').write_text(
                '#!/bin/sh\n'
                'set -eu\n'
                f'printf "umount %s\\n" "$*" >> "{mount_log}"\n'
                f'count=$(cat "{umount_count}")\n'
                'count=$((count + 1))\n'
                f'printf "%s\\n" "$count" > "{umount_count}"\n'
                'case "${TEST_UMOUNT_BEHAVIOR:-ok}" in\n'
                '  fail) exit 1 ;;\n'
                '  fail-second) if [ "$count" -ge 2 ]; then exit 1; fi ;;\n'
                '  noop) exit 0 ;;\n'
                'esac\n'
                f'awk -v t="$1" \'$5 != t\' "{mountinfo}" > "{mountinfo}.tmp"\n'
                f'mv "{mountinfo}.tmp" "{mountinfo}"\n',
                encoding='utf-8',
            )
            (bin_dir / 'mount').write_text(
                '#!/bin/sh\n'
                'set -eu\n'
                f'printf "mount %s\\n" "$*" >> "{mount_log}"\n'
                'fstype=ext4\n'
                'opts=""\n'
                'while [ $# -gt 0 ]; do\n'
                '  case "$1" in\n'
                '    -t) fstype=$2; shift 2 ;;\n'
                '    -o) opts=$2; shift 2 ;;\n'
                '    *) break ;;\n'
                '  esac\n'
                'done\n'
                'if [ $# -eq 2 ]; then src=$1; target=$2; else src=/dev/vda5; target=$1; fi\n'
                'is_remount=0\n'
                'case ",$opts," in *,remount,*) is_remount=1 ;; esac\n'
                'mode=ro\n'
                'case ",$opts," in *,rw,*) mode=rw ;; esac\n'
                'if [ "${TEST_FAULT_PHASE:-}" = initial ] && [ "$is_remount" -eq 1 ] && [ "$mode" = ro ]; then exit 0; fi\n'
                'sb_mode=$mode\n'
                'vfs_opts=$mode\n'
                'for f in nodev nosuid noexec; do\n'
                '  case ",$opts," in *,"$f",*) vfs_opts="$vfs_opts,$f" ;; esac\n'
                'done\n'
                'case "${TEST_MOUNT_BEHAVIOR:-busybox}" in\n'
                '  drop-rw-nodev)\n'
                '    if [ "$mode" = rw ]; then vfs_opts="rw,nosuid,noexec"; fi ;;\n'
                '  drop-rw-nosuid)\n'
                '    if [ "$mode" = rw ]; then vfs_opts="rw,nodev,noexec"; fi ;;\n'
                '  drop-rw-noexec)\n'
                '    if [ "$mode" = rw ]; then vfs_opts="rw,nodev,nosuid"; fi ;;\n'
                '  rw-sb-ro)\n'
                '    if [ "$mode" = rw ]; then sb_mode=ro; fi ;;\n'
                '  drop-ro-noexec)\n'
                '    if [ "$mode" = ro ]; then vfs_opts="ro,nodev,nosuid"; fi ;;\n'
                '  drop-ext4-ro-noexec)\n'
                '    if [ "$fstype" = ext4 ] && [ "$mode" = ro ]; then vfs_opts="ro,nodev,nosuid"; fi ;;\n'
                '  ineffective-ro-remount-leaves-rw)\n'
                '    if [ "$mode" = rw ]; then vfs_opts="rw,nodev,nosuid"; fi\n'
                '    if [ "$is_remount" -eq 1 ] && [ "$mode" = ro ]; then\n'
                '      # Simulated successful exit 0 remount that leaves mount rw.\n'
                '      exit 0\n'
                '    fi ;;\n'
                '  ineffective-ro-remount-and-unsafe-tmpfs)\n'
                '    if [ "$mode" = rw ]; then vfs_opts="rw,nodev,nosuid"; fi\n'
                '    if [ "$is_remount" -eq 1 ] && [ "$mode" = ro ]; then exit 0; fi\n'
                '    if [ "$fstype" = tmpfs ]; then vfs_opts="rw,nodev,nosuid,noexec"; sb_mode=rw; fi ;;\n'
                '  fail-ro-remount-and-unsafe-tmpfs)\n'
                '    if [ "$mode" = rw ]; then vfs_opts="rw,nodev,nosuid"; fi\n'
                '    if [ "$is_remount" -eq 1 ] && [ "$mode" = ro ]; then exit 1; fi\n'
                '    if [ "$fstype" = tmpfs ]; then vfs_opts="ro,nodev,nosuid"; fi ;;\n'
                'esac\n'
                'opt_sep="-"\n'
                'if [ -n "${TEST_OPTIONAL_FIELDS:-}" ]; then opt_sep="${TEST_OPTIONAL_FIELDS} -"; fi\n'
                f'awk -v t="$target" \'$5 != t\' "{mountinfo}" > "{mountinfo}.tmp"\n'
                f'printf "2 1 253:5 / %s %s,relatime %s %s %s %s\\n" "$target" "$vfs_opts" "$opt_sep" "$fstype" "$src" "$sb_mode" >> "{mountinfo}.tmp"\n'
                'inject=0\n'
                'if [ "${TEST_FAULT_PHASE:-}" = initial ] && [ "$is_remount" -eq 0 ] && [ "$fstype" = ext4 ]; then inject=1; fi\n'
                'if [ "${TEST_FAULT_PHASE:-}" = blocked-remount ] && [ "$is_remount" -eq 1 ] && [ "$mode" = ro ]; then inject=1; fi\n'
                'if [ "$inject" -eq 1 ]; then\n'
                '  case "${TEST_MALFORMED_RECORD:-}" in\n'
                f'    truncated) printf "3 2 253:6 / %s\\n" "${{target%?}}" >> "{mountinfo}.tmp" ;;\n'
                f'    extra-delimiter) printf "3 2 253:6 /  %s rw,nodev,nosuid - ext4 /dev/vda6 rw\\n" "$target" >> "{mountinfo}.tmp" ;;\n'
                '  esac\n'
                'fi\n'
                f'mv "{mountinfo}.tmp" "{mountinfo}"\n',
                encoding='utf-8',
            )
            for tool in ['stat', 'blkid', 'sync', 'mountpoint', 'umount', 'mount']:
                (bin_dir / tool).chmod(0o755)

            rewrites = [
                ('PATH=/sbin:/bin:/usr/sbin:/usr/bin', f'PATH={bin_dir}:/sbin:/bin:/usr/sbin:/usr/bin'),
                ('STATE=/var/lib/moos', f'STATE={state_dir}'),
                ('STATUS=/run/moos-native-state', f'STATUS={status_file}'),
                ('/proc/self/mountinfo', str(mountinfo)),
                ('/sys/dev/block', str(sys_block)),
                ('data_device="/dev/', f'data_device="{dev_dir}/'),
                ('[ -b "$data_device" ]', '[ -f "$data_device" ]'),
                ('if=/dev/random', 'if=/dev/zero'),
                ('/proc/sys/kernel/random/uuid', str(uuid_file)),
            ]
            patched = source
            for old, new in rewrites:
                self.assertIn(old, patched, f'expected {old!r} in S20moos-state')
                patched = patched.replace(old, new)
            test_script = root / 'S20moos-state'
            test_script.write_text(patched, encoding='utf-8')
            test_script.chmod(0o755)

            env = dict(
                os.environ,
                TEST_MOUNT_BEHAVIOR=mount_behavior,
                TEST_UMOUNT_BEHAVIOR=umount_behavior,
                TEST_OPTIONAL_FIELDS=optional_fields,
                TEST_FAULT_PHASE=fault_phase,
                TEST_MALFORMED_RECORD=malformed_record,
            )
            result = subprocess.run(['sh', str(test_script), 'start'], env=env, capture_output=True, text=True)
            identity_path = state_dir / 'identity/installation-id'
            return {
                'returncode': result.returncode,
                'stdout': result.stdout,
                'stderr': result.stderr,
                'status': status_file.read_text(encoding='utf-8').strip() if status_file.exists() else None,
                'mount_calls': mount_log.read_text(encoding='utf-8').splitlines(),
                'mountinfo': mountinfo.read_text(encoding='utf-8'),
                'state_dir': str(state_dir),
                'identity': identity_path.read_text(encoding='utf-8').strip() if identity_path.exists() else None,
                'config_exists': (state_dir / 'config').exists(),
            }

    def _run_mount_flags_ok(self, mountinfo_text, expected_mode='ro', expected_fs='ext4', *,
                            awk_stub=None, cat_stub=None, missing_mountinfo=False):
        """Exercise S20moos-state's real mount_flags_ok() against synthetic mountinfo inputs."""
        script_path = ROOT / 'system/native/overlay/etc/init.d/S20moos-state'
        source = script_path.read_text(encoding='utf-8')
        start = source.index('mount_flags_ok() {')
        end = source.index('\ncase "${1:-}" in', start)
        func_source = source[start:end]
        with tempfile.TemporaryDirectory(prefix='moos-mount-flags-test-') as temporary:
            root = Path(temporary)
            mountinfo = root / 'mountinfo'
            if not missing_mountinfo:
                mountinfo.write_text(mountinfo_text, encoding='utf-8')
            patched_func = func_source.replace('/proc/self/mountinfo', str(mountinfo))
            path_prefix = ''
            if awk_stub is not None or cat_stub is not None:
                bin_dir = root / 'bin'
                bin_dir.mkdir()
                for tool, contents in [('awk', awk_stub), ('cat', cat_stub)]:
                    if contents is not None:
                        stub = bin_dir / tool
                        stub.write_text(contents, encoding='utf-8')
                        stub.chmod(0o755)
                path_prefix = f'PATH={bin_dir}:$PATH\nexport PATH\n'
            harness = root / 'harness.sh'
            harness.write_text(
                '#!/bin/sh\n'
                'set -eu\n'
                f'{path_prefix}'
                'STATE=/var/lib/moos\n'
                f'{patched_func}\n'
                'mount_flags_ok "$1" "$2"\n',
                encoding='utf-8',
            )
            harness.chmod(0o755)
            return subprocess.run(['sh', str(harness), expected_mode, expected_fs], capture_output=True, text=True)

    def test_writable_remount_retains_hardening_flags(self):
        outcome = self._run_state_script(mount_behavior='busybox')
        self.assertEqual(outcome['returncode'], 0, outcome['stderr'])
        self.assertEqual(outcome['status'], 'READY')
        self.assertIn('DATA READY at /var/lib/moos; schema 1; identity READY', outcome['stdout'])
        self.assertEqual(outcome['identity'], self.GENERATED_UUID)
        self.assertTrue(outcome['config_exists'])
        self.assertTrue(
            any('remount,rw,nodev,nosuid,noexec' in call for call in outcome['mount_calls']),
            outcome['mount_calls'],
        )
        self.assertIn('rw,nodev,nosuid,noexec,relatime - ext4', outcome['mountinfo'])

    def test_writable_remount_accepts_valid_kernel_optional_fields(self):
        outcome = self._run_state_script(mount_behavior='busybox', optional_fields='shared:1 master:2')
        self.assertEqual(outcome['returncode'], 0, outcome['stderr'])
        self.assertEqual(outcome['status'], 'READY')
        self.assertEqual(outcome['identity'], self.GENERATED_UUID)
        self.assertIn('rw,nodev,nosuid,noexec,relatime shared:1 master:2 - ext4', outcome['mountinfo'])

    def test_missing_remount_flags_block_and_revoke_writes(self):
        for behavior in ('drop-rw-nodev', 'drop-rw-nosuid', 'drop-rw-noexec', 'rw-sb-ro'):
            with self.subTest(behavior=behavior):
                outcome = self._run_state_script(mount_behavior=behavior)
                self.assertEqual(outcome['returncode'], 0, outcome['stderr'])
                self.assertEqual(outcome['status'], 'BLOCKED')
                self.assertIn('DATA NOT AVAILABLE (DATA mount flags unsafe); stateful services BLOCKED', outcome['stdout'])
                self.assertIsNone(outcome['identity'])
                self.assertFalse(outcome['config_exists'])
                self.assertTrue(
                    any('remount,ro,nodev,nosuid,noexec' in call for call in outcome['mount_calls']),
                    outcome['mount_calls'],
                )
                self.assertIn('ro,nodev,nosuid,noexec,relatime - ext4', outcome['mountinfo'])

    def test_missing_remount_flags_preserve_existing_identity(self):
        outcome = self._run_state_script(existing_identity=self.EXISTING_UUID, mount_behavior='drop-rw-noexec')
        self.assertEqual(outcome['returncode'], 0, outcome['stderr'])
        self.assertEqual(outcome['status'], 'BLOCKED')
        self.assertEqual(outcome['identity'], self.EXISTING_UUID)
        self.assertFalse(outcome['config_exists'])
        self.assertTrue(
            any('remount,ro,nodev,nosuid,noexec' in call for call in outcome['mount_calls']),
            outcome['mount_calls'],
        )

    def test_missing_initial_ro_flags_block_before_rw(self):
        # When both ext4 and tmpfs drop noexec, blocked() must reject the unsafe
        # remount postcondition, unmount both unsafe mounts, and report honestly.
        outcome = self._run_state_script(mount_behavior='drop-ro-noexec')
        self.assertEqual(outcome['returncode'], 0, outcome['stderr'])
        self.assertEqual(outcome['status'], 'BLOCKED')
        self.assertIn('DATA readonly mount flags unsafe', outcome['stdout'])
        self.assertIn('MOOS Native state: readonly blocker unavailable; services MUST remain blocked', outcome['stdout'])
        self.assertFalse(any('remount,rw' in call for call in outcome['mount_calls']), outcome['mount_calls'])
        self.assertTrue(any(call.startswith('umount ') for call in outcome['mount_calls']), outcome['mount_calls'])
        self.assertNotIn(outcome['state_dir'], outcome['mountinfo'])
        self.assertIsNone(outcome['identity'])

    def test_unsafe_initial_ext4_ro_falls_back_to_verified_tmpfs(self):
        outcome = self._run_state_script(mount_behavior='drop-ext4-ro-noexec')
        self.assertEqual(outcome['returncode'], 0, outcome['stderr'])
        self.assertEqual(outcome['status'], 'BLOCKED')
        self.assertIn('DATA readonly mount flags unsafe', outcome['stdout'])
        self.assertNotIn('readonly enforcement failed', outcome['stdout'])
        self.assertNotIn('readonly blocker unavailable', outcome['stdout'])
        self.assertTrue(any(call.startswith('umount ') for call in outcome['mount_calls']), outcome['mount_calls'])
        self.assertIn('ro,nodev,nosuid,noexec,relatime - tmpfs tmpfs ro', outcome['mountinfo'])
        self.assertIsNone(outcome['identity'])

    def test_ineffective_ro_remount_leaving_rw_unmounts_and_falls_back(self):
        outcome = self._run_state_script(
            existing_identity=self.EXISTING_UUID,
            mount_behavior='ineffective-ro-remount-leaves-rw',
        )
        self.assertEqual(outcome['returncode'], 0, outcome['stderr'])
        self.assertEqual(outcome['status'], 'BLOCKED')
        self.assertEqual(outcome['identity'], self.EXISTING_UUID)
        self.assertFalse(outcome['config_exists'])
        self.assertNotIn('readonly enforcement failed', outcome['stdout'])
        self.assertNotIn('readonly blocker unavailable', outcome['stdout'])
        self.assertTrue(any('remount,ro,nodev,nosuid,noexec' in call for call in outcome['mount_calls']), outcome['mount_calls'])
        self.assertTrue(any(call.startswith('umount ') for call in outcome['mount_calls']), outcome['mount_calls'])
        self.assertIn('ro,nodev,nosuid,noexec,relatime - tmpfs tmpfs ro', outcome['mountinfo'])

    def test_ineffective_ro_remount_and_failed_unmount_reports_enforcement_failure(self):
        for umount_behavior in ('fail', 'noop'):
            with self.subTest(umount_behavior=umount_behavior):
                outcome = self._run_state_script(
                    existing_identity=self.EXISTING_UUID,
                    mount_behavior='ineffective-ro-remount-leaves-rw',
                    umount_behavior=umount_behavior,
                )
                self.assertEqual(outcome['returncode'], 0, outcome['stderr'])
                self.assertEqual(outcome['status'], 'BLOCKED')
                self.assertEqual(outcome['identity'], self.EXISTING_UUID)
                self.assertFalse(outcome['config_exists'])
                self.assertIn('MOOS Native state: readonly enforcement failed', outcome['stdout'])
                self.assertFalse(any('-t tmpfs' in call for call in outcome['mount_calls']), outcome['mount_calls'])

    def test_unsafe_fallback_tmpfs_is_unmounted_and_reported(self):
        for mount_behavior in ('ineffective-ro-remount-and-unsafe-tmpfs', 'fail-ro-remount-and-unsafe-tmpfs'):
            with self.subTest(mount_behavior=mount_behavior):
                outcome = self._run_state_script(mount_behavior=mount_behavior)
                self.assertEqual(outcome['returncode'], 0, outcome['stderr'])
                self.assertEqual(outcome['status'], 'BLOCKED')
                self.assertIn('MOOS Native state: readonly blocker unavailable; services MUST remain blocked', outcome['stdout'])
                self.assertNotIn(outcome['state_dir'], outcome['mountinfo'])
                self.assertIsNone(outcome['identity'])

    def test_unsafe_fallback_tmpfs_unmount_failure_reports_enforcement_failure(self):
        outcome = self._run_state_script(
            mount_behavior='fail-ro-remount-and-unsafe-tmpfs',
            umount_behavior='fail-second',
        )
        self.assertEqual(outcome['returncode'], 0, outcome['stderr'])
        self.assertEqual(outcome['status'], 'BLOCKED')
        self.assertIn('MOOS Native state: readonly enforcement failed', outcome['stdout'])
        self.assertIn('MOOS Native state: readonly blocker unavailable; services MUST remain blocked', outcome['stdout'])
        self.assertIsNone(outcome['identity'])

    def test_malformed_upper_mount_blocks_startup_before_writes(self):
        for malformed in ('truncated', 'extra-delimiter'):
            with self.subTest(malformed=malformed):
                outcome = self._run_state_script(
                    fault_phase='initial', malformed_record=malformed, umount_behavior='fail',
                )
                self.assertEqual(outcome['returncode'], 0, outcome['stderr'])
                self.assertEqual(outcome['status'], 'BLOCKED')
                self.assertIn('DATA readonly mount flags unsafe', outcome['stdout'])
                self.assertIn('MOOS Native state: readonly enforcement failed', outcome['stdout'])
                self.assertFalse(any('remount,rw' in call for call in outcome['mount_calls']), outcome['mount_calls'])
                self.assertTrue(any(call.startswith('umount ') for call in outcome['mount_calls']), outcome['mount_calls'])
                self.assertIsNone(outcome['identity'])
                self.assertFalse(outcome['config_exists'])
                malformed_prefix = f"3 2 253:6 / {outcome['state_dir'][:-1]}" if malformed == 'truncated' else f"3 2 253:6 /  {outcome['state_dir']}"
                self.assertIn(malformed_prefix, outcome['mountinfo'])

    def test_malformed_upper_mount_reports_failed_blocked_enforcement(self):
        for malformed in ('truncated', 'extra-delimiter'):
            for umount_behavior in ('fail', 'noop'):
                with self.subTest(malformed=malformed, umount_behavior=umount_behavior):
                    outcome = self._run_state_script(
                        existing_identity=self.EXISTING_UUID, mount_behavior='drop-rw-noexec',
                        fault_phase='blocked-remount', malformed_record=malformed,
                        umount_behavior=umount_behavior,
                    )
                    self.assertEqual(outcome['returncode'], 0, outcome['stderr'])
                    self.assertEqual(outcome['status'], 'BLOCKED')
                    self.assertIn('DATA mount flags unsafe', outcome['stdout'])
                    self.assertIn('MOOS Native state: readonly enforcement failed', outcome['stdout'])
                    self.assertTrue(any(call.startswith('umount ') for call in outcome['mount_calls']), outcome['mount_calls'])
                    self.assertFalse(any('-t tmpfs' in call for call in outcome['mount_calls']), outcome['mount_calls'])
                    self.assertEqual(outcome['identity'], self.EXISTING_UUID)
                    self.assertFalse(outcome['config_exists'])
                    malformed_prefix = f"3 2 253:6 / {outcome['state_dir'][:-1]}" if malformed == 'truncated' else f"3 2 253:6 /  {outcome['state_dir']}"
                    self.assertIn(malformed_prefix, outcome['mountinfo'])

    def test_mount_flags_ok_accepts_valid_kernel_mountinfo_formats(self):
        valid_cases = [
            ('ext4-ro', 'ro', 'ext4', '1 0 253:3 / / rw,relatime - ext4 /dev/vda3 rw\n2 1 253:5 / /var/lib/moos ro,nodev,nosuid,noexec,relatime - ext4 /dev/vda5 ro\n'),
            ('ext4-rw-optional-fields', 'rw', 'ext4', '2 1 253:5 / /var/lib/moos rw,nodev,nosuid,noexec,relatime shared:1 master:2 unbindable - ext4 /dev/vda5 rw,data=ordered\n'),
            ('tmpfs-ro-optional-fields', 'ro', 'tmpfs', '9 1 0:30 / /var/lib/moos ro,nosuid,nodev,noexec,relatime shared:4 - tmpfs tmpfs ro,size=4k,mode=000\n'),
            (
                'unrelated-escaped-paths-unknown-optional-and-hyphen-source', 'ro', 'ext4',
                r'10 1 0:44 /root\040name\011tab\012line\134slash /mnt/space\040and\134slash rw,relatime shared:4 future:7 - fuse.sshfs - rw,user_id=1000,group_id=1000' + '\n'
                '2 1 253:5 / /var/lib/moos ro,nodev,nosuid,noexec - ext4 /dev/vda5 ro\n'
                '11 1 0:45 / /mnt/carriage\rreturn rw,nosuid,nodev - tmpfs none rw,size=1024k,mode=755\n'
                '12 1 0:4 net:[4026531993] /run/netns/test rw - nsfs nsfs rw\n',
            ),
        ]
        for name, mode, fstype, content in valid_cases:
            with self.subTest(name=name):
                result = self._run_mount_flags_ok(content, mode, fstype)
                self.assertEqual(result.returncode, 0, result.stderr)

    def test_mount_flags_ok_rejects_synthetic_abnormal_mountinfo(self):
        # Kernel mountinfo is normally well formed; these synthetic fault cases
        # verify fail-closed parsing for missing, duplicate, malformed, truncated,
        # ambiguous, or mismatched records.
        invalid_cases = [
            ('empty', 'ro', 'ext4', ''),
            ('missing-target', 'ro', 'ext4', '1 0 253:3 / / rw,relatime - ext4 /dev/vda3 rw\n'),
            (
                'truncated-upper-mountpoint', 'ro', 'ext4',
                '2 1 253:5 / /var/lib/moos ro,nodev,nosuid,noexec - ext4 /dev/vda5 ro\n'
                '3 2 253:6 / /var/lib/mo\n',
            ),
            (
                'extra-delimiter-upper-mountpoint', 'ro', 'ext4',
                '2 1 253:5 / /var/lib/moos ro,nodev,nosuid,noexec - ext4 /dev/vda5 ro\n'
                '3 2 253:6 /  /var/lib/moos rw,nodev,nosuid - ext4 /dev/vda6 rw\n',
            ),
            (
                'malformed-unrelated-before-target', 'ro', 'ext4',
                'bad 1 0:1 / /other rw - tmpfs none rw\n'
                '2 1 253:5 / /var/lib/moos ro,nodev,nosuid,noexec - ext4 /dev/vda5 ro\n',
            ),
            (
                'truncated-unrelated-after-target', 'ro', 'ext4',
                '2 1 253:5 / /var/lib/moos ro,nodev,nosuid,noexec - ext4 /dev/vda5 ro\n'
                '3 1 0:3 / /other rw - tmpfs none\n',
            ),
            (
                'tab-in-unrelated-vfs-options', 'ro', 'ext4',
                '2 1 253:5 / /var/lib/moos ro,nodev,nosuid,noexec - ext4 /dev/vda5 ro\n'
                '3 2 253:6 / /other rw\tnodev - ext4 /dev/vda6 rw\n',
            ),
            (
                'tab-shifted-unrelated-ext4-root', 'ro', 'ext4',
                '2 1 253:5 / /var/lib/moos ro,nodev,nosuid,noexec - ext4 /dev/vda5 ro\n'
                '3 2 253:6 /\t/var/lib/moos /other rw - ext4 /dev/vda6 rw\n',
            ),
            (
                'bad-unrelated-tmpfs-root-escape', 'ro', 'ext4',
                '2 1 253:5 / /var/lib/moos ro,nodev,nosuid,noexec - ext4 /dev/vda5 ro\n'
                '3 2 0:45 /bad\\041root /other rw - tmpfs none rw\n',
            ),
            (
                'tab-in-unrelated-optional-fields', 'ro', 'ext4',
                '2 1 253:5 / /var/lib/moos ro,nodev,nosuid,noexec - ext4 /dev/vda5 ro\n'
                '3 2 253:6 / /other rw shared:1\tmaster:2 - ext4 /dev/vda6 rw\n',
            ),
            (
                'tab-in-unrelated-filesystem-type', 'ro', 'ext4',
                '2 1 253:5 / /var/lib/moos ro,nodev,nosuid,noexec - ext4 /dev/vda5 ro\n'
                '3 2 253:6 / /other rw - ext4\t/var/lib/moos /dev/vda6 rw\n',
            ),
            (
                'missing-unrelated-vfs-mode', 'ro', 'ext4',
                '2 1 253:5 / /var/lib/moos ro,nodev,nosuid,noexec - ext4 /dev/vda5 ro\n'
                '3 2 253:6 / /other /var/lib/moos - ext4 /dev/vda6 rw\n',
            ),
            (
                'missing-unrelated-superblock-mode', 'ro', 'ext4',
                '2 1 253:5 / /var/lib/moos ro,nodev,nosuid,noexec - ext4 /dev/vda5 ro\n'
                '3 2 253:6 / /other rw - ext4 /dev/vda6 nodev\n',
            ),
            (
                'bad-unrelated-mountpoint-escape', 'ro', 'ext4',
                '2 1 253:5 / /var/lib/moos ro,nodev,nosuid,noexec - ext4 /dev/vda5 ro\n'
                '3 2 253:6 / /other\\041bad rw - ext4 /dev/vda6 rw\n',
            ),
            ('unterminated-target', 'ro', 'ext4', '2 1 253:5 / /var/lib/moos ro,nodev,nosuid,noexec - ext4 /dev/vda5 ro'),
            ('blank-record-after-target', 'ro', 'ext4', '2 1 253:5 / /var/lib/moos ro,nodev,nosuid,noexec - ext4 /dev/vda5 ro\n\n'),
            (
                'duplicate-target',
                'ro',
                'ext4',
                '2 1 253:5 / /var/lib/moos rw,relatime - ext4 /dev/vda5 rw\n'
                '3 2 253:5 / /var/lib/moos ro,nodev,nosuid,noexec,relatime - ext4 /dev/vda5 ro\n',
            ),
            (
                'duplicate-valid-target',
                'ro',
                'ext4',
                '2 1 253:5 / /var/lib/moos ro,nodev,nosuid,noexec,relatime - ext4 /dev/vda5 ro\n'
                '3 2 253:5 / /var/lib/moos ro,nodev,nosuid,noexec,relatime - ext4 /dev/vda5 ro\n',
            ),
            ('bad-mount-id', 'ro', 'ext4', 'x 1 253:5 / /var/lib/moos ro,nodev,nosuid,noexec - ext4 /dev/vda5 ro\n'),
            ('bad-parent-id', 'ro', 'ext4', '2 y 253:5 / /var/lib/moos ro,nodev,nosuid,noexec - ext4 /dev/vda5 ro\n'),
            ('bad-major-minor', 'ro', 'ext4', '2 1 253 / /var/lib/moos ro,nodev,nosuid,noexec - ext4 /dev/vda5 ro\n'),
            ('bad-root', 'ro', 'ext4', '2 1 253:5 rel /var/lib/moos ro,nodev,nosuid,noexec - ext4 /dev/vda5 ro\n'),
            ('malformed-vfs-opts', 'ro', 'ext4', '2 1 253:5 / /var/lib/moos ,ro,nodev,nosuid,noexec - ext4 /dev/vda5 ro\n'),
            ('empty-vfs-opt-token', 'ro', 'ext4', '2 1 253:5 / /var/lib/moos ro,,nodev,nosuid,noexec - ext4 /dev/vda5 ro\n'),
            ('missing-separator', 'ro', 'ext4', '2 1 253:5 / /var/lib/moos ro,nodev,nosuid,noexec ext4 /dev/vda5 ro\n'),
            ('duplicate-separator', 'ro', 'ext4', '2 1 253:5 / /var/lib/moos ro,nodev,nosuid,noexec - ext4 - ro\n'),
            ('truncated-no-sbopts', 'ro', 'ext4', '2 1 253:5 / /var/lib/moos ro,nodev,nosuid,noexec - ext4 /dev/vda5\n'),
            ('truncated-no-source', 'ro', 'ext4', '2 1 253:5 / /var/lib/moos ro,nodev,nosuid,noexec - ext4\n'),
            ('empty-source', 'ro', 'ext4', '2 1 253:5 / /var/lib/moos ro,nodev,nosuid,noexec - ext4  ro\n'),
            ('extra-trailing-field', 'ro', 'ext4', '2 1 253:5 / /var/lib/moos ro,nodev,nosuid,noexec - ext4 /dev/vda5 ro extra\n'),
            ('trailing-space', 'ro', 'ext4', '2 1 253:5 / /var/lib/moos ro,nodev,nosuid,noexec - ext4 /dev/vda5 ro \n'),
            ('tab-delimiter', 'ro', 'ext4', '2 1 253:5 / /var/lib/moos ro,nodev,nosuid,noexec -\text4 /dev/vda5 ro\n'),
            ('malformed-sbopts', 'ro', 'ext4', '2 1 253:5 / /var/lib/moos ro,nodev,nosuid,noexec - ext4 /dev/vda5 ro,,relatime\n'),
            ('wrong-fs', 'ro', 'ext4', '2 1 253:5 / /var/lib/moos ro,nodev,nosuid,noexec - tmpfs tmpfs ro\n'),
            ('wrong-fs-tmpfs-expected', 'ro', 'tmpfs', '2 1 253:5 / /var/lib/moos ro,nodev,nosuid,noexec - ext4 /dev/vda5 ro\n'),
            ('wrong-mode-vfs', 'ro', 'ext4', '2 1 253:5 / /var/lib/moos rw,nodev,nosuid,noexec - ext4 /dev/vda5 ro\n'),
            ('wrong-mode-sb', 'ro', 'ext4', '2 1 253:5 / /var/lib/moos ro,nodev,nosuid,noexec - ext4 /dev/vda5 rw\n'),
            ('contradictory-mode-vfs', 'ro', 'ext4', '2 1 253:5 / /var/lib/moos ro,rw,nodev,nosuid,noexec - ext4 /dev/vda5 ro\n'),
            ('contradictory-mode-sb', 'ro', 'ext4', '2 1 253:5 / /var/lib/moos ro,nodev,nosuid,noexec - ext4 /dev/vda5 ro,rw\n'),
            ('missing-noexec', 'ro', 'ext4', '2 1 253:5 / /var/lib/moos ro,nodev,nosuid - ext4 /dev/vda5 ro\n'),
            ('invalid-expected-mode', 'invalid', 'ext4', '2 1 253:5 / /var/lib/moos ro,nodev,nosuid,noexec - ext4 /dev/vda5 ro\n'),
            ('invalid-expected-fs', 'ro', 'vfat', '2 1 253:5 / /var/lib/moos ro,nodev,nosuid,noexec - vfat /dev/vda2 ro\n'),
        ]
        for name, mode, fstype, content in invalid_cases:
            with self.subTest(name=name):
                result = self._run_mount_flags_ok(content, mode, fstype)
                self.assertNotEqual(result.returncode, 0, f'expected failure for {name}')

    def test_mount_flags_ok_rejects_awk_failure_and_partial_output(self):
        result = self._run_mount_flags_ok('', 'ro', 'ext4', missing_mountinfo=True)
        self.assertNotEqual(result.returncode, 0)

        valid = '2 1 253:5 / /var/lib/moos ro,nodev,nosuid,noexec - ext4 /dev/vda5 ro\n'
        for name, stub in [
            ('nonzero-with-valid-stdout', '#!/bin/sh\nprintf "ro,nodev,nosuid,noexec ro\\n"\nexit 1\n'),
            ('partial-single-token', '#!/bin/sh\nprintf "ro,nodev,nosuid,noexec\\n"\nexit 0\n'),
            ('extra-token', '#!/bin/sh\nprintf "ro,nodev,nosuid,noexec ro extra\\n"\nexit 0\n'),
            ('multiline-output', '#!/bin/sh\nprintf "ro,nodev,nosuid,noexec ro\\nro,nodev,nosuid,noexec ro\\n"\nexit 0\n'),
        ]:
            with self.subTest(name=name):
                result = self._run_mount_flags_ok(valid, 'ro', 'ext4', awk_stub=stub)
                self.assertNotEqual(result.returncode, 0, f'expected failure for {name}')

    def test_mount_flags_ok_rejects_failed_read_after_valid_output(self):
        valid = '2 1 253:5 / /var/lib/moos ro,nodev,nosuid,noexec - ext4 /dev/vda5 ro\n'
        for forged_marker in ('', '__MOOS_MOUNTINFO_END__\n'):
            with self.subTest(forged_marker=bool(forged_marker)):
                stub = f"#!/bin/sh\nprintf '%s' '{valid}{forged_marker}'\nexit 1\n"
                result = self._run_mount_flags_ok(valid, cat_stub=stub)
                self.assertNotEqual(result.returncode, 0)

    def test_negative_fault_hook_matches_state_script(self):
        state_script = (ROOT / 'system/native/overlay/etc/init.d/S20moos-state').read_bytes()
        negative_test = (ROOT / 'tests/native_state_negative.py').read_text(encoding='utf-8')
        expected_line = b"mount_flags_ok rw || blocked 'DATA mount flags unsafe'\n"
        self.assertEqual(state_script.count(expected_line), 1)
        self.assertIn(expected_line.decode('utf-8').strip(), negative_test)


if __name__ == "__main__":
    unittest.main()
