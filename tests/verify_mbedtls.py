"""Compare the vendored TLS trees byte-for-byte to the pinned upstream tarball.

No archive extraction, no trust in the repository's SHA256SUMS as upstream
proof. The CLI only accepts the independently pinned official archive hash.
"""
import argparse
import hashlib
from pathlib import Path, PurePosixPath
import stat
import sys
import tarfile

UPSTREAM_ROOT = 'mbedtls-3.6.8/'
UPSTREAM_SHA256 = 'bc54b818e87f49c0b3281dd85d24adaede0e63b4e822e3fbd49c005a38b9595b'
PROJECT_METADATA = {'UPSTREAM.md', 'SHA256SUMS'}


def digest(stream):
    sha = hashlib.sha256()
    for block in iter(lambda: stream.read(1024 * 1024), b''):
        sha.update(block)
    return sha.hexdigest()


def archive_tree(archive, expected_sha256):
    expected = {}
    with archive.open('rb') as stream:
        actual_sha256 = digest(stream)
        if actual_sha256 != expected_sha256:
            raise ValueError(f'archive SHA-256 mismatch: expected {expected_sha256}, got {actual_sha256}')
        stream.seek(0)
        with tarfile.open(fileobj=stream, mode='r:bz2') as tar:
            for member in tar:
                if not member.name.startswith(UPSTREAM_ROOT):
                    continue
                path = member.name[len(UPSTREAM_ROOT):]
                if path == 'LICENSE':
                    path = 'LICENSE.mbedtls'
                elif path not in ('include', 'library') and not path.startswith(('include/', 'library/')):
                    continue
                if any(part in ('', '.', '..') for part in path.split('/')) or path in expected:
                    raise ValueError(f'duplicate or invalid upstream path: {path}')
                if member.isdir():
                    expected[path] = None
                elif member.isfile():
                    with tar.extractfile(member) as content:
                        expected[path] = digest(content)
                else:
                    raise ValueError(f'not a regular upstream file or directory: {path}')
    # The official release omits directory entries; infer parents as dirs.
    for path in list(expected):
        for parent in PurePosixPath(path).parents:
            if parent == PurePosixPath('.'):
                continue
            name = parent.as_posix()
            if expected.setdefault(name, None) is not None:
                raise ValueError(f'upstream path is both a file and directory: {name}')
    if ('include' not in expected or expected['include'] is not None
            or 'library' not in expected or expected['library'] is not None
            or not expected.get('LICENSE.mbedtls')):
        raise ValueError('upstream archive missing expected TLS trees or license')
    return expected


def vendor_tree(vendor):
    if not stat.S_ISDIR(vendor.lstat().st_mode):
        raise ValueError('vendor root is not a directory')
    actual = {}

    def visit(path):
        name = path.relative_to(vendor).as_posix()
        mode = path.lstat().st_mode
        if stat.S_ISREG(mode):
            if name not in PROJECT_METADATA:
                with path.open('rb') as content:
                    actual[name] = digest(content)
        elif stat.S_ISDIR(mode) and name not in PROJECT_METADATA:
            actual[name] = None
            for child in path.iterdir():
                visit(child)
        else:
            raise ValueError(f'not a regular file or directory: {name}')

    for path in vendor.iterdir():
        visit(path)
    return actual


def verify_vendor(archive, vendor, expected_sha256):
    expected = archive_tree(archive, expected_sha256)
    actual = vendor_tree(vendor)
    missing = sorted(expected.keys() - actual.keys())
    extra = sorted(actual.keys() - expected.keys())
    changed = sorted(name for name in expected.keys() & actual.keys() if expected[name] != actual[name])
    if missing or extra or changed:
        raise ValueError('; '.join(f'{kind}: {", ".join(paths)}'
                                   for kind, paths in (('missing', missing), ('extra', extra), ('changed', changed)) if paths))
    return sum(value is not None for value in expected.values())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('archive', type=Path, help='official mbedtls-3.6.8.tar.bz2 release asset')
    args = parser.parse_args()
    vendor = Path(__file__).resolve().parents[1] / 'vendor' / 'mbedtls'
    try:
        count = verify_vendor(args.archive, vendor, UPSTREAM_SHA256)
    except (OSError, ValueError, tarfile.TarError) as error:
        print(f'Mbed TLS verification failed: {error}', file=sys.stderr)
        return 1
    print(f'Verified official Mbed TLS 3.6.8 archive SHA-256 {UPSTREAM_SHA256}; {count} vendored files match exactly')
    return 0


if __name__ == '__main__':
    sys.exit(main())
