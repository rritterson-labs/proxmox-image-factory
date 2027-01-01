# Disposable Ubuntu runner

This profile targets one Linux job on one disposable VM. Use it for qualification only. Do not give it a live registration until the controller enforces the [readiness contract](https://github.com/rritterson-labs/proxmox-actions-runner/blob/7d11302f82d12ed757556b43255b44cd82628c6d/docs/linux-guest.md), recovery and external isolation have been qualified, and the pilot has approval.

## Build and verify

The [manual workflow](../.github/workflows/build-runner.yml) produces a 32 GiB virtual Ubuntu Server 26.04 amd64 QCOW2, manifest and SHA256SUMS. Dispatch from a reviewed branch after the workflow lands on the default branch. Check the run and ref before downloading. Verify the extracted files with `sha256sum -c SHA256SUMS`. The manifest records the source digest, workflow commit, generation, installed kernel releases and runner archive digest. These checksums do not establish release approval.

Use the same signed Canonical input and offline disk expansion as the developer build. The [runner pin](../profiles/runner/release) comes from the [official Linux x64 release](https://github.com/actions/runner/releases/tag/v2.339.1). Check version and SHA-256 against the release before updating the pin. The builder verifies the download before upload and again inside the guest. The locked runner account extracts the archive and checks the installed listener version. Rebuild to refresh packages. Do not run the Codex first-boot hook, install developer accounts, seed SSH keys or put credentials in the image.

## Private qualification

Use a stopped, never-booted template outside the dedicated worker ID range. Start with one disposable local thin clone, four vCPUs, 8 GiB RAM, private writable EFI variables, q35, OVMF, VirtIO SCSI, a QGA channel and a verified isolated access port. Apply network policy before connecting the NIC. Use [NoCloud v2](../examples/network-config.yaml) with the clone's actual MAC and unique instance ID. Do not supply the developer access example. Provide approved DNS and synchronized time. Disable standby pools and recycling, cap job concurrency and allocated workers at one, and retain a documented manual recovery path.

1. Check that SSH service and socket are masked and the locked runner has no privileged memberships. Test reachability and denied access from outside the guest. Assume the entire worker can be compromised.
2. After a clean NoCloud boot and any requested reboot, query `/usr/local/libexec/runner-ready --json` via QGA. For live-capable profiles this reserves a root-owned 0600 empty staging file for this boot. QGA can override the service umask on new files. Write in place and preserve the reserved inode. A nonempty staging file blocks further admission. Treat a failed report as terminal. Match version 1, state `ready`, instance ID, boot UUID and generation against the external allocation. Recheck before mint and before delivery. A ping alone is insufficient. Enforce an external timeout and retire on identity changes, loss of evidence, failure or spent state.
3. Use an inert overlay for the first delivery. The watcher expects one 0600 root-owned file in the 0700 inbox at `/opt/actions-runner/jitconfig.env`, published by renaming its sibling `.tmp` file. Verify actual QGA modes before using credentials. The payload is one single-quoted JIT_CONFIG line of standard base64 with LF. The listener receives the validated configuration in its private process environment after privileges are dropped. It is absent from shell input and command arguments. Treat guest memory, process environment and diagnostic files as sensitive.
4. The first attempted consumption spends the disk before parsing. The service requests poweroff on exit. Reconcile the registration and destroy all owned disks and VM externally on every outcome. Refuse reuse after a controller restart without trustworthy assignment history. Keep public checks hosted.

## Test boundary

PR validation customizes a disposable verified download and boots only an overlay. The [QGA probe](../tests/runner_boot.py) exercises a required reboot, boot identity, missing readiness, file staging, execution as the restricted account and another boot with a persistent spent claim. DNS, time synchronization and the final listener invocation are simulated inside that overlay. Real package installation and the runner version check precede substitution. The manual build repeats the probe on its compressed disk before upload. Neither job contacts Proxmox or registers a runner. Network containment, real time sources, live JIT compatibility, crash recovery and registration cleanup require separate evidence.

## Trusted controller and inert qualification

Start with the existing immutable image and a generated static NoCloud seed on a disconnected clone. The current production image may still perform its legacy DNS check and reserve an empty staging inode. Never submit a registration to this trial. Verify both IPv6 identities, DNS, routes, time and actual packet policy in a separately approved qualification.

In the replacement profile an isolated instance uses the root-owned policy file. Inert readiness requires an empty, unarmed inbox. Live operation additionally needs the approved proxy, trust bundle and job restrictions. No live mode is approved by these tests. Image generation in the readiness report identifies the image build. Correlate the separate allocation generation through the controller's trusted record and NoCloud instance ID. Guest evidence is diagnostic only.

Only the trusted controller performs normal cleanup. After a controller failure a worker may remain running. Keep replacement admission drained while an administrator reconciles each generation. Never reuse a disk or replay delivery. Retain independent source review and release digest verification before deployment.
