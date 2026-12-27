"""Read-only verification of the released ZIP, independent CI build, and pinned signer."""
import argparse
import hashlib
import json
import pathlib
import re
import subprocess
import sys
import tempfile
import zipfile

PROJECT = pathlib.Path(__file__).resolve().parents[1]
SIGNER = "tinkerglass-org/tinkerglass/.github/workflows/mod-release.yml"
SIGNER_SHA = "57ef715e70c4164219f8d8586d0cfdfe9a431e14"
ASSET = "tinkerglass-mod.zip"


def gh(*args):
    return subprocess.check_output(["gh", *args], text=True)


def verify_release(repo, tag, commit, run_id):
    if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repo):
        raise ValueError("invalid repository")
    if not re.fullmatch(r"v\d+\.\d+\.\d+", tag) or tag != "v" + json.loads((PROJECT / "mod.json").read_text())["version"]:
        raise ValueError("tag does not match the manifest")
    if not re.fullmatch(r"[0-9a-f]{40}", commit) or not re.fullmatch(r"[0-9]+", run_id):
        raise ValueError("an exact commit and Actions run ID are required")
    # The release workflow itself is still running when this job executes.
    # Require the independent job (not the whole run) to have succeeded.
    run = json.loads(gh("run", "view", run_id, "--repo", repo, "--json",
                        "headSha,headBranch,event,workflowName,jobs"))
    if run["headSha"] != commit:
        raise ValueError("independent build is for another commit")
    if run["headBranch"] != tag:
        raise ValueError("independent build is for another tag")
    if run["event"] != "push" or run["workflowName"] != "Test and package":
        raise ValueError("wrong independent build workflow or trigger")
    jobs = [job for job in run["jobs"] if job["name"] == "test-and-package"]
    if len(jobs) != 1 or jobs[0]["conclusion"] != "success":
        raise ValueError("independent test-and-package job did not succeed")
    with tempfile.TemporaryDirectory() as temp:
        release_dir, ci_dir = (pathlib.Path(temp) / n for n in ("release", "ci"))
        gh("release", "download", tag, "--repo", repo, "--pattern", ASSET, "--dir", str(release_dir))
        gh("run", "download", run_id, "--repo", repo, "--name", "hardware-test-zip", "--dir", str(ci_dir))
        published = release_dir / ASSET
        if published.read_bytes() != (ci_dir / ASSET).read_bytes():
            raise ValueError("published ZIP is not byte-identical to independent CI build")
        subprocess.run([sys.executable, "-I", str(PROJECT / "tests/verify_bundle.py"), str(published)], check=True)
        gh("attestation", "verify", str(published), "--repo", repo,
           "--signer-workflow", SIGNER, "--signer-digest", SIGNER_SHA,
           "--source-ref", "refs/tags/" + tag, "--source-digest", commit,
           "--deny-self-hosted-runners")
        sha = hashlib.sha256(published.read_bytes()).hexdigest()
        with zipfile.ZipFile(published) as z:
            binary_sha = hashlib.sha256(z.read("files/mods/ftp/bin/tgftp")).hexdigest()
    return f"""## Verified published release: {tag}

- Repository: `{repo}`
- Source tag: `refs/tags/{tag}`
- Source commit: `{commit}`
- Signed provenance: GitHub attestation verified; signer `{SIGNER}@{SIGNER_SHA}`, GitHub-hosted runner required.
- Independent [test-and-package artifact](https://github.com/{repo}/actions/runs/{run_id}): byte-identical to the downloaded release asset.
- Published [ZIP](https://github.com/{repo}/releases/tag/{tag}) SHA-256: `{sha}`
- ARM64 tgftp SHA-256: `{binary_sha}`
- ZIP contents, manifest and checksums validated against the source checkout.

Not a hardware test or marketplace attestation.
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", required=True)
    parser.add_argument("--tag", required=True)
    parser.add_argument("--commit", required=True)
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--evidence", required=True, type=pathlib.Path)
    args = parser.parse_args()
    head = subprocess.check_output(["git", "-C", str(PROJECT), "rev-parse", "HEAD"], text=True).strip()
    if head != args.commit:
        parser.error("verification must use the exact source checkout")
    report = verify_release(args.repo, args.tag, args.commit, args.run_id)
    args.evidence.write_text(report)
    print(report)


if __name__ == "__main__":
    main()
