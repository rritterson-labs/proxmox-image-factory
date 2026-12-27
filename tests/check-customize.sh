#!/bin/bash
# Parse the exact generated arguments, then exit before opening any disk.
set -euo pipefail
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
REAL_CUSTOMIZE=$(command -v virt-customize)
export REAL_CUSTOMIZE
if "$REAL_CUSTOMIZE" --chmod invalid --version >/dev/null 2>&1; then
    echo "Parser did not reject a malformed option before --version" >&2
    exit 1
fi
cat > "$tmp/virt-customize" <<'WRAPPER'
#!/bin/bash
exec "$REAL_CUSTOMIZE" "$@" --version
WRAPPER
chmod +x "$tmp/virt-customize"
touch "$tmp/empty"
export RUNNER_ARCHIVE="$tmp/empty" RUNNER_GENERATION=fixture
for profile in ubuntu-base ubuntu-codex ubuntu-runner; do
    PATH="$tmp:$PATH" PROFILE="$profile" bash scripts/customize.sh "$tmp/empty"
done
