# Manual Ubuntu Codex candidate

## Build and download

1. Open **Actions → Build Ubuntu Codex candidate → Run workflow**. Select **main** or a reviewed branch in this repository for pre-merge testing. Verify the selected branch and commit before using its artifact. Only explicit branch dispatches build candidates. Tags and automatic PR events cannot start this job. No cluster access or repository secrets are required.
2. Check the successful run's commit and summary. Download the artifact while signed in within three days, then unzip it into an empty directory. Treat the contents as public. Never add keys, private user-data or tokens to this workflow.
3. Compare the two hashes in SHA256SUMS with the run summary. From the extracted folder run `shasum -a 256 -c SHA256SUMS` on macOS or `sha256sum -c SHA256SUMS` on Linux. Both files must pass. Check the ref, commit, acceleration mode, source digest, Codex version and disk sizes in manifest.json. The candidate is unsigned. These hashes detect transfer errors and do not independently establish trust in the workflow.
4. The compressed QCOW2 has a virtual capacity of 32 GiB. Use the size in the summary to plan staging space. Allow for the expanded disk on the destination. Keep a verified local copy if you need it after expiry.

## Import without booting

Use a new VM ID and an isolated test network. Keep the previous template available until the clone passes validation.

1. Upload `ubuntu-codex-26.04-amd64.qcow2` to file storage accepting **Import** content on the target Proxmox node. Create an empty Linux VM with no installation media or default OS disk. Under **System**, choose **Machine → q35**, **BIOS → OVMF (UEFI)**, and VirtIO SCSI. Add a persistent 4 MiB EFI disk on shared VM storage. For the configuration tested here leave **Pre-Enroll keys** unchecked (Secure Boot off). Add a VirtIO NIC on the test network and enable the QEMU guest agent. Leave automatic startup off.
   For an empty stopped VM without an EFI disk, the equivalent firmware settings are:

   ```sh
   qm set "$VMID" --machine q35 --bios ovmf --efidisk0 "${TARGET}:0,efitype=4m,pre-enrolled-keys=0"
   ```

   The EFI disk persists firmware variables. The bootloader lives in the EFI System Partition of the imported OS disk. Keep both disks available to every eligible node.

2. Import the disk to the VM as **scsi0** on the target VM storage (for example Ceph RBD). For a shell import from a verified local file on the node, use `qm disk import "$VMID" "$FILE" "$TARGET"` with the new VM ID, absolute file path and destination storage ID. Attach the resulting unused disk as scsi0 in Hardware. Set scsi0 first in Boot Order.
3. Add a CloudInit drive on shared VM storage and choose NoCloud. A serial console is useful for diagnostics. For a reusable template, convert before boot. Use a full clone for independent disks or a linked clone on compatible storage. Retain the base template while linked clones depend on it. For a direct deployment, skip conversion and use the stopped VM. Optionally enlarge scsi0 before first boot.

## Prepare a stopped VM or clone

Use the final VM ID and its own net0 MAC from `qm config "$VMID"`. Do this after cloning. Use trusted shared file storage with **Snippets** enabled on all eligible nodes. Restrict write access to administrators because the snippets control administrator access.

1. Render [access.yaml](../examples/access.yaml) privately with two distinct SSH public keys per the [access policy](ubuntu.md#clone-access). Add the desired `hostname` as a top-level field. Keep password logins disabled.
2. Render [network-config.yaml](../examples/network-config.yaml) privately with the VM's lowercase, colon-separated MAC. Keep the quotes, use version 2 and omit `set-name`. DHCP supplies DNS servers by default. To accept search domains from a trusted DHCP server, add `dhcp4-overrides: {use-domains: true}` under `primary`. Alternatively set `nameservers.search` explicitly or use the commented override for both DNS servers and search domains. Custom network data replaces the Proxmox-generated network settings, including IP and DNS fields. Do not wrap this document in `network:`.
3. Store the files under unique names on the snippets storage. Set `SNIPPETS` to its Proxmox storage ID and `USER_FILE` and `NETWORK_FILE` to the respective filenames. For a fresh VM without other custom data, attach both in one command:

   ```sh
   qm set "$VMID" --citype nocloud --ciupgrade 0 \
     --cicustom "user=$SNIPPETS:snippets/$USER_FILE,network=$SNIPPETS:snippets/$NETWORK_FILE"
   qm cloudinit update "$VMID"
   qm config "$VMID"
   ```

4. Before boot, verify both references, key assignments, MAC and the absence of placeholders. Inspect the generated seed’s `meta-data` and record its `instance-id`. Require a distinct ID for each clone. If you supply custom NoCloud metadata, set a fresh instance-id per clone and keep it stable across reboots. Set local-hostname there if sharing user-data without a hostname. The generic defaults shown by `qm cloudinit dump` may differ from custom files.

**Existing VMs:** Do not replace a working seed casually. Proxmox can derive the NoCloud instance ID from user and network data. Changing either may rerun per-instance provisioning and regenerate SSH host keys. Test changes on a disposable VM first.

### Why omit the rename?

On the first direct deployment, dracut configured DHCP on an active interface before cloud-init processed a generated v1 request to rename it to eth0. The rename failed as busy and cloud-init exited 2. The full upgrade and CLI refresh succeeded, but the safety check skipped the requested reboot. Matching by MAC without renaming lets Ubuntu keep its interface name. Preserve the reboot check so unrelated warnings still block automatic restarts.

## Accept the VM

Verify q35, OVMF, efidisk0 and scsi0 in the VM configuration. Run `test -d /sys/firmware/efi && findmnt /boot/efi` after boot and after a reboot. Allow APT and npm egress. Verify SSH host fingerprints out of band via the console or guest agent. Connect with `ssh -o IdentitiesOnly=yes -i /path/to/admin-key vmadmin@HOST`. For progress use `sudo tail -f /var/log/cloud-init-output.log`. As vmadmin run `cloud-init status --wait`, allow any requested reboot, reconnect and check it again. Require success, working guest agent, expected disk growth (`df -h /`), passwordless admin sudo and a working `codex --version` as codex. Check `sudo -l -U codex` as root for unintended privileges. Reject crossed keys, password or root login and shared host keys or machine IDs across clones. Inspect /var/log/cloud-init-output.log on failure. Keep the prior VM until the new one is ready. Enroll accounts privately only after validation.

Compare `cloud-init query instance_id` with the recorded ID on both boots. It should stay constant through reboot. Check DNS servers and search domains with `resolvectl status` and test a known short name using `getent hosts SHORTNAME` if you use search domains.

Check `cloud-init status --long`, `ip -br address`, DNS resolution and the kernel reported by `uname -r`. Exit 2 means degraded completion. Inspect `/var/log/cloud-init.log`, `/run/reboot-required` and the upgrade marker before deciding on a manual reboot. Compare `/proc/sys/kernel/random/boot_id` across boots. A clean second boot alone does not prove first-boot success.

## Authenticate GitHub CLI on a Codex clone

After validating the VM and verifying its host fingerprint, connect as the
account that runs Codex. Substitute your private connection details.

```sh
ssh -o IdentitiesOnly=yes -i /path/to/codex-key codex@HOST
```

For persistent access across remote sessions, run this block in Bash on
the clone. Paste a GitHub personal access token (PAT) at the hidden prompt.
Use a token scoped to the intended repositories and required operations.

```bash
(
  set +x
  umask 077
  unset GH_TOKEN GITHUB_TOKEN
  read -rsp 'GitHub PAT: ' GH_PAT || exit 1
  echo
  printf '%s' "$GH_PAT" | gh auth login --hostname github.com \
    --git-protocol https --with-token || exit 1
  unset GH_PAT
  gh auth setup-git --hostname github.com
)
```

Open a fresh Codex login session without token environment overrides.
Confirm the expected identity and substitute a repository the account
should access. A public repository alone cannot prove private access.

```sh
gh auth status --hostname github.com
gh api user --jq .login
gh repo view OWNER/REPO
```

On a headless guest, [GitHub CLI](https://cli.github.com/manual/gh_auth_login)
can fall back to plaintext storage in `~/.config/gh/hosts.yml`. Check the
reported storage location and restrict access. Never turn an enrolled VM
into a reusable image or template. See the [private deployment plan](workplan.md).

## Linked-clone acceptance

The operator accepted the Ubuntu 26.04 Codex first-boot milestone on 2026-12-24. Two linked clones booted with NoCloud, acquired the intended networking, rebooted automatically and supported separate remote Codex sessions after enrollment. Both reported clean cloud-init status after reboot, distinct instance IDs, machine IDs and Ed25519 host fingerprints. Both ran kernel 7.0.0-56-generic and Codex CLI 0.180.0.

Administrator evidence from one clone showed two boots, a successful first cloud-final service, an APT full-upgrade command and denied sudo for codex. To repeat these checks as vmadmin immediately after the initial reboot, run

```sh
sudo journalctl --list-boots
sudo journalctl -b -1 -u cloud-final --no-pager
sudo grep -A3 'Commandline:.*full-upgrade' /var/log/apt/history.log
sudo -l -U codex
```

Review the APT transaction and cloud-init logs for errors. Compare identities privately across guests and across boots. For each key, first confirm login to the intended account, then try the other account with the same key. For direct SSH with a verified host fingerprint, use a fresh connection for each trial.

```sh
ssh -F /dev/null -S none -o IdentitiesOnly=yes -o PreferredAuthentications=publickey -i KEY ACCOUNT@HOST true
```

Require explicit public-key denial for crossed keys. Connection failures are inconclusive. Reject unintended access. On a disposable failure test, verify that failed provisioning blocks acceptance and the automatic reboot.

The linked-clone result does not establish independent full-clone storage, negative login tests, failure injection or runner isolation. Verify these separately when exercising those paths. On the next clone with a private time policy, check the expected time zone, synchronization and actual selected source after the network settles. With Chrony, use `timedatectl status` and `chronyc -N sources -v`. The selected server carries the `^*` marker.

## Remote control after reboot

On each provisioned clone, sign in privately as `codex`, run `codex remote-control start` and complete enrollment. Never enroll the template. The image enables systemd lingering for `codex` so the [user service](../profiles/codex-remote.service) runs without an interactive login. It checks the saved `remoteControlEnabled` preference in `~/.codex/app-server-daemon/settings.json` before running `codex app-server daemon start`. This command reloads the preference under the daemon lock so a concurrent opt-out is respected. Missing or disabled settings skip startup. The service retries failed starts every 30 seconds and does not supervise the daemon after startup.

To verify a clone, confirm it is online, reboot it from Proxmox and wait for it to return in the remote client **before any SSH login**. Open a new session and confirm the hostname and changed boot ID. If it stays offline, inspect the following as `codex` after recording the failure.

```sh
loginctl show-user codex -p Linger
systemctl --user status codex-remote.service
journalctl --user -b -u codex-remote.service
```

Expect `Linger=yes`. An active (exited) service indicates the start command succeeded. Verify connectivity from the remote client separately. To opt out across boots, run `codex app-server daemon disable-remote-control` as `codex`. To opt in again, run `codex remote-control start`. Recheck the preference and commands when upgrading the CLI.
