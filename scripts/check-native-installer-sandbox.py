#!/usr/bin/env python3
"""Exercise the rootless sandbox features required by the Native installer tests."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile


PROBE = r'''
import errno
import os
import stat
import sys

assert os.getuid() == os.geteuid() == 65534
assert os.getgid() == os.getegid() == 65534
for name, host_inode in zip(('user', 'mnt', 'pid', 'net', 'ipc', 'uts', 'cgroup'), sys.argv[1:]):
    assert os.stat('/proc/self/ns/' + name).st_ino != int(host_inode), name
interfaces = {line.split(':', 1)[0].strip() for line in open('/proc/net/dev') if ':' in line}
assert interfaces == {'lo'}, interfaces
for path in ('/tmp', '/var/tmp'):
    assert stat.S_IMODE(os.stat(path).st_mode) == 0o1777, path
    fs = os.statvfs(path)
    assert fs.f_blocks * fs.f_frsize == 268435456, path
assert open('/moos/source', 'rb').read() == b'source'
try:
    os.open('/moos/source', os.O_WRONLY)
except OSError as error:
    assert error.errno == errno.EROFS, error
else:
    raise AssertionError('read-only FD bind is writable')
with open('/moos/target', 'wb') as target:
    target.write(b'changed')
'''


def check():
    if os.getuid() == 0:
        raise RuntimeError('sandbox probe requires an unprivileged user')
    namespaces = ('user', 'mnt', 'pid', 'net', 'ipc', 'uts', 'cgroup')
    host_inodes = [str(os.stat('/proc/self/ns/' + name).st_ino) for name in namespaces]
    with tempfile.TemporaryDirectory(prefix='moos-installer-sandbox-') as directory:
        source = Path(directory) / 'source'
        target = Path(directory) / 'target'
        source.write_bytes(b'source')
        target.write_bytes(b'target')
        source.chmod(0o600)
        target.chmod(0o600)
        source_fd = os.open(source, os.O_PATH | os.O_NOFOLLOW)
        try:
            target_fd = os.open(target, os.O_PATH | os.O_NOFOLLOW)
            try:
                command = [
                    'bwrap', '--unshare-all', '--unshare-cgroup', '--die-with-parent', '--new-session',
                    '--clearenv', '--uid', '65534', '--gid', '65534',
                    '--dev', '/dev', '--proc', '/proc',
                    '--size', '268435456', '--tmpfs', '/tmp', '--chmod', '1777', '/tmp',
                    '--dir', '/var', '--size', '268435456', '--tmpfs', '/var/tmp',
                    '--chmod', '1777', '/var/tmp', '--dir', '/moos',
                    '--ro-bind', '/usr', '/usr', '--ro-bind', '/lib', '/lib',
                    '--ro-bind', '/lib64', '/lib64',
                    '--ro-bind-fd', str(source_fd), '/moos/source',
                    '--bind-fd', str(target_fd), '/moos/target',
                    '--setenv', 'LC_ALL', 'C', '/usr/bin/python3', '-S', '-c', PROBE,
                    *host_inodes,
                ]
                result = subprocess.run(command, pass_fds=(source_fd, target_fd),
                                        capture_output=True, text=True, timeout=30)
            finally:
                os.close(target_fd)
        finally:
            os.close(source_fd)
        if result.returncode != 0:
            raise RuntimeError('sandbox probe failed: ' + result.stderr.strip())
        if source.read_bytes() != b'source' or target.read_bytes() != b'changed':
            raise RuntimeError('sandbox FD bind did not preserve the expected host files')


def main():
    try:
        check()
    except (OSError, RuntimeError, subprocess.TimeoutExpired) as error:
        print('error: Native installer sandbox unavailable: ' + str(error), file=sys.stderr)
        return 1
    print('Native installer sandbox probe passed')
    return 0


if __name__ == '__main__':
    sys.exit(main())
