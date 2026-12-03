#!/usr/bin/env python3
"""Verify installer genimage uses ordered files and preserves their contents."""
import hashlib
import os
from pathlib import Path
import subprocess
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
HOST = ROOT / 'output/native-installer/host'
GENIMAGE = HOST / 'bin/genimage'
MCOPY = HOST / 'bin/mcopy'
CONFIG = ROOT / 'system/native-installer/genimage.cfg'
EPOCH = 1790812800

MEMBERS = {
    'EFI/BOOT/bootx64.efi': 'efi-part/EFI/BOOT/bootx64.efi',
    'EFI/BOOT/grub.cfg': 'efi-part/EFI/BOOT/grub.cfg',
    'boot/grub/grub.cfg': 'installer-grub.cfg',
    'bzImage': 'bzImage',
    'rootfs.cpio.gz': 'rootfs.cpio.gz',
    **{f'payload/{name}': f'payload/{name}' for name in (
        'native-boot.vfat', 'rootfs.ext2', 'boot.img', 'grub.img',
        'bzImage', 'bootx64.efi', 'manifest.json',
    )},
}


def digest(path):
    result = hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            result.update(chunk)
    return result.hexdigest()


def main():
    if not GENIMAGE.is_file() or not MCOPY.is_file():
        raise SystemExit('build Native installer host tools before this test')
    with tempfile.TemporaryDirectory(prefix='moos-installer-fat-') as directory:
        root = Path(directory)
        wrapper = root / 'mcopy-single-file'
        wrapper.write_text(
            '#!/bin/sh\n'
            'set -eu\n'
            '[ "$#" -eq 5 ] && [ "$1" = -sp ] && [ "$2" = -i ] && '
            '[ -f "$4" ] && [ ! -L "$4" ] || {\n'
            '  echo "recursive or unsafe genimage input" >&2; exit 1;\n'
            '}\n'
            'exec "$MOOS_TEST_REAL_MCOPY" "$@"\n'
        )
        wrapper.chmod(0o755)
        env = dict(os.environ, SOURCE_DATE_EPOCH=str(EPOCH), TZ='UTC',
                   GENIMAGE_MCOPY=str(wrapper), MOOS_TEST_REAL_MCOPY=str(MCOPY),
                   PATH=f'{HOST / "bin"}:{HOST / "sbin"}:' + os.environ.get('PATH', ''))
        images = []
        for label, names in [('forward', list(MEMBERS.values())),
                             ('reverse', list(reversed(list(MEMBERS.values()))))]:
            if label == 'reverse':
                # FAT timestamps have two-second granularity; exercise a new
                # wall-clock interval while keeping SOURCE_DATE_EPOCH fixed.
                time.sleep(3)
            base = root / label
            inputs, outputs = base / 'inputs', base / 'outputs'
            inputs.mkdir(parents=True)
            outputs.mkdir()
            for name in names:
                path = inputs / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(('fixture ' + name + '\n').encode())
                os.utime(path, (EPOCH, EPOCH))
            for path in sorted((p for p in inputs.rglob('*') if p.is_dir()), reverse=True):
                os.utime(path, (EPOCH, EPOCH))
            os.utime(inputs, (EPOCH, EPOCH))
            empty = base / 'empty'
            empty.mkdir()
            subprocess.run([
                str(GENIMAGE), '--rootpath', str(empty), '--tmppath', str(base / 'tmp'),
                '--inputpath', str(inputs), '--outputpath', str(outputs), '--config', str(CONFIG),
            ], env=env, check=True, timeout=120)
            fat = outputs / 'installer-boot.vfat'
            for index, (member, source) in enumerate(MEMBERS.items()):
                extracted = base / f'extracted-{index}'
                subprocess.run([str(MCOPY), '-i', str(fat), '::/' + member, str(extracted)],
                               env=env, check=True, timeout=15)
                if extracted.read_bytes() != (inputs / source).read_bytes():
                    raise AssertionError('incorrect FAT member: ' + member)
            images.append(outputs / 'moos-native-installer-x86_64.img')
        if digest(images[0]) != digest(images[1]):
            raise AssertionError('installer genimage output depends on source creation order')
    print('Installer FAT ordering: PASS; explicit members, contents and image bytes match')


if __name__ == '__main__':
    main()
