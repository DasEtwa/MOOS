#!/usr/bin/env python3
"""Read-only generated installer GPT, payload and ephemeral-runtime inspection."""
import gzip
import json
from pathlib import Path
import re
import resource
import subprocess
import tempfile

import native_boot
import native_disk
from native_safe_output import safe_copy_file, safe_digest

ROOT = native_boot.ROOT
PAYLOAD_FILES = (
    ('BOOT', 'native-boot.vfat', 16 * native_disk.MIB),
    ('SYSTEM_A', 'rootfs.ext2', 60 * native_disk.MIB),
    ('BIOS_BOOT', 'boot.img', 512),
    ('BIOS_CORE', 'grub.img', None),
    ('KERNEL', 'bzImage', None),
    ('UEFI', 'bootx64.efi', None),
)


def validated_payload_entries(payload):
    if (not isinstance(payload, dict) or set(payload) != {'schema', 'version', 'entries'} or
            type(payload.get('schema')) is not int or payload['schema'] != 1 or
            not isinstance(payload.get('version'), str) or
            not re.fullmatch(r'[A-Za-z0-9.+-]{1,64}', payload['version']) or
            not isinstance(payload.get('entries'), list) or
            len(payload['entries']) != len(PAYLOAD_FILES)):
        raise ValueError('invalid installer payload manifest')
    for entry, (role, filename, expected_size) in zip(payload['entries'], PAYLOAD_FILES):
        if (not isinstance(entry, dict) or set(entry) != {'role', 'file', 'size', 'sha256'} or
                entry.get('role') != role or
                entry.get('file') != filename or type(entry.get('size')) is not int or
                not 0 < entry['size'] <= 60 * native_disk.MIB or
                (expected_size is not None and entry['size'] != expected_size) or
                not isinstance(entry.get('sha256'), str) or
                not re.fullmatch(r'[0-9a-f]{64}', entry['sha256'])):
            raise ValueError('invalid installer payload member')
    return payload['entries']


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('duplicate installer manifest field')
        result[key] = value
    return result


def extract_member(mcopy, image, offset, member, destination, max_bytes):
    def limit_output():
        # Keep one extra byte so even a successful short write reveals overflow.
        resource.setrlimit(resource.RLIMIT_FSIZE, (max_bytes + 1, max_bytes + 1))

    result = subprocess.run([str(mcopy), '-i', str(image)+'@@'+str(offset),
                             '::/' + member, str(destination)],
                            preexec_fn=limit_output, timeout=30,
                            stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    if result.returncode != 0:
        raise ValueError('unable to extract bounded installer member')
    if destination.stat().st_size > max_bytes:
        raise ValueError('installer member exceeds its size bound')


def extract_manifest(mcopy, image, offset, destination):
    extract_member(mcopy, image, offset, 'payload/manifest.json', destination, 8192)
    return destination.read_text()


def cpio_members(path):
    with gzip.open(path,'rb') as stream:
        data=stream.read(64*native_disk.MIB+1)
    assert len(data)<=64*native_disk.MIB,'installer rootfs exceeds bounded test limit'
    members={};offset=0
    while True:
        header=data[offset:offset+110];assert header[:6]==b'070701'
        fields=[int(header[n:n+8],16) for n in range(6,110,8)]
        size,name_size=fields[6],fields[11]
        name=data[offset+110:offset+110+name_size-1].decode().removeprefix('./')
        offset=(offset+110+name_size+3)&~3
        body=data[offset:offset+size];assert len(body)==size
        offset=(offset+size+3)&~3
        if name=='TRAILER!!!':break
        assert name not in members
        members[name]=(fields[1],body)
    return members


def main():
    images=ROOT/'output/native-installer/images'
    original=images/'moos-native-installer-x86_64.img'
    image_size=131*native_disk.MIB
    with tempfile.TemporaryDirectory(prefix='moos-n3-media-') as directory:
        directory=Path(directory)
        # Inspect one private snapshot of the exact bounded, no-follow input.
        image=directory/'installer.img'
        safe_copy_file(original,image,max_bytes=image_size,expected_size=image_size)
        before=safe_digest(image,max_bytes=image_size,expected_size=image_size)
        parts=native_disk.read_gpt(image,media=True)
        mcopy=ROOT/'output/native-installer/host/bin/mcopy'
        boot_members={
            'EFI/BOOT/bootx64.efi': images/'efi-part/EFI/BOOT/bootx64.efi',
            'EFI/BOOT/grub.cfg': images/'efi-part/EFI/BOOT/grub.cfg',
            'boot/grub/grub.cfg': images/'installer-grub.cfg',
            'bzImage': images/'bzImage',
            'rootfs.cpio.gz': images/'rootfs.cpio.gz',
        }
        for index,(name,source) in enumerate(boot_members.items()):
            member=directory/f'boot-member-{index}'
            size=native_disk.regular_file(source).st_size
            if not 0<size<=128*native_disk.MIB:
                raise ValueError('unexpected installer boot member size')
            expected=safe_digest(source,max_bytes=128*native_disk.MIB,expected_size=size)
            extract_member(mcopy,image,parts[1].offset,name,member,size)
            assert member.stat().st_size==size and native_boot.digest(member)==expected,name
        manifest=directory/'manifest.json'
        payload=json.loads(extract_manifest(mcopy,image,parts[1].offset,manifest),
                           object_pairs_hook=unique_object)
        entries=validated_payload_entries(payload)
        for index,(entry,(_,filename,_)) in enumerate(zip(entries,PAYLOAD_FILES)):
            member=directory/f'payload-member-{index}'
            extract_member(mcopy,image,parts[1].offset,'payload/'+filename,member,entry['size'])
            assert member.stat().st_size==entry['size'] and native_boot.digest(member)==entry['sha256']
        native_boot.validator.validate_shadow(native_boot.validator.read_image_shadow(ROOT/'output/native/host/sbin/debugfs',directory/'payload-member-1'))
        rootfs=directory/'boot-member-4'
        members=cpio_members(rootfs)
        assert members['etc/shadow'][1].split(b':')[1].startswith((b'!',b'*'))
        init=members['etc/inittab'][1]
        assert b'moos-native-installer' in init and b'getty' not in init and b'askfirst' not in init
        assert not any('python' in name for name in members)
        binary=members['usr/bin/moos-native-installer'][1]
        assert binary.startswith(b'\x7fELF')
        cpio_size=rootfs.stat().st_size
    assert safe_digest(original,max_bytes=image_size,expected_size=image_size)==before
    print(f'Installer media: PASS GPT+offline manifest+locked ephemeral runtime; disk={image_size}; cpio.gz={cpio_size}; Rust ELF={len(binary)}; SHA256={before}')


if __name__=='__main__':main()
