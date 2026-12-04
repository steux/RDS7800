#!/bin/sh
# Builds highline.a78 (128KB SuperGame cart, bank #6 at $4000, POKEY at $450)
# Requires cc7800 and dasm in the PATH, and the cc7800 headers directory (CC7800_HEADERS).
set -e
HERE=$(cd "$(dirname "$0")" && pwd)
HEADERS=${CC7800_HEADERS:-$HERE/../cc7800/headers}
mkdir -p "$HERE/build"
cd "$HERE/build"
cc7800 -v -g --insert-code -I"$HEADERS" -I"$HERE/src" "$HERE/src/highline.c" -o highline.a78 | grep -v "Putting\|Generating code"
if grep -q "error:" highline.lst; then grep "error:" highline.lst; echo "DASM ERRORS"; exit 1; fi
