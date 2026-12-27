"""Offline regression tests: simulate only the GitHub CLI/API, never trust mock attestations as real."""
import hashlib
import json
import pathlib
import struct
import subprocess
import sys
import tempfile
import unittest
import zipfile
from unittest.mock import patch

PROJECT = pathlib.Path(__file__).resolve().parents[1]
MODULE = PROJECT / "tests/verify_release.py"
REPO = "szkocot/tinkerglass-mod-ftp"
COMMIT = "a" * 40
WORKFLOW = "tinkerglass-org/tinkerglass/.github/workflows/mod-release.yml"
PIN = "57ef715e70c4164219f8d8586d0cfdfe9a431e14"
TAG = "v" + json.loads((PROJECT / "mod.json").read_text())["version"]


class Verification(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = pathlib.Path(self.tmp.name)
        self.zip = self.root / "fixture.zip"
        manifest = json.loads((PROJECT / "mod.json").read_text())
        # Synthetic ELF header only; this fixture says nothing about real executability.
        binary = bytearray(64)
        binary[:6] = b"\x7fELF\x02\x01"
        struct.pack_into("<HH", binary, 16, 3, 183)
        files = {"mods/ftp/bin/tgftp": bytes(binary) + b"toolya"}
        for n in ("LICENSE", "NOTICE", "THIRD-PARTY-NOTICES", "LICENSE.mbedtls"):
            path = PROJECT / ("vendor/mbedtls/" + n if n == "LICENSE.mbedtls" else n)
            files["mods/ftp/assets/" + n] = path.read_bytes()
        meta = {"schema": 1, "sdk": "1.1.0", "manifest": manifest, "files": [
            {"path": p, "size": len(b), "sha256": hashlib.sha256(b).hexdigest(),
             "mode": "0755" if p.endswith("/tgftp") else "0644"} for p, b in files.items()]}
        with zipfile.ZipFile(self.zip, "w") as archive:
            archive.writestr("release.json", json.dumps(meta))
            for path, data in files.items():
                archive.writestr("files/" + path, data)
        self.run = {"headSha": COMMIT, "headBranch": TAG, "event": "push",
                    "workflowName": "Test and package",
                    "jobs": [{"name": "test-and-package", "conclusion": "success"}]}
        self.release = self.ci = self.zip.read_bytes()
        self.attest_ok = True
        self.calls = []

    def gh(self, *args):
        self.calls.append(args)
        if args[:2] == ("run", "view"):
            return json.dumps(self.run)
        if args[:2] in (("release", "download"), ("run", "download")):
            directory = pathlib.Path(args[args.index("--dir") + 1])
            directory.mkdir(parents=True, exist_ok=True)
            data = self.release if args[0] == "release" else self.ci
            (directory / "tinkerglass-mod.zip").write_bytes(data)
            return ""
        if args[:2] == ("attestation", "verify"):
            if not self.attest_ok:
                raise subprocess.CalledProcessError(1, ["gh", *args])
            return "verified fixture"
        self.fail(f"unexpected gh command {args}")

    def verify(self, tag=TAG):
        # Load the actual implementation; only external GitHub calls are mocked.
        import importlib.util
        spec = importlib.util.spec_from_file_location("verify_release", MODULE)
        verifier = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(verifier)
        with patch.object(verifier, "gh", side_effect=self.gh):
            return verifier.verify_release(REPO, tag, COMMIT, "1234")

    def test_exact_release_and_independent_artifact(self):
        report = self.verify()
        self.assertIn(hashlib.sha256(self.release).hexdigest(), report)
        self.assertIn(COMMIT, report)
        self.assertIn(TAG, report)
        self.assertIn(PIN, report)
        self.assertIn("1234", report)
        self.assertEqual(self.calls[0][:3], ("run", "view", "1234"))
        self.assertEqual(self.calls[1][:3], ("release", "download", TAG))
        self.assertEqual(self.calls[2][:3], ("run", "download", "1234"))
        self.assertIn("hardware-test-zip", self.calls[2])
        args = self.calls[-1]
        for flag, value in (("--repo", REPO), ("--signer-workflow", WORKFLOW),
                            ("--signer-digest", PIN), ("--source-ref", "refs/tags/"+TAG),
                            ("--source-digest", COMMIT)):
            self.assertEqual(args[args.index(flag)+1], value)
        self.assertIn("--deny-self-hosted-runners", args)

    def test_wrong_commit_in_run(self):
        self.run["headSha"] = "b" * 40
        with self.assertRaisesRegex(ValueError, "commit"):
            self.verify()
        self.assertEqual(len(self.calls), 1)

    def test_wrong_tag_in_run(self):
        self.run["headBranch"] = "main"
        with self.assertRaisesRegex(ValueError, "tag"):
            self.verify()

    def test_wrong_event_or_workflow(self):
        for key, wrong in (("event", "workflow_dispatch"), ("workflowName", "Other workflow")):
            with self.subTest(key=key):
                original = self.run[key]
                self.run[key] = wrong
                with self.assertRaisesRegex(ValueError, "workflow"):
                    self.verify()
                self.run[key] = original

    def test_independent_test_job_not_successful(self):
        for jobs in ([], [{"name": "test-and-package", "conclusion": "failure"}]):
            with self.subTest(jobs=jobs):
                self.run["jobs"] = jobs
                with self.assertRaisesRegex(ValueError, "test-and-package"):
                    self.verify()

    def test_release_bytes_differ(self):
        self.release += b"tampered"
        with self.assertRaisesRegex(ValueError, "byte"):
            self.verify()
        self.assertFalse(any(c[:2] == ("attestation", "verify") for c in self.calls))

    def test_attestation_failure_has_no_success_report(self):
        self.attest_ok = False
        with self.assertRaises(subprocess.CalledProcessError):
            self.verify()

    def test_matching_but_invalid_archives(self):
        self.release = self.ci = b"not a zip"
        with self.assertRaises(subprocess.CalledProcessError):
            self.verify()

    def test_tag_must_match_manifest(self):
        with self.assertRaisesRegex(ValueError, "manifest"):
            self.verify("v0.0.0")
        self.assertEqual(self.calls, [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
