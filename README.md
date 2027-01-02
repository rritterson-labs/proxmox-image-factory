# Proxmox Image Factory

The [disconnected benchmark profile](docs/benchmark.md) runs a pinned ARM64 Linux compilation workload inside an x86 VM.

The [dedicated Linux runner profile](docs/linux-runner.md) builds a separate disposable worker for private qualification.

Build an Ubuntu 26.04 LTS x86-64 development VM with Codex, Git, GitHub CLI, Go and a compiler toolchain. The download is a compressed QCOW2 disk with 32 GiB of virtual capacity. You can expand it in Proxmox before first boot.

## Build and download

For a trusted Linux builder, use the [local build and diagnostics guide](docs/local-build.md).

1. Open [Build Ubuntu Codex candidate](https://github.com/rritterson-labs/proxmox-image-factory/actions/workflows/build-codex.yml). With repository write access, select **Run workflow**, choose a reviewed branch and start the run.
2. After the build passes, download the artifact from the run summary within three days. Extract it into an empty directory.
3. Compare the checksums with the run summary. In the extracted folder, run `shasum -a 256 -c SHA256SUMS` on macOS or `sha256sum -c SHA256SUMS` on Linux. Check the branch, commit and Codex version in `manifest.json`.

## Deploy on Proxmox

Follow the [manual deployment guide](docs/manual-deployment.md) to import the disk into a stopped **q35** VM with **OVMF (UEFI)** and a persistent EFI disk. For a reusable template, convert the VM before starting it. For a one-off VM, use the imported disk directly.

Before starting a new VM or clone, configure [MAC-matched DHCP](docs/manual-deployment.md#prepare-a-stopped-vm-or-clone) and [SSH access](docs/ubuntu.md#clone-access). Use separate keys for the unprivileged `codex` account and the `vmadmin` administrator. The first boot upgrades Ubuntu and refreshes Codex. Allow for a reboot before checking readiness.

These are unsigned test images. Verify the VM before retiring your previous environment. See [updates and readiness](docs/ubuntu.md#updates-and-readiness) for checks and later CLI updates.
