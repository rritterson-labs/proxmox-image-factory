# Local Ubuntu image builds

Use a clean, reviewed Git checkout on a disposable Ubuntu 26.04 amd64 builder with no deployment credentials. Both [Codex](ubuntu.md) and [Linux runner](linux-runner.md) use the same build command as the manual workflows. No GitHub token, Proxmox connection or storage API is needed. Building needs Internet access to the public package and image sources.

## Prepare the builder

Install Git, curl and CA certificates. From the checkout root, on a fresh Resolute host only, review and run the same dependency setup as the hosted jobs.

```bash
bash scripts/builder-apt.sh check
bash scripts/builder-apt.sh install
sudo setfacl -m "u:$(id -un):r" /boot/vmlinuz-*
```

The installer uses its own Ubuntu APT source list. Run the build as an ordinary user. Grant access to KVM through the host's normal group policy if available. The local command never invokes sudo or changes group membership. It tests existing KVM access and falls back to slower TCG after a diskless probe. Use system Python with python3-guestfs. Provide local scratch with at least 8 GiB free, plus room for tools, the final compressed copy and temporary overlays. Allow extra space as the package set grows.

## Build one profile per invocation

```bash
mkdir -p "$HOME/image-runs"
/usr/bin/python3 -B scripts/build.py ubuntu-codex --output "$HOME/image-runs/codex-001"
/usr/bin/python3 -B scripts/build.py ubuntu-runner --output "$HOME/image-runs/runner-001"
```

Choose a fresh output directory under an existing, trusted private parent outside the checkout. The command refuses existing paths. To use mounted storage, confirm the expected mount, permissions and directory rename support before invoking the command. Keep scratch local with `--scratch /path/to/scratch`. The default is the system temporary directory. Auxiliary tools also use temporary space, so set TMPDIR before invocation if needed. Never point the builder at an existing disk. The destination receives a staged copy only after the boot and checksum checks. No automatic retries, deployment or cleanup of older attempts.

Local runs use the clean checkout's commit, literal ref `local`, a fresh numeric run ID and attempt 1. Runner generation stays compatible with the controller. The hosted manual workflows supply their verified checkout and run identity with `--github`. Source images and some packages move over time. Compare the manifest's actual source digest and installed versions before adopting a build.

## Check a result

```bash
run="$HOME/image-runs/runner-001"
(cd "$run/diagnostics" && sha256sum -c SHA256SUMS)
cat "$run/diagnostics/results.json"
(cd "$run/candidate" && sha256sum -c SHA256SUMS)
```

Require exit zero, report status `passed`, all stages passed, both checksum checks and the expected profile and commit. Compare the SHA-256 of candidate/SHA256SUMS with `bundle_sha256sums`. Checksums detect damage but do not authenticate a release. The candidate directory contains only the compressed disk, manifest.json and SHA256SUMS. Use the diagnostic bundle for review, never as a boot image.

The schema 1 report includes UTC timestamps, monotonic elapsed seconds, profile, origin, identity and acceleration after preflight, stage states and the first failed stage. Each attempted stage has a fixed-field JSON log. Failures include a category and a subprocess exit code where available. Unreached stages are skipped. An incomplete report, missing diagnostic checksums or failed workspace cleanup invalidates the attempt even if a disk exists. Setup errors before the output can be created, hard termination and loss of the destination may prevent reporting.

- **preflight** checks the checkout, free space, dependencies and acceleration.
- **source, expand, customize, compress, inspect, manifest** cover signed input verification, offline disk changes, standalone QCOW2 checks, EFI, guest policy and build metadata.
- **boot** exercises only a writable overlay. Codex checks firmware and reboot. The runner exercises its isolated QGA test with inert delivery.
- **verify, publish** check the source bundle after boot and the destination copy before directory rename.

Saved diagnostics exclude raw command lines, environment, exception text, guest console and tool output. Consult the trusted build terminal for detailed errors. Do not forward raw output to an untrusted destination. The two manual workflows retain a separate diagnostics artifact for three days when a report exists, including on build failure. PR validation exercises both local profiles on disposable hosted machines with no image upload. It cannot qualify a private mount, physical host or real registration.
