# Optional FTPS (0.2.0)

The default remains plain passive FTP; ftps mode requires explicit AUTH TLS,
PBSZ 0 and PROT P on both command and data channels, no CCC or fallback.
Transfer session state is isolated per forked control worker; use session-ID
resumption into a one-entry worker-local server cache and peer IP matching.
Accept only a completed resumption of that control session; reject fresh or
cross-worker TLS handshakes before any bytes. TLS 1.2, ECDHE-ECDSA AES-128-GCM,
extended master secret enabled, renegotiation and tickets absent. No custom
cryptography or firmware libraries.

Mbed TLS 3.6.8: official verified release, narrow server/X.509 configuration,
source vendored for stock TinkerGlass build. Alternative 4.1 LTS plus separate
TF-PSA-Crypto involves a significant API/build integration; migrate before
3.6 LTS EOL on 28 March 2027. OpenSSL static build would require a separate
autotools/cross-link pipeline not supported by the stock template.

Unique private key generated from OS entropy, stored atomically with certificate
in single private owner-only mod data file; never overwritten, no shared key.
Public DER fingerprint exported via local trusted USB for manual pinning.
New DRBG after every fork. Existing read-only path guard, stop/pause behavior,
concurrency caps, timeouts and temporary test procedure remain. Tests must
include real curl and Python FTPS with session reuse, negative downgrade and
data binding, identity validation, unchanged FTP, ASan/UBSan and release reader
validation. Device testing remains with owner.
