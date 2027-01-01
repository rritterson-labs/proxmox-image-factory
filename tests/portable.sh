#!/bin/bash
# Exercise the user entry point with no Actions variables, tokens or inherited backend.
set -euo pipefail
exec env -i HOME="$HOME" PATH=/usr/sbin:/usr/bin:/sbin:/bin \
    /usr/bin/python3 -B scripts/build.py "$PROFILE" --output "$BUILD_OUTPUT"
