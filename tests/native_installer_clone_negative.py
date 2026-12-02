#!/usr/bin/env python3
"""Cloned installed disks must fail before an ambiguous SYSTEM_A is mounted."""
import argparse
import importlib.util
import os
from pathlib import Path
import pty
import select
import sys
import tempfile
import time
import uuid

import native_boot
import native_disk
import qemu_smoke
from native_safe_output import safe_copy_file, safe_digest

ROOT = native_boot.ROOT
spec = importlib.util.spec_from_file_location('n3_runner', ROOT / 'scripts/run-native-installer-qemu.py')
runner = importlib.util.module_from_spec(spec); spec.loader.exec_module(runner)


def wait_for_rootwait(session, timeout):
    marker = 'Waiting for root device PARTUUID='
    deadline = time.monotonic() + timeout
    while marker not in session.output:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError('timed out waiting for rootwait')
        ready, _, _ = select.select([session.fd], [], [], min(remaining, 0.25))
        if ready:
            try:
                session._read_available()
            except OSError as error:
                raise RuntimeError('QEMU closed its console') from error


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--boot', choices=['bios', 'uefi'], default='bios')
    parser.add_argument('--uefi-code', type=Path)
    parser.add_argument('--uefi-vars', type=Path)
    parser.add_argument('--qemu', type=Path, default=ROOT/'output/host/bin/qemu-system-x86_64')
    args = parser.parse_args()
    installed = ROOT / 'output/native-installer/acceptance' / args.boot / 'a.img'
    if not installed.is_file():
        raise SystemExit('run native_installer.py for this boot mode first')
    original = safe_digest(installed,max_bytes=512*native_disk.MIB,expected_size=512*native_disk.MIB)
    with tempfile.TemporaryDirectory(prefix='moos-native-installer-', dir='/tmp') as name:
        workspace = Path(name)
        for disk in ['a', 'b']:
            safe_copy_file(installed,workspace/f'{disk}.img',max_bytes=512*native_disk.MIB,
                           expected_size=512*native_disk.MIB)
            (workspace / f'{disk}.img').chmod(0o600)
            (workspace / f'{disk}.serial').write_text('MOOS-N3-TARGET-' + uuid.uuid4().hex[:5] + '\n')
        args.workspace = workspace
        args.image = ROOT / 'output/native-installer/images/moos-native-installer-x86_64.img'
        argv = runner.command(args)
        for argument in [
            'file=/moos/installer.img,if=none,id=source,format=raw,readonly=on',
            'virtio-blk-pci,drive=source,serial=MOOS-N3-INSTALLER,bootindex=1',
        ]:
            index = argv.index(argument); del argv[index - 1:index + 1]
        for disk in ['a', 'b']:
            index = argv.index(f'file=/moos/{disk}.img,if=none,id={disk},format=raw,snapshot=off')
            argv[index] = argv[index].replace('snapshot=off', 'snapshot=on')
        b_serial = (workspace / 'b.serial').read_text().strip()
        index = argv.index(f'virtio-blk-pci,drive=b,serial={b_serial}')
        argv[index] += ',bootindex=1'
        before = {path: native_boot.digest(path) for path in [workspace/'a.img', workspace/'b.img']}
        session = qemu_smoke.QemuSession.__new__(qemu_smoke.QemuSession)
        session.output = ''; session.exit_status = None
        session.pid, session.fd = pty.fork()
        if session.pid == 0:
            argv, fds = runner.pin_bindings(argv, args.canonical_inodes, args.expected_targets)
            os.execvp(argv[0], argv)
        try:
            session.read_until(r'duplicate PARTUUID=.*refusing ambiguous root', 120)
            wait_for_rootwait(session, 15)
            deadline = time.monotonic() + 1
            while time.monotonic() < deadline:
                ready, _, _ = select.select([session.fd], [], [], max(0, deadline - time.monotonic()))
                if ready:
                    session._read_available()
            assert session.output.count('duplicate PARTUUID=') == 1, 'duplicate root diagnostic repeated'
            assert 'Kernel panic' not in session.output and 'Oops:' not in session.output
            assert 'MOOS Native state: DATA READY' not in session.output
            assert 'moos-native login:' not in session.output
            session.send('\x01x'); assert session.wait_for_exit(10) == 0
        except Exception:
            print('clone-rejection console tail:', session.output[-6000:], file=sys.stderr)
            raise
        finally:
            session.close()
        assert all(native_boot.digest(path) == digest for path, digest in before.items())
    assert safe_digest(installed,max_bytes=512*native_disk.MIB,expected_size=512*native_disk.MIB) == original
    print(f'N3 {args.boot}: PASS duplicate installed identities failed before root/DATA acceptance')


if __name__ == '__main__':
    main()
