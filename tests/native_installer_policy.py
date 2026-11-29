#!/usr/bin/env python3
"""Executable installer Host input guards and source/build configuration policy."""
import hashlib
import importlib.util
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import native_safe_output
import native_boot
import native_installer
from native_test_disk import DisposableDisk

ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location('installer_runner',ROOT/'scripts/run-native-installer-qemu.py')
runner=importlib.util.module_from_spec(spec);spec.loader.exec_module(runner)
payload_spec=importlib.util.spec_from_file_location('installer_payload',ROOT/'scripts/native-installer-payload.py')
payload=importlib.util.module_from_spec(payload_spec);payload_spec.loader.exec_module(payload)


class InstallerPolicy(unittest.TestCase):
    def test_installed_probes_forward_explicit_qemu_and_firmware(self):
        calls = []

        class FakeSession:
            def __init__(self, arguments):
                calls.append(arguments)

            def read_until(self, pattern, timeout):
                return 'MOOS Native disk boot (GRUB)\nMOOS_N2_TEST_STATUS=READY\n'

            def wait_for_exit(self, timeout):
                return 0

            def close(self):
                pass

        with tempfile.TemporaryDirectory(prefix='moos-probe-options-') as directory:
            workspace = Path(directory)
            image = workspace / 'disk.img'
            image.write_bytes(b'disposable fixture')
            image.chmod(0o600)
            code, variables = workspace / 'code.fd', workspace / 'vars.fd'
            code.write_bytes(b'firmware code')
            variables.write_bytes(b'firmware variables')
            qemu = workspace / 'qemu-system-x86_64'
            probe = DisposableDisk.__new__(DisposableDisk)
            probe.workspace, probe.image = workspace, image
            args = SimpleNamespace(boot='bios', qemu=qemu,
                                   uefi_code=None, uefi_vars=None)
            with patch.object(native_boot, 'NativeSession', FakeSession):
                native_installer.boot_probe(probe, args)
                args.boot, args.uefi_code, args.uefi_vars = 'uefi', code, variables
                native_installer.boot_probe(probe, args)
                args.boot, args.qemu, args.uefi_code, args.uefi_vars = 'bios', None, None, None
                native_installer.boot_probe(probe, args)

        self.assertEqual(calls, [
            ['--test-writable-copy', str(workspace), '--boot', 'bios',
             '--qemu', str(qemu)],
            ['--test-writable-copy', str(workspace), '--boot', 'uefi',
             '--qemu', str(qemu), '--uefi-code', str(code),
             '--uefi-vars', str(variables)],
            ['--test-writable-copy', str(workspace), '--boot', 'bios'],
        ])

    def test_writable_targets_reject_devices_links_source_and_canonical(self):
        with tempfile.TemporaryDirectory(prefix='moos-native-installer-',dir='/tmp') as directory:
            workspace=Path(directory)
            source=workspace/'source.img';source.write_bytes(b'readonly installer')
            for name in ['a','b']:
                p=workspace/(name+'.img')
                with p.open('wb') as stream:stream.truncate(512*1024*1024)
                p.chmod(0o600)
                (workspace/(name+'.serial')).write_text('MOOS-N3-TARGET-'+('abcde' if name=='a' else '12345')+'\n')
            disks=runner.targets(workspace,source)
            self.assertEqual(len(disks),2)
            expected={'/moos/a.img':disks[0][2]}
            argv,fds=runner.pin_bindings(['bwrap','--ro-bind',str(source),'/moos/installer.img','--bind',str(workspace/'a.img'),'/moos/a.img'],expected_targets=expected)
            try:
                self.assertIn('--bind-fd',argv);self.assertIn('--ro-bind-fd',argv)
                self.assertEqual(os.fstat(fds[1]).st_ino,(workspace/'a.img').stat().st_ino)
            finally:
                for fd in fds:os.close(fd)
            source.chmod(0o600)
            with self.assertRaises(ValueError):
                runner.pin_bindings(['bwrap','--ro-bind',str(source),'/moos/installer.img','--bind',str(source),'/moos/a.img'],expected_targets=expected)
            info=(workspace/'a.img').stat()
            with self.assertRaises(ValueError):
                runner.pin_bindings(['bwrap','--bind',str(workspace/'a.img'),'/moos/a.img'],{(info.st_dev,info.st_ino)},expected)
            a=workspace/'a.img'
            saved=workspace/'saved.img'
            a.rename(saved)
            with a.open('wb') as stream:stream.truncate(512*1024*1024)
            a.chmod(0o600)
            with self.assertRaisesRegex(ValueError,'changed after validation'):
                runner.pin_bindings(['bwrap','--bind',str(a),'/moos/a.img'],set(),expected)
            a.unlink();saved.rename(a)
            with a.open('r+b') as stream:stream.truncate(1)
            with self.assertRaisesRegex(ValueError,'changed after validation'):
                runner.pin_bindings(['bwrap','--bind',str(a),'/moos/a.img'],set(),expected)
            with a.open('r+b') as stream:stream.truncate(512*1024*1024)
            for target in [source,Path('/dev/null'),ROOT/'output/native/images/moos-native-x86_64.img']:
                a.unlink();a.symlink_to(target)
                with self.assertRaises((ValueError,OSError)):runner.targets(workspace,source)
            a.unlink();a.hardlink_to(source)
            with self.assertRaises(ValueError):runner.targets(workspace,source)
            a.unlink();a.write_bytes(b'target');a.chmod(0o600)
            with a.open('r+b') as stream:stream.truncate(512*1024*1024)
            second=workspace/'alias';second.hardlink_to(a)
            with self.assertRaises(ValueError):runner.targets(workspace,source)
            second.unlink()
            (workspace/'b.serial').write_text((workspace/'a.serial').read_text())
            with self.assertRaises(ValueError):runner.targets(workspace,source)
            workspace.chmod(0o755)
            with self.assertRaises(ValueError):runner.targets(workspace,source)
            workspace.chmod(0o700)
            with a.open('r+b') as stream:stream.truncate(1)
            with self.assertRaises(ValueError):runner.targets(workspace,source)
        with self.assertRaises(ValueError):runner.targets(ROOT,ROOT/'README.md')

    def test_build_and_console_boundaries(self):
        for path in ('scripts/run-native-installer-qemu.py',
                     'scripts/run-native-qemu.sh',
                     'scripts/check-native-installer-sandbox.py'):
            self.assertIn('--unshare-cgroup', (ROOT/path).read_text(), path)
        config=(ROOT/'configs/moos_native_installer_x86_64_defconfig').read_text()
        self.assertIn('# BR2_TARGET_ENABLE_ROOT_LOGIN is not set',config)
        self.assertIn('# BR2_TARGET_GENERIC_GETTY is not set',config)
        self.assertIn('BR2_TARGET_ROOTFS_CPIO_GZIP=y',config)
        self.assertIn('BR2_REPRODUCIBLE=y',config)
        self.assertNotIn('BR2_PACKAGE_PYTHON',config)
        init=(ROOT/'system/native-installer/overlay/etc/inittab').read_text()
        self.assertIn('ttyS0::respawn:/usr/bin/moos-native-installer',init)
        self.assertNotIn('getty',init);self.assertNotIn('askfirst',init)
        rust=(ROOT/'native/installer/src/lib.rs').read_text()
        self.assertNotIn('Command::new("/bin/sh")',rust)
        self.assertIn('disk_sequence',rust)
        self.assertIn('experimental QEMU-only gate',rust)
        self.assertIn('plan.mode == Mode::Fresh',rust)

    def test_acceptance_outputs_refuse_symlink_hardlink_and_directory_tricks(self):
        with tempfile.TemporaryDirectory(prefix='moos-safe-output-') as temporary:
            root=Path(temporary)
            repo=root/'repo'
            repo.mkdir(mode=0o700)
            output=repo/'output/native-installer/acceptance/bios'
            native_safe_output.ensure_directory(output)
            outside=root/'outside'
            outside.mkdir(mode=0o700)
            sentinel=outside/'sentinel.txt'
            sentinel.write_text('preserve this Host file\n')

            linked=output/'linked.log'
            linked.symlink_to(sentinel)
            with self.assertRaises((OSError,ValueError)):
                native_safe_output.safe_write_text(linked,'attacker data\n')
            self.assertTrue(linked.is_symlink())
            self.assertEqual(sentinel.read_text(),'preserve this Host file\n')

            linked_parent=repo/'output-link'
            linked_parent.symlink_to(outside,target_is_directory=True)
            with self.assertRaises((OSError,ValueError)):
                native_safe_output.safe_write_text(linked_parent/'redirected.log','attacker data\n')
            self.assertFalse((outside/'redirected.log').exists())

            linked_directory=repo/'acceptance-link'
            linked_directory.symlink_to(outside,target_is_directory=True)
            with self.assertRaises((OSError,ValueError)):
                native_safe_output.ensure_directory(linked_directory/'bios')
            self.assertFalse((outside/'bios').exists())

            hardlinked=output/'hardlinked.log'
            os.link(sentinel,hardlinked)
            with self.assertRaises(ValueError):
                native_safe_output.safe_write_text(hardlinked,'attacker data\n')
            self.assertEqual(sentinel.read_text(),'preserve this Host file\n')

            directory_at_file=output/'directory.log'
            directory_at_file.mkdir()
            with self.assertRaises((OSError,ValueError)):
                native_safe_output.safe_write_text(directory_at_file,'attacker data\n')

            replaceable=output/'replaceable.log'
            native_safe_output.safe_write_text(replaceable,'first\n')
            native_safe_output.safe_write_text(replaceable,'second\n')
            self.assertEqual(replaceable.read_text(),'second\n')
            self.assertEqual(replaceable.stat().st_nlink,1)
            self.assertEqual(replaceable.stat().st_mode & 0o777,0o600)

            source=repo/'source.img'
            source.write_bytes(b'disposable source bytes')
            copied=output/'copy.img'
            native_safe_output.safe_copy_file(
                source,copied,max_bytes=64,expected_size=23
            )
            self.assertEqual(copied.read_bytes(),b'disposable source bytes')
            self.assertEqual(
                native_safe_output.safe_read_text(replaceable,max_bytes=64),'second\n'
            )

    def test_acceptance_writers_use_the_safe_output_boundary(self):
        for name in [
            'native_boot.py',
            'native_installer.py',
            'native_installer_clone_negative.py',
            'native_installer_negative.py',
            'native_installer_multidisk.py',
        ]:
            source=(ROOT/'tests'/name).read_text()
            self.assertIn('native_safe_output',source,name)
        self.assertIn('safe_copy_file', (ROOT/'tests/native_installer.py').read_text())
        self.assertIn('safe_write_text', (ROOT/'tests/native_installer_negative.py').read_text())
        self.assertNotIn("(result/'identities.json').write_text",
                         (ROOT/'tests/native_installer.py').read_text())
        self.assertNotIn('write_text(session.output)',
                         (ROOT/'tests/native_installer_multidisk.py').read_text())

    def test_streaming_hashes_do_not_require_python_311_file_digest(self):
        original = getattr(hashlib, 'file_digest', None)
        if original is not None:
            delattr(hashlib, 'file_digest')
        try:
            with tempfile.TemporaryDirectory(prefix='moos-stream-hash-') as temporary:
                path=Path(temporary)/'payload.bin'
                content=bytes(range(256))*(1024*4 + 17)
                path.write_bytes(content)
                expected=hashlib.sha256(content).hexdigest()
                self.assertEqual(native_boot.digest(path), expected)
                with path.open('rb') as stream:
                    self.assertEqual(payload.digest_stream(stream), expected)
        finally:
            if original is not None:
                hashlib.file_digest=original


if __name__=='__main__':unittest.main()
