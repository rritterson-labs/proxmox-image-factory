# Image build and deployment audit

The manual build and [linked-clone first boot](manual-deployment.md#linked-clone-acceptance) have been exercised. The automated deployment design below is based on source inspection. Source links identify reviewed revisions. Check installed API versions before applying these findings.

## Decision

The [dedicated runner](linux-runner.md) pins the runner release and does not install Codex. The [Ubuntu 26.04 developer profile](ubuntu.md) uses Codex from npm's latest tag at customization and first boot. Record each resolved version. The Ubuntu 24.04 sources below are upstream comparisons only.

Start with a small repository-owned GitHub Actions workflow calling ordinary, locally testable scripts. Use libguestfs and QEMU for disk operations. Keep the image profile compatible with a single QCOW2 path argument so the Open Images workflow remains an option. No fork is needed now.

Keep three permissions separate. Public PR checks read the repo and run fixtures. A later trusted build produces a candidate without deployment credentials. A private, protected deployment job verifies a promoted release and uses the Proxmox REST API. No public job connects to the cluster.

## Open Images compared with our own workflow

| Question | Open Images at the reviewed revisions | Proposed native workflow |
| --- | --- | --- |
| Can GitHub host it? | Yes. Its [shared builder](https://github.com/open-img-cloud/.github/blob/da44502601122e6f543dc408cc053778f93dbff1/.github/workflows/build-libguestfs-image.yml) maps /dev/kvm into a signed tools container. | Check available disk and KVM first. Benchmark libguestfs software emulation for customization separately from boot testing. |
| What can we reuse? | The [Ubuntu hook](https://github.com/open-img-cloud/ubuntu-24.04/blob/0abe264d77fc45efb1afb1cf7cf9bb81bb48ce5b/build/customize.sh) takes one disk path. The workflow generalizes, sparsifies, smoke-tests and optionally signs images. | Own the package list, Codex update policy, cleanup, tests, manifests and release process. More maintenance, fewer implicit build steps. |
| How is Ubuntu verified? | The [Ubuntu caller](https://github.com/open-img-cloud/ubuntu-24.04/blob/0abe264d77fc45efb1afb1cf7cf9bb81bb48ce5b/.github/workflows/release.yml) supplies SHA256SUMS. The [explicit checksum branch](https://github.com/open-img-cloud/.github/blob/da44502601122e6f543dc408cc053778f93dbff1/.github/workflows/build-libguestfs-image.yml#L380-L455) fails on a missing entry or mismatch. Only the generic fallback can warn and continue. The Ubuntu caller does not authenticate the detached Canonical signature. | Verify SHA256SUMS.gpg against an independently trusted Ubuntu cloud-image signing key, require exactly one matching filename and verify bytes before parsing the disk. [Canonical reference](https://ubuntu.com/docs/public-images/public-images-how-to/verify-image-checksum/). |
| What does a test run retain? | Disabling publication still builds, and an [always-run upload](https://github.com/open-img-cloud/.github/blob/da44502601122e6f543dc408cc053778f93dbff1/.github/workflows/build-libguestfs-image.yml#L1158-L1165) attempts to retain build/output for seven days. | Fixture checks never build. A future manual test discards disks by default. Only the release job may publish approved outputs. |
| Does it test Proxmox first boot? | [Policy](https://github.com/open-img-cloud/.github/blob/da44502601122e6f543dc408cc053778f93dbff1/templates/cloud.cfg.d/99_oic-policy.cfg) includes NoCloud. The default QEMU test boots ConfigDrive. Optional runtime testing uses OpenStack. | Boot disposable overlays with distinct NoCloud seeds, then verify two actual Proxmox clones privately. |

A wrapper could verify Ubuntu first and pass the trusted digest as `upstream_sha256`. It would need to pin both the workflow and `shared_actions_ref`, constrain secrets and accept the artifact behavior. Reconsider this option when supporting more distributions if upstream exposes retention controls and a NoCloud test. Avoid maintaining a fork for a single profile.

The [oic-sync backend](https://github.com/open-img-cloud/oic-sync/blob/2ac17a3c796abfe459c4da16849faa7d508de120/src/oic_sync/backends/proxmox.py) is separate from the builder. It invokes local pvesh as root, tracks versions and scans cluster VM configurations for base disk references. Its [limitations](https://github.com/open-img-cloud/oic-sync/tree/2ac17a3c796abfe459c4da16849faa7d508de120#proxmox-ve) describe one node per run and untested Ceph storage. Exclude it from the deployment path. A configuration scan alone cannot certify that every RBD dependency is gone.

## Release contract

Version a profile independently of the Ubuntu serial. Bind the immutable release ID to the signed manifest, QCOW2 digest and size, architecture, firmware, disk bus, minimum size, cloud-init datasource, source commit, upstream image digest, resolved package inventory and bootstrap version. Check the expected issuer, repository and protected workflow identity before import. Do not trust a checksum downloaded beside an unauthenticated image.

Keep the sealed image free of users' credentials, runner registrations and site data. Install common packages offline. Supply SSH public keys, networking and user policy through private first-boot configuration. Test that a restricted user has no unintended sudo access. Public artifacts must pass a redistribution review for packaged software.

## Private deployment feasibility

A restricted token appears feasible for the managed-volume path. The following are source-derived permission checks, not a tested role. Use a privilege-separated token on a dedicated account with matching limited ACLs. Separate template management from job execution. Check the actual installed API schema, token visibility, pools and storage capabilities before writing.

| Operation | Required evidence and limits |
| --- | --- |
| Discover | Read node versions, quorum, eligible architectures, storage availability and capacity, VM ownership and task status. Require healthy storage and consistent inventory. Use an explicit resource pool and bounded VMID range. A next-ID lookup reserves nothing. |
| Stage | Upload a verified, uncompressed .qcow2 directly to the selected node using POST /nodes/{node}/storage/{stage}/upload with content=import. [Storage API](https://github.com/proxmox/pve-storage/blob/3ac027fd9fcd8fdfe6bb3acb1e4b58e8cd1cfde8/src/PVE/API2/Storage/Status.pm#L520-L625) checks Datastore.AllocateTemplate. Require dedicated file storage enabled for import and temporary upload capacity. [Uploads cannot be proxied](https://github.com/proxmox/pve-manager/blob/ca3bcb0f76d464d365294baa4e571388a6f21912/PVE/HTTPServer.pm#L179-L190). Avoid download-url and its extra node network privileges. |
| Create and import | POST /nodes/{node}/qemu with pool and VMID. Use a managed source such as `scsi0=target:0,import-from=stage:import/candidate.qcow2`. [Volume checks](https://github.com/proxmox/pve-storage/blob/3ac027fd9fcd8fdfe6bb3acb1e4b58e8cd1cfde8/src/PVE/Storage.pm#L686-L733) allow Datastore.Audit or AllocateSpace on import content. Arbitrary paths require root. [QEMU checks](https://github.com/proxmox/qemu-server/blob/f3896e47bef4c01587ecd38656f1ef22d4d40e3e/src/PVE/API2/Qemu.pm#L297-L350) distinguish storage IDs from paths. Test VM.Allocate, necessary VM.Config.* rights, bridge use and target Datastore.AllocateSpace. |
| Seal | Put converted VM disks and cloud-init media on eligible shared storage. [RBD](https://github.com/proxmox/pve-storage/blob/3ac027fd9fcd8fdfe6bb3acb1e4b58e8cd1cfde8/src/PVE/Storage/RBDPlugin.pm#L444-L454) stores guest disks, not import files. Verify boot order, serial console, QGA, firewall and disk layout. POST /nodes/{node}/qemu/{vmid}/template checks [VM.Allocate](https://github.com/proxmox/qemu-server/blob/f3896e47bef4c01587ecd38656f1ef22d4d40e3e/src/PVE/API2/Qemu.pm#L6872-L6882). |
| Qualify | [Clone](https://github.com/proxmox/qemu-server/blob/f3896e47bef4c01587ecd38656f1ef22d4d40e3e/src/PVE/API2/Qemu.pm#L4649-L4662) needs VM.Clone on the source and VM.Allocate on the destination or pool. Prove power, cloud-init, storage, network and task rights separately. Prove denial outside scope. Stop if narrower access fails. |

## Recovery and availability

Persist release digest, node, VMID, stage volume, task UPID and state before advancing. Serialize promotions per profile. After uncertainty, reconnect through a healthy endpoint, query the original task and inspect resources before retrying. A disconnected HTTP client does not cancel a task. Never replay an ambiguous write or adopt a foreign VMID.

Shared disks alone do not keep an offline template owner available. Qualify a second independently imported template on another healthy node for the same digest. Publish the approved node-to-VMID map atomically after both pass. Simulate owner loss and controller interruption. Pause on quorum loss or incomplete state. Roll back by switching the map and draining unused standbys. Keep old generations while clones, snapshots or unverified dependencies remain. Leave automatic deletion off until an independent storage-aware check and restore drill succeed.
