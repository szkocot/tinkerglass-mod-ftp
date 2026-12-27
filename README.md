# Recordings FTP for TinkerGlass

Download finished videos from a DJI Goggles 3 SD card using FileZilla, Cyberduck or another passive FTP client. Version 0.2.0 added optional explicit FTPS; FTP remains the default. Version 0.2.1 added independent TLS source verification. Version 0.2.2 requires explicit consent once to keep using the publicly known default password and independently verifies the published ZIP in CI. Up to **four parallel file downloads plus a browsing connection**; interrupted downloads can resume. It never uploads, deletes or renames a video. **Alpha: v0.1.0 plain FTP worked on the owner’s Goggles 3 (about 10 MB/s on their 87 Mb/s 5 GHz link); the owner confirmed v0.2.0 FTPS works on their Goggles 3. Broader FTPS hardware tests (performance, parallel transfers and recording interruption) remain pending.**

**Upgrading from v0.1.0:** the mod ID changed from `szkocot_ftp` to **`ftp`**. TinkerGlass treats them as separate mods. Turn the old one off and deselect/remove it from the temporary install plan; keep Network and other mods. Do not select both (they share TCP port 47821). Set credentials again on the new mod; no old settings/data are automatically copied or deleted.

**Upgrading from v0.2.0/v0.2.1:** your existing FTP username, password and FTP/FTPS selection are preserved. If the password is still the known default, the server refuses to start until you change the password or explicitly enable **Allow default password** in the mod settings and apply the change. The setting is initially off; missing or invalid values never authorize the default. Consent is saved in the mod settings, not requested at every start. Turn it off again to revoke consent on the next start. A custom password needs no opt-in.

### Connect
1. Land, stop recording and leave the goggles powered. This alpha targets **Goggles 3 / zv902, firmware 01.00.1600**. It requires the [Network mod](https://github.com/tinkerglass-org/tinkerglass-mod-network) 0.3.x or newer (below 1.0).
2. Start Network manually and join the same private Wi-Fi. A protected **5 GHz hotspot** near your computer is a good starting point where supported and permitted; Network's own hotspot password is separate from the FTP password. The default hotspot password works unchanged. No router port forwarding.
3. In the FTP mod settings, optionally change **FTP username** and **FTP password**. Choose **Connection security → ftp** (default), or **ftps** to require TLS. The password field is masked. Both default to **`tinkerglass`**. Set a unique password (recommended) or deliberately turn on **Allow default password** and apply the settings if you accept the risk. The server will stay off otherwise, even if you changed just the username or selected FTPS. Settings take effect **the next time you turn FTP on**. Open the goggles' **More → tinkerglass → Mods → Recordings FTP** toggle. The status card shows the address and port, not your credentials.
4. In **FileZilla → Site Manager**, select **FTP**, **Only use plain FTP** (for ftp mode) or **Require explicit FTP over TLS** (for ftps mode), **Normal** logon, the IP from the goggles and port **47821**. Under **Transfer Settings**, select **Passive**. Downloads are regular files in the virtual root (the card's `DCIM`).
5. In **Settings → Transfers**, start with **2** simultaneous transfers; try **4** for a queue of larger videos. Keep a fifth connection available for browsing; if throughput falls or the UI becomes sluggish, reduce to **1**. On a partial local download, reconnect and choose **Resume** rather than overwrite. Switch **Recordings FTP** off when done.

**Privacy:** plain FTP encrypts neither the login nor your recordings. FTPS encrypts both but still requires verifying the goggles’ certificate before trusting it. Both defaults are publicly known: FTPS encryption does not prevent someone who knows your password from logging in. The opt-in is a risk acknowledgement, not additional access control. On a shared network another person may download the videos. Use only a trusted, isolated network. You can keep the hotspot default if you choose; changing both the Wi-Fi and FTP passwords to separate, non-reused ones is safer. Never use your personal account password. No anonymous access, internet mode, implicit FTPS, SFTP, or active FTP. Usernames: 1–32 ASCII letters/digits or `._-` (not `anonymous` or `ftp`). Passwords: 8–95 printable ASCII characters without spaces. A malformed setting disables the listener rather than reverting silently.

### Optional explicit FTPS
* Set **Connection security → ftps**, then stop/start the mod. Use the same IP, port **47821** and credentials. Select **Require explicit FTP over TLS** in FileZilla (not SFTP, not implicit FTPS; never allow fallback to plain FTP).
* On the first FTPS start the goggles create a device-unique ECDSA P-256 self-signed certificate using operating-system entropy. Its private key and certificate live together in the mod-owned data folder as owner-only `ftps-identity.pem` (0600); the identity survives a restart. No shared or bundled key. If the file is unreadable, invalid or insecurely permissioned, FTPS refuses to start; no silent regeneration or plaintext fallback.
* Using the goggles’ **trusted USB connection**, open the mod’s **Logs → FTPS fingerprint** and compare the complete SHA-256 certificate fingerprint to FileZilla’s certificate dialog before accepting or remembering the certificate. Do not trust an unfamiliar replacement or copy the private key. The public certificate is also exported as `ftps-cert.pem` in the mod’s run folder for out-of-band verification. A certificate hostname `tinkerglass-ftp.local` is used only as a certificate name (not advertised via mDNS); when connecting by IP expect a name mismatch, but verify the entire fingerprint. For curl, after retrieving the public PEM over trusted USB:
  ```sh
  curl --ssl-reqd --cacert ./ftps-cert.pem --resolve tinkerglass-ftp.local:47821:192.168.4.1 \
    --user tinkerglass ftp://tinkerglass-ftp.local:47821/100MEDIA/FILE.MP4 -o FILE.MP4
  ```
  Replace the IP and path with the actual ones. curl prompts for the password; avoid embedding it in command history. Do not use `--insecure`.
* Only TLS 1.2 with ECDHE-ECDSA/AES-128-GCM is offered. TLS protects control commands and credentials and **all** data connections (including directory listings). Clients must negotiate `AUTH TLS`, `PBSZ 0`, `PROT P` and resume the exact control TLS session for each passive data connection. This prevents a different client on the same IP from obtaining the data. A fresh TLS data handshake, clear data, another control session’s TLS state, or an active data port is refused. No anonymous or opportunistic downgrade. TLS renegotiation and session tickets are disabled.
* A recent curl with TLS session reuse is covered by the tests. Python's default `FTP_TLS` does not reuse sessions, so use the example subclass in `tests/test_ftp.py`. FileZilla supports FTPS session reuse; the owner's initial FTPS success does not establish compatibility with every client/version; clients that cannot resume the session are unsupported in FTPS mode. Use plain FTP only if you deliberately switch the setting on a trusted LAN.
* Encryption costs CPU and may reduce speed compared to FTP. Use two transfers initially and increase to four only if the goggles stay responsive. Default FTP mode does not initialize TLS or create an identity. The binary includes a narrow, statically linked TLS library; there is no separate runtime or service.

### Safety & limits
* Off by default. No boot hook, DJI process injection or firmware/system-setting change. Only the mod-owned identity (when FTPS is chosen) and small status/lock/stop files are written; never the card. Status updates happen on change, not per polling cycle or file.
* IPv4 only; binds only the Network-managed private address on `wlan0`. Control clients must be in that subnet; each ephemeral passive data socket must match its control peer. No arbitrary roots: only regular, single-link, non-hidden `.MP4`/`.MOV` files on the removable card under `DCIM`; no symlinks, devices, traversal or files on other filesystems.
* Network stops/restarts, changes address or loses its holder, or the card disappears/is replaced: workers are stopped; manually re-enable. Known card writer or unknown writer state: active transfers stop, new transfers are refused until clear. The monitor polls (target 350 ms with active clients, 2 s when idle): this is **not an atomic recording interlock**. A short write between polls or an unseen firmware storage alias can escape detection. Do not copy during recording or flight. If a hardware test does not pause, stop immediately.
* Maximum five control sessions, one data socket per worker, 64 KiB streaming buffer per download, 45 s idle I/O, absolute 15 s TLS handshake limit, 30 min per control session; reconnect and resume if needed. No whole-file buffering. Five sessions do not imply five times the speed: radio link, SD card, client and goggles CPU govern real throughput.
* License: [AGPL-3.0-or-later](LICENSE), [attributions](THIRD-PARTY-NOTICES) and [NOTICE](NOTICE), including **toolya — https://toolya.dev**. FTP transport is original; card writer detection is adapted from [Quintin's AirDrop](https://github.com/Quintin-Online/tinkerglass-mod-airdrop). For browser downloads without an FTP client, use AirDrop instead.

### First hardware trial (owner-operated, temporary only)
Back up the card. Start with a spare card with two expendable clips and a charged, grounded pair of Goggles 3. From this repository's successful **Actions → Test and package → hardware-test-zip**, download the artifact and extract the inner **`tinkerglass-mod.zip`**. Locally it is also produced at `dist/tinkerglass-mod.zip` by the steps below. This is a **mod ZIP**, not a firmware image or a platform bundle.

In a compatible TinkerGlass app that permits local/untrusted mods, use **Add Mod from ZIP file**, review the plan (keep your installed mods and Network), and select **Try until restart**, **not** persistent install. If your app offers no temporary option, or the plan removes unrelated components, stop. No boot changes are needed. End the try in TinkerGlass or restart to remove the temporary install; turning the FTP toggle off stops serving immediately.

Test one small plain FTP download first, then repeat in FTPS mode with a new certificate trust check via USB. Compare the downloaded SHA-256 with the same clip read via a card reader. Then test four queued videos, recovery via Resume, Network off, and pause on a fresh bench recording **using only disposable footage**. Confirm the new DVR recording is playable and the goggles remain responsive; write down device/firmware, Network mod version, Wi-Fi band, client, file sizes and observed MB/s. If anything is unexpected, terminate the trial rather than retrying persistently.

### Reproduce without goggles
Install Node ≥24, pnpm 12.23.0, Clang, Python 3, curl, and an Android NDK (locally tested: 30.0.16248370, arm64 API 28 target). From this repo:
```sh
MOD="$PWD"
git clone https://github.com/tinkerglass-org/tinkerglass.git ../tg-ftp-sdk
git -C ../tg-ftp-sdk checkout 57ef715e70c4164219f8d8586d0cfdfe9a431e14
export TG_SDK="$(cd ../tg-ftp-sdk && pwd)"
(cd "$TG_SDK" && pnpm install --frozen-lockfile)
node tests/test_config_contract.mjs "$TG_SDK"
python3 tests/test_verify_release.py
TG_SDK="$TG_SDK" ./tests/check.sh
SANITIZE=1 ./tests/check.sh
FTP_BENCH_MIB=128 ./tests/check.sh  # 4 files; creates about 512 MiB of temporary synthetic recordings
# Set ANDROID_NDK_HOME to the installed NDK first.
(cd "$TG_SDK" && ./tg dev pack --dir="$MOD")
mkdir -p dist
cp "$TG_SDK/out/tinkerglass-mod.zip" dist/
python3 tests/verify_bundle.py dist/tinkerglass-mod.zip
```
The host test binary uses a temporary card, synthetic Network and process state, and loopback; **none of these overrides is compiled into the Android package**. Automated verification uses independent Python ftplib/FTP_TLS sessions (PASV), curl over FTP and explicit FTPS (EPSV), resume, TLS data-session binding and downgrade rejection, certificate identity, custody of the virtual root, lifecycle interruption, credential settings (including absent, false, malformed, duplicate, approved and revoked default-password consent), custom-password migration and hash comparisons. The owner confirmed an initial physical FTPS connection; broader client compatibility, recording interruption and performance on goggles still need hardware verification.

### Verify a GitHub release
The release ZIP is built and its provenance attested by the pinned shared
TinkerGlass `mod-release.yml` workflow. Starting with v0.2.2, the read-only
**verify-published-release** job waits for both the independent
**test-and-package** job and the release publisher. It downloads the actual
published asset and the independent build artifact from the exact tag-push run,
requires byte equality, checks the package against the source, then verifies
its signed GitHub provenance against the exact repository, tag, source commit,
signer workflow and signer commit (GitHub-hosted runner required). A mismatch
fails the workflow; do not use a release without a successful verification job.
Publication necessarily precedes this last check, so a failed run can leave a
published but unverified asset. The Actions run's summary and
`release-verification` artifact record the result and both ZIP and ARM64
binary SHA-256 digests.

You can independently repeat the same policy with an up-to-date `gh` CLI and
a source checkout at the release tag. The original build artifact expires
after 30 days; signed provenance can still be checked after expiry.

```sh
TAG=v0.2.2
REPO=szkocot/tinkerglass-mod-ftp
git checkout --detach "$TAG"
COMMIT="$(git rev-parse HEAD)"
RUN_ID=123456789  # Replace with the actual tag-push run ID from Actions.
python3 tests/verify_release.py --repo "$REPO" --tag "$TAG" --commit "$COMMIT" \
  --run-id "$RUN_ID" --evidence /tmp/ftp-release-verification.md
```

For attestations alone (e.g. after build artifact expiration):

```sh
CHECK="$(mktemp -d)"
gh release download "$TAG" -R "$REPO" --pattern tinkerglass-mod.zip --dir "$CHECK"
gh attestation verify "$CHECK/tinkerglass-mod.zip" -R "$REPO" \
  --signer-workflow tinkerglass-org/tinkerglass/.github/workflows/mod-release.yml \
  --signer-digest 57ef715e70c4164219f8d8586d0cfdfe9a431e14 \
  --source-ref "refs/tags/$TAG" --source-digest "$COMMIT" --deny-self-hosted-runners
python3 tests/verify_bundle.py "$CHECK/tinkerglass-mod.zip"
```

This comparison and provenance verification were performed independently for
[v0.2.1](https://github.com/szkocot/tinkerglass-mod-ftp/releases/tag/v0.2.1)
at commit `c3f2ec1afded3d1e45ae7962a1a88aa1eebbad36`:
the [independent CI artifact](https://github.com/szkocot/tinkerglass-mod-ftp/actions/runs/52131928197)
and published ZIP were byte-identical (ZIP SHA-256
`f54e0f395b07b353c3fce5a93e5e35ab33acee3a7b03c2d1fee450c057d02b8e`;
ARM64 `tgftp` SHA-256
`4e7c539724839b3010578fc505123cda387b8525fcba24be7f3cd5ac8d0bbad1`).
The [v0.2.0 release](https://github.com/szkocot/tinkerglass-mod-ftp/releases/tag/v0.2.0)
was similarly verified against its [independent CI artifact](https://github.com/szkocot/tinkerglass-mod-ftp/actions/runs/51826484290).
Neither older release was changed.

This comparison and the GitHub provenance attestation are not a disassembly,
proof of reproducibility across arbitrary compilers, hardware test or marketplace
attestation. Marketplace approval is separate and controlled by the maintainers.

### TLS dependency policy
See [vendor provenance and update plan](vendor/mbedtls/UPSTREAM.md). Mbed TLS 3.6.8 is the latest published 3.6 LTS at implementation time; the branch’s support ends **28 March 2027**. Before then migrate to a supported branch (evaluate 4.1 LTS plus TF-PSA-Crypto, repeat all host and NDK checks); do not regard this pinned TLS version as indefinitely supported. Review upstream security advisories immediately upon release.
