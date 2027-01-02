# Disconnected ARM64 compilation appliance

Select the **benchmark** profile in the [manual Linux build](../.github/workflows/build-runner.yml). The default remains the ordinary runner. The benchmark appliance contains no Actions listener, registration, Codex, SSH access or first-boot network setup. Build on a reviewed branch with read-only repository permissions.

This experiment freezes the guest used by the [paired TCG comparison](https://github.com/rritterson-labs/osx-arm-proxmox-virtualization/actions/runs/53226930307). The builder checks the artifact archive digest, the embedded Linux kernel/initramfs/compiler bundle digest and each harness file against the reviewed [manifest](../profiles/benchmark/SHA256SUMS). GitHub expires the input after one day. Preserve the verified payload privately for repeats. After expiry, either use the retained payload on a disposable builder or repeat the paired experiment and review a new artifact ID, both hashes and the harness revision together. Never silently follow a branch or substitute a new baseline.

To reproduce the build with retained inputs on a disposable Ubuntu 26.04 amd64 builder, place the original guest.tar.gz and qualification directory under payload/ in an otherwise clean checkout. Run the following from the repository root after installing builder dependencies as in the workflow. The libguestfs appliance needs network access to authenticated Ubuntu packages during customization.

```bash
set -eu
(cd payload && sha256sum -c ../profiles/benchmark/SHA256SUMS)
export LIBGUESTFS_BACKEND=direct
export GITHUB_SHA="$(git rev-parse HEAD)" GITHUB_RUN_ID=local GITHUB_RUN_ATTEMPT=1
bash scripts/runner-accel.sh benchmark
```

The builder verifies Canonical's signed source, grows the standalone disk to 32 GiB and installs QEMU and the guest agent. It tests only a disposable overlay, with UEFI, no NIC and a private EFI variable disk. Publication requires three complete TCG trials, result retrieval over QGA, shutdown and an unchanged base disk. The candidate artifact expires in three days.

For a supervised deployment, verify the artifact and manifest, then import the QCOW2 into an empty VM with four host CPU cores, 8 GiB fixed memory, q35, OVMF with private variables, VirtIO SCSI, QGA enabled, no cloud-init drive, no NIC, no HA and no autostart. Boot once. The unprivileged systemd unit starts automatically. Read /var/lib/benchmark/results.jsonl through QGA. The three clean zlib trials must match the paired guest hashes. Report independent medians for build, work and the per-trial sum of boot and work. The inner guest uses four virtual CPUs, 4 GiB and software translation. Outer boot and disk staging are excluded.

If the unit fails, inspect benchmark.service and /var/lib/benchmark/progress.log privately. The started marker prevents reuse even on failure. Stop and remove only the confirmed disposable VM and its owned volumes after retaining evidence. Never convert a spent disk into a template.
