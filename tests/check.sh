#!/bin/sh
set -eu
: "${TG_SDK:?Set TG_SDK to the pinned TinkerGlass platform checkout}"
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
cd "$(dirname "$0")/.."
"${CC:-cc}" -O2 -std=c11 -D_GNU_SOURCE -D_DARWIN_C_SOURCE -D_FILE_OFFSET_BITS=64 -DFTP_FIXTURE -Wall -Wextra -Werror -Wno-unused-parameter ${SANITIZE:+-fsanitize=address,undefined -fno-omit-frame-pointer} -I"$TG_SDK/device/sdk" -Isrc -Ivendor/mbedtls/include -Ivendor/mbedtls/library '-DMBEDTLS_CONFIG_FILE="ftp_mbedtls_config.h"' src/*.c vendor/mbedtls/library/*.c -o "$tmp/tgftp"
python3 tests/test_ftp.py "$tmp/tgftp"
