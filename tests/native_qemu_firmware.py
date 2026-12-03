#!/usr/bin/env python3
"""Boot empty disposable disks far enough to verify sandboxed BIOS firmware."""
import argparse
from pathlib import Path
import sys
import tempfile

import native_boot
import native_installer


def require_bios(session):
    try:
        session.read_until(r'No bootable device', 30)
        session.send('\x01x')
        if session.wait_for_exit(10) != 0:
            raise RuntimeError('QEMU did not stop cleanly')
    except Exception:
        print('BIOS preflight console tail:', session.output[-6000:], file=sys.stderr)
        raise
    finally:
        session.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--qemu', type=Path, required=True)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix='moos-native-installer-', dir='/tmp') as directory:
        workspace = Path(directory)
        source = workspace / 'empty.img'
        source.write_bytes(bytes(512))
        for disk, suffix in [('a', '12345'), ('b', '67890')]:
            target = workspace / (disk + '.img')
            with target.open('wb') as stream:
                stream.truncate(512 * 1024 * 1024)
            target.chmod(0o600)
            (workspace / (disk + '.serial')).write_text('MOOS-N3-TARGET-' + suffix + '\n')
        require_bios(native_installer.InstallerSession([
            '--workspace', str(workspace), '--image', str(source), '--qemu', str(args.qemu),
            '--boot', 'bios',
        ]))
        require_bios(native_boot.NativeSession([
            '--image', str(source), '--qemu', str(args.qemu), '--boot', 'bios',
        ]))
        if source.read_bytes() != bytes(512):
            raise RuntimeError('BIOS preflight changed its source image')
    print('Native BIOS preflight: PASS; both isolated launchers booted disposable empty media')


if __name__ == '__main__':
    main()
