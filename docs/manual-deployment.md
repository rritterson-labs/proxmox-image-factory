# Manual Ubuntu Codex candidate

## Build and download

1. Open **Actions → Build Ubuntu Codex candidate → Run workflow**. Select **main** or a reviewed branch in this repository for pre-merge testing. Verify the selected branch and commit before using its artifact. Only explicit branch dispatches build candidates. Tags and automatic PR events cannot start this job. No cluster access or repository secrets are required.
2. Check the successful run's commit and summary. Download the artifact while signed in within three days, then unzip it into an empty directory. Treat the contents as public. Never add keys, private user-data or tokens to this workflow.
3. Compare the two hashes in SHA256SUMS with the run summary. From the extracted folder run `shasum -a 256 -c SHA256SUMS` on macOS or `sha256sum -c SHA256SUMS` on Linux. Both files must pass. Check the ref, commit, acceleration mode, source digest, Codex version and disk sizes in manifest.json. The candidate is unsigned. These hashes detect transfer errors and do not independently establish trust in the workflow.
4. The compressed QCOW2 has a virtual capacity of 32 GiB. Use the size in the summary to plan staging space. Allow for the expanded disk on the destination. Keep a verified local copy if you need it after expiry.

## Import without starting the template

Use a new VM ID and an isolated test network. Keep the previous template available until the clone passes validation.

1. Upload `ubuntu-codex-26.04-amd64.qcow2` to file storage accepting **Import** content on the target Proxmox node. Create an empty Linux VM with no installation media or default OS disk. Under **System**, choose **Machine → q35**, **BIOS → OVMF (UEFI)**, and VirtIO SCSI. Add a persistent 4 MiB EFI disk on shared VM storage. For the configuration tested here leave **Pre-Enroll keys** unchecked (Secure Boot off). Add a VirtIO NIC on the test network and enable the QEMU guest agent. Leave automatic startup off.
   For an empty stopped VM without an EFI disk, the equivalent firmware settings are:

   ```sh
   qm set "$VMID" --machine q35 --bios ovmf --efidisk0 "${TARGET}:0,efitype=4m,pre-enrolled-keys=0"
   ```

   The EFI disk persists firmware variables. The bootloader lives in the EFI System Partition of the imported OS disk. Keep both disks available to every eligible node.

2. Import the disk to the VM as **scsi0** on the target VM storage (for example Ceph RBD). For a shell import from a verified local file on the node, use `qm disk import "$VMID" "$FILE" "$TARGET"` with the new VM ID, absolute file path and destination storage ID. Attach the resulting unused disk as scsi0 in Hardware. Set scsi0 first in Boot Order.
3. Add a CloudInit drive on shared storage, use NoCloud, add a serial port and select the serial console. Convert to template **before booting**.
4. Create a full clone. Optionally enlarge scsi0 before first boot. Configure its IP and DNS via Proxmox. Privately render [access.yaml](../examples/access.yaml) with separate public keys for codex and vmadmin per the [access policy](ubuntu.md#clone-access). Put that file on snippets storage available on every eligible node. Attach it to the stopped clone, for example with `qm set "$CLONE_ID" --cicustom "user=$SNIPPETS:snippets/$FILE_NAME" --ciupgrade 0`. Regenerate the CloudInit drive. Verify user-data, networking and the unique instance ID before starting the clone.

## Accept the clone

Verify q35, OVMF, efidisk0 and scsi0 in the clone configuration. Run `test -d /sys/firmware/efi && findmnt /boot/efi` after boot and after a reboot. Allow APT and npm egress. Verify SSH host fingerprints out of band via the console. As vmadmin run `cloud-init status --wait`, allow any requested reboot, reconnect and check it again. Require success, working guest agent, expected disk growth (`df -h /`), passwordless admin sudo and a working `codex --version` as codex. Check `sudo -l -U codex` as root for unintended privileges. Reject crossed keys, password or root login and shared host keys or machine IDs across clones. Inspect /var/log/cloud-init-output.log on failure. Keep the prior VM until the new one is ready. Enroll accounts privately only after validation.
