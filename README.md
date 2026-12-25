# Recordings FTP for TinkerGlass

Download finished videos from a DJI Goggles 3 SD card using FileZilla, Cyberduck or another passive FTP client. Up to **four parallel file downloads plus a browsing connection**; interrupted downloads can resume. It never uploads, deletes or renames a video. **Alpha: tested on hosts, not yet tested on goggles.**

### Connect
1. Land, stop recording and leave the goggles powered. This alpha targets **Goggles 3 / zv902, firmware 01.00.1600**. It requires the [Network mod](https://github.com/tinkerglass-org/tinkerglass-mod-network) 0.3.x or newer (below 1.0).
2. Start Network manually and join the same private Wi-Fi. A protected **5 GHz hotspot** near your computer is a good starting point where supported and permitted; Network's own hotspot password is separate from the FTP password. The default hotspot password works unchanged. No router port forwarding.
3. In the FTP mod settings, optionally change **FTP username** and **FTP password**. The password field is masked. Both default to **`tinkerglass`**. Settings take effect **the next time you turn FTP on**. Open the goggles' **More → Recordings FTP** toggle. The status card shows the address and port, not your credentials.
4. In **FileZilla → Site Manager**, select **FTP**, **Only use plain FTP**, **Normal** logon, the IP from the goggles and port **47821**. Under **Transfer Settings**, select **Passive**. Downloads are regular files in the virtual root (the card's `DCIM`).
5. In **Settings → Transfers**, start with **2** simultaneous transfers; try **4** for a queue of larger videos. Keep a fifth connection available for browsing; if throughput falls or the UI becomes sluggish, reduce to **1**. On a partial local download, reconnect and choose **Resume** rather than overwrite. Switch **Recordings FTP** off when done.

**Privacy:** plain FTP encrypts neither the login nor your recordings. Both defaults are publicly known: on a shared network another person may download the videos. Use only a trusted, isolated network. You can keep the hotspot default if you choose; changing both the Wi-Fi and FTP passwords to separate, non-reused ones is safer. Never use your personal account password. No anonymous access, internet mode, FTPS, SFTP or active FTP. Usernames: 1–32 ASCII letters/digits or `._-` (not `anonymous` or `ftp`). Passwords: 8–95 printable ASCII characters without spaces. A malformed setting disables the listener rather than reverting silently.

### Safety & limits
* Off by default. No boot hook, DJI process injection or firmware/system-setting change. Only the mod's own small status/lock/stop files are written; never the card. Status updates happen on change, not per polling cycle or file.
* IPv4 only; binds only the Network-managed private address on `wlan0`. Control clients must be in that subnet; each ephemeral passive data socket must match its control peer. No arbitrary roots: only regular, single-link, non-hidden `.MP4`/`.MOV` files on the removable card under `DCIM`; no symlinks, devices, traversal or files on other filesystems.
* Network stops/restarts, changes address or loses its holder, or the card disappears/is replaced: workers are stopped; manually re-enable. Known card writer or unknown writer state: active transfers stop, new transfers are refused until clear. The monitor polls (target 350 ms with active clients, 2 s when idle): this is **not an atomic recording interlock**. A short write between polls or an unseen firmware storage alias can escape detection. Do not copy during recording or flight. If a hardware test does not pause, stop immediately.
* Maximum five control sessions, one data socket per worker, 64 KiB streaming buffer per download, 45 s idle I/O, 30 min per control session; reconnect and resume if needed. No whole-file buffering. Five sessions do not imply five times the speed: radio link, SD card, client and goggles CPU govern real throughput.
* License: [AGPL-3.0-or-later](LICENSE), [attributions](THIRD-PARTY-NOTICES) and [NOTICE](NOTICE), including **toolya — https://toolya.dev**. FTP transport is original; card writer detection is adapted from [Quintin's AirDrop](https://github.com/Quintin-Online/tinkerglass-mod-airdrop). For browser downloads without an FTP client, use AirDrop instead.

### First hardware trial (owner-operated, temporary only)
Back up the card. Start with a spare card with two expendable clips and a charged, grounded pair of Goggles 3. From this repository's successful **Actions → Test and package → hardware-test-zip**, download the artifact and extract the inner **`tinkerglass-mod.zip`**. Locally it is also produced at `dist/tinkerglass-mod.zip` by the steps below. This is a **mod ZIP**, not a firmware image or a platform bundle.

In a compatible TinkerGlass app that permits local/untrusted mods, use **Add Mod from ZIP file**, review the plan (keep your installed mods and Network), and select **Try until restart**, **not** persistent install. If your app offers no temporary option, or the plan removes unrelated components, stop. No boot changes are needed. End the try in TinkerGlass or restart to remove the temporary install; turning the FTP toggle off stops serving immediately.

Test one small download first. Compare the downloaded SHA-256 with the same clip read via a card reader. Then test four queued videos, recovery via Resume, Network off, and pause on a fresh bench recording **using only disposable footage**. Confirm the new DVR recording is playable and the goggles remain responsive; write down device/firmware, Network mod version, Wi-Fi band, client, file sizes and observed MB/s. If anything is unexpected, terminate the trial rather than retrying persistently.

### Reproduce without goggles
Install Node ≥24, pnpm 12.23.0, a C compiler, Python 3, curl, and an Android NDK (locally tested: 30.0.16248370, arm64 API 28 target). From this repo:
```sh
MOD="$PWD"
git clone https://github.com/tinkerglass-org/tinkerglass.git ../tg-ftp-sdk
git -C ../tg-ftp-sdk checkout 57ef715e70c4164219f8d8586d0cfdfe9a431e14
export TG_SDK="$(cd ../tg-ftp-sdk && pwd)"
(cd "$TG_SDK" && pnpm install --frozen-lockfile)
TG_SDK="$TG_SDK" ./tests/check.sh
SANITIZE=1 ./tests/check.sh
FTP_BENCH_MIB=128 ./tests/check.sh  # 4 files; creates about 512 MiB of temporary synthetic recordings
# Set ANDROID_NDK_HOME to the installed NDK first.
(cd "$TG_SDK" && ./tg dev pack --dir="$MOD")
mkdir -p dist
cp "$TG_SDK/out/tinkerglass-mod.zip" dist/
python3 tests/verify_bundle.py dist/tinkerglass-mod.zip
```
The host test binary uses a temporary card, synthetic Network and process state, and loopback; **none of these overrides is compiled into the Android package**. Automated verification uses independent Python ftplib sessions (PASV), curl (EPSV), resume, custody of the virtual root, lifecycle interruption, credential settings and hash comparisons. FileZilla/Cyberduck and the actual firmware still need physical testing.
