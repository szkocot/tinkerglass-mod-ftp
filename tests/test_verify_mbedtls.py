"""Exercise the independent vendor verification on small, real tar archives."""
import hashlib
import pathlib
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest

from verify_mbedtls import verify_vendor


class VerifyVendor(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = pathlib.Path(temp.name)
        upstream = root / 'mbedtls-3.6.8'
        (upstream / 'include' / 'mbedtls').mkdir(parents=True)
        (upstream / 'include' / 'mbedtls' / 'example.h').write_bytes(b'header\n')
        (upstream / 'library').mkdir()
        (upstream / 'library' / 'example.c').write_bytes(b'source\n')
        (upstream / 'LICENSE').write_bytes(b'license\n')
        # Unvendored upstream files are not included in the comparison.
        (upstream / 'README.md').write_bytes(b'upstream readme\n')
        self.archive = root / 'official.tar.bz2'
        with tarfile.open(self.archive, 'w:bz2') as tar:
            tar.add(upstream, arcname=upstream.name)
        self.hash = hashlib.sha256(self.archive.read_bytes()).hexdigest()
        self.vendor = root / 'vendor'
        self.vendor.mkdir()
        for tree in ('include', 'library'):
            shutil.copytree(upstream / tree, self.vendor / tree)
        shutil.copyfile(upstream / 'LICENSE', self.vendor / 'LICENSE.mbedtls')
        self.source = self.vendor / 'library' / 'example.c'

    def verify(self):
        return verify_vendor(self.archive, self.vendor, self.hash)

    def test_exact_published_tree_matches(self):
        (self.vendor / 'UPSTREAM.md').write_text('project metadata\n')
        (self.vendor / 'SHA256SUMS').write_text('project metadata\n')
        self.assertEqual(self.verify(), 3)

    def test_archive_without_directory_entries_matches(self):
        # The official 3.6.8 archive records files, not directory entries.
        upstream = self.archive.parent / 'mbedtls-3.6.8'
        with tarfile.open(self.archive, 'w:bz2') as tar:
            for path in upstream.rglob('*'):
                if path.is_file():
                    tar.add(path, arcname=path.relative_to(upstream.parent))
        self.hash = hashlib.sha256(self.archive.read_bytes()).hexdigest()
        self.assertEqual(self.verify(), 3)

    def test_wrong_archive_hash_is_rejected(self):
        with self.assertRaisesRegex(ValueError, 'archive SHA-256 mismatch'):
            verify_vendor(self.archive, self.vendor, '0' * 64)

    def test_cli_has_no_hash_override(self):
        cli = pathlib.Path(__file__).with_name('verify_mbedtls.py')
        proc = subprocess.run([sys.executable, str(cli), str(self.archive)], capture_output=True, text=True)
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn('archive SHA-256 mismatch', proc.stderr)

    def test_modified_source_rejected_even_with_matching_local_checksum(self):
        self.source.write_bytes(b'changed source\n')
        fake = hashlib.sha256(self.source.read_bytes()).hexdigest()
        (self.vendor / 'SHA256SUMS').write_text(f'{fake}  library/example.c\n')
        with self.assertRaisesRegex(ValueError, r'changed: library/example.c'):
            self.verify()

    def test_missing_source_is_rejected(self):
        self.source.unlink()
        with self.assertRaisesRegex(ValueError, r'missing: library/example.c'):
            self.verify()

    def test_extra_source_is_rejected(self):
        (self.vendor / 'library' / 'extra.c').write_bytes(b'extra\n')
        with self.assertRaisesRegex(ValueError, r'extra: library/extra.c'):
            self.verify()

    def test_extra_directory_is_rejected(self):
        (self.vendor / 'library' / 'extra').mkdir()
        with self.assertRaisesRegex(ValueError, r'extra: library/extra'):
            self.verify()

    def test_extra_toplevel_file_is_rejected(self):
        (self.vendor / 'extra.c').write_bytes(b'extra\n')
        with self.assertRaisesRegex(ValueError, r'extra: extra.c'):
            self.verify()

    def test_license_change_is_rejected(self):
        (self.vendor / 'LICENSE.mbedtls').write_bytes(b'changed license\n')
        with self.assertRaisesRegex(ValueError, r'changed: LICENSE.mbedtls'):
            self.verify()

    def test_file_symlink_to_identical_content_is_rejected(self):
        outside = self.vendor.parent / 'same.c'
        shutil.copyfile(self.source, outside)
        self.source.unlink()
        self.source.symlink_to(outside)
        with self.assertRaisesRegex(ValueError, r'not a regular file or directory: library/example.c'):
            self.verify()

    def test_directory_symlink_to_identical_content_is_rejected(self):
        library = self.vendor / 'library'
        outside = library.rename(self.vendor.parent / 'same-library')
        library.symlink_to(outside, target_is_directory=True)
        with self.assertRaisesRegex(ValueError, r'not a regular file or directory: library'):
            self.verify()

    def test_metadata_symlink_is_rejected(self):
        (self.vendor / 'SHA256SUMS').symlink_to(self.source)
        with self.assertRaisesRegex(ValueError, r'not a regular file or directory: SHA256SUMS'):
            self.verify()


if __name__ == '__main__':
    unittest.main(verbosity=2)
