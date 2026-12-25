# Vendored Mbed TLS

Official release **mbedtls-3.6.8**, published by The Mbed TLS Contributors:
https://github.com/Mbed-TLS/mbedtls/releases/tag/mbedtls-3.6.8

Original distribution archive:
https://github.com/Mbed-TLS/mbedtls/releases/download/mbedtls-3.6.8/mbedtls-3.6.8.tar.bz2

SHA-256 (matched against the release's official mbedtls-3.6.8-sha256sum.txt):
bc54b818e87f49c0b3281dd85d24adaede0e63b4e822e3fbd49c005a38b9595b

The release's include/ and library/ trees are unchanged. LICENSE was renamed
LICENSE.mbedtls to avoid collision in the TinkerGlass package. The project
chooses the Apache-2.0 option of its dual license. Excluded other source trees
are not needed by this narrow non-PSA TLS 1.2 server configuration.
Build uses src/ftp_mbedtls_config.h. Files in SHA256SUMS are from the verified
archive; no generated keys/certificates or host binaries are vendored.

Security maintenance: review upstream release/advisories regularly and upgrade
promptly upon fixes. 3.6 LTS ends 28 March 2027. Plan migration to the latest
supported 4.1 LTS patch (4.1 support through March 2029) well before then:
review TF-PSA-Crypto and opaque-key API, verify both upstream artifacts, adapt
the stock builder while keeping a minimal linked profile and repeat every
interop, data-session-binding, sanitizer and Android package test. Preserve
existing device identities and test client trust before migrating. Do not
ship or call this version maintained after 3.6 goes out of support.

To verify the pinned tree from this directory: shasum -a 256 -c SHA256SUMS
(or sha256sum -c SHA256SUMS on Linux).
