# Ubuntu 26.04 LTS profiles

The [manual build](manual-deployment.md) produces an unbooted candidate. PR checks exercise disposable inputs. Only the manual build produces a downloadable candidate.

The Ubuntu 26.04 x64 runner uses Resolute archive and security sources. The [acceleration check](../scripts/runner-accel.sh) asks paused QEMU whether KVM is active and selects the matching libguestfs backend setting. If KVM is unavailable, it checks TCG software emulation and warns about the slower path. The manifest records the selected setting. The runner account and its groups are local to the temporary host.

The networked builder scopes QEMU user networking to the libguestfs process. On the hosted runner the default appliance received a link-local address without a usable gateway. The builder makes the optional passt probe unavailable on its own PATH so libguestfs selects SLIRP. Guest commands check the route, resolver, required hosts and signed indexes. No DNS or hosts overrides are written into the image.

## Candidate inputs

Use Canonical's [Resolute amd64 release](https://cloud-images.ubuntu.com/releases/resolute/release/), specifically `ubuntu-26.04-server-cloudimg-amd64.img`, `SHA256SUMS` and `SHA256SUMS.gpg` from one release. The [builder](../scripts/build_candidate.py) exports only the pinned [Ubuntu cloud-image signer](https://ubuntu.com/docs/public-images/public-images-how-to/verify-image-checksum/) to a temporary keyring and records the exact source SHA-256. Never trust keys supplied alongside an unverified download.

[verified_copy.py](../scripts/verified_copy.py) accepts a local release directory, keyring and new output path. It verifies the detached signature and matching digest before exposing a working copy. Keep the source immutable. The [customization hook](../scripts/customize.sh) takes one verified working file and modifies it in place. Throw away that copy on any failure. Never use a live disk.

| PROFILE | Contents |
| --- | --- |
| ubuntu-runner | [Disposable Linux runner](linux-runner.md) with separate packages, account, readiness checks and reboot policy. The developer first-boot procedure below does not apply. |
| ubuntu-base | [Base packages](../profiles/ubuntu-base.packages), including SSH, cloud-init and QEMU guest agent. Supply a separate user policy. |
| ubuntu-codex (default) | Base plus [development tools](../profiles/ubuntu-codex.packages), including compilers, Go, Node/npm, Git, gh and Python venv. Includes the CLI and restricted default account policy. |

All uploaded scripts and policy files must belong to root in the guest. The hook runs guest chown immediately after each upload to avoid the version-dependent --chown parser, then explicitly sets mode 0755 on scripts and 0644 on policy files because [virt-customize preserves source ownership](https://libguestfs.org/virt-customize.1.html#upload-FILE:DEST). Verify the numeric ownership and modes on the candidate before deployment. The build writes the selected profile to `/etc/image-factory-profile`. A missing or invalid profile fails first-boot provisioning. A Codex guest must successfully run the installer even if its build already includes a working CLI. The installer checks that the CLI exposes the required daemon and remote-control commands with `--help`.

## Clone access

Supply both public keys through Proxmox NoCloud custom user-data. Render [access.yaml](../examples/access.yaml) privately for each deployment. Reject any remaining placeholder, duplicate key, malformed key or unexpected account before starting a clone. Attach the rendered snippet as the user portion of cicustom. Supply a separate [NoCloud v2 network snippet](manual-deployment.md#prepare-a-stopped-vm-or-clone) for the target NIC. Leave metadata generation to Proxmox for new instances. A custom user file replaces generated user-data, so include both keys in the file. Disable ciupgrade to avoid duplicate package processing if using generated data later.

- **codex** has no sudo rules or privileged supplemental groups. Select one of three SSH login public keys by domain (development, general administration or Phase 3A).
- **vmadmin** has passwordless sudo and one separate administrator public key shared across those domains. Its private key grants root-equivalent access across all of them. Keep it on the administrator's client, restrict access to each local copy, disable agent forwarding and rotate all copies together.
- Keep login keys separate from each VM's unique SSH host keys. Do not bake any site keys, account tokens, Git credentials or Codex sessions into the image. A future private deployment hook can handle account enrollment after validation.

## Updates and readiness

Use standard Ubuntu repositories and refresh images regularly. This profile does not enroll guests in Ubuntu Pro. Standard updates cannot supply Pro-only fixes.

The [installer](../scripts/install-codex.sh) resolves `@openai/codex@latest` at image customization and again during first boot. The template records the original CLI version in `/var/lib/image-factory/codex-build-version`. The latest successful install writes `/var/lib/image-factory/codex-version`. This intentionally allows two clones of the same template to run different CLI versions. The npm install runs as root and depends on the registry and platform package being available.

The [cloud-init per-instance script](../scripts/first-boot.sh) runs a strict APT index refresh and noninteractive full-upgrade before refreshing Codex. Package removals are possible. Allow outbound access to the configured APT and npm sources. Preserve the per-instance script if cleaning the image. Never boot the sealed template. A changed NoCloud instance ID can run initialization again.

The [reboot policy](../profiles/99-image-factory.cfg) requests one reboot only after the upgrade marker exists, a reboot is required and cloud-init reports success. The marker lives in /run and disappears at reboot. On error, inspect cloud-init logs and reject the clone. SSH or guest-agent connectivity alone cannot establish readiness. Wait for cloud-init completion and any requested reboot, reconnect, then check versions, login roles and host identities before handing the VM to an operator.

For a later update, vmadmin runs `sudo /usr/local/sbin/image-factory-install-codex`. There is no periodic CLI updater.

## Validation

Run from the repository root with Bash, Ruby, GnuPG, Python 3, ShellCheck and actionlint installed.

```sh
for script in scripts/*.sh tests/*.sh; do bash -n "$script" || exit 1; done
shellcheck scripts/*.sh tests/*.sh
actionlint
ruby tests/check_policy.rb
python3 -B -m unittest discover -s tests -v
```

GitHub runs independent checks on Ubuntu 26.04. The four guest jobs each download and authenticate a fresh Canonical cloud disk. They run in parallel and discard their work.

- **validate** runs lint, fixture tests, policy checks and real GnuPG signature checks.
- **cloud-init** validates the public access example in an Ubuntu container. Validate the real SSH keys privately.
- **codex-cli** exercises the actual latest CLI installer in a disposable Ubuntu 26.04 container and checks its recorded version.
- **guest (runner)** checks a fully customized disposable worker through the [QGA probe](linux-runner.md#test-boundary).
- **guest (packages)** checks the installed virt-customize parser, then resolves Ubuntu and npm hosts inside the appliance, checks npm HTTPS access, requires a successful signed APT refresh and simulates installation of the actual Codex package list. It does not install the toolchain.
- **guest (network)** boots an uncustomized signed Ubuntu overlay with an isolated VirtIO NIC, QEMU DHCP and the [network example](../examples/network-config.yaml). It simulates the upgrade and reboot markers, exercises the production power-state condition and checks DHCP, interface stability and clean completion across one reboot. It also installs the Codex user service with an inert CLI, models opt-in on the first boot and verifies one invocation as codex on the second boot without SSH. It does not install packages, contact Proxmox or establish a real remote session.
- **guest (firmware)** grows the partition and filesystem, checks the EFI fallback loader, then uses an isolated overlay with fresh OVMF variables, q35, VirtIO SCSI and no NIC. NoCloud boot commands require Linux EFI mode and distinct kernel boot IDs on both sides of a reboot.

The manual workflow repeats the firmware test on the compressed, customized candidate before upload. This early boot probe deliberately stops before the first-boot upgrade. Test full provisioning, SSH roles, guest agent, identity and reboot behavior on a [Proxmox VM or clone](manual-deployment.md).
