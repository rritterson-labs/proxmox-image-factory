#!/bin/bash
set -euo pipefail

# Only for the guest. Install a system-wide CLI without interactive user state.
export PATH=/usr/local/bin:/usr/bin:/bin
npm install --global --prefix /usr/local --no-fund --no-audit --include=optional @openai/codex@latest
version=$(/usr/local/bin/codex --version)
[[ -n "$version" ]]
install -d -m 0755 /var/lib/image-factory
printf '%s\n' "$version" > /var/lib/image-factory/codex-version
