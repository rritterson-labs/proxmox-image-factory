# Working on Proxmox Image Factory

Keep README.md focused on human instructions for building, verifying and deploying images. Put agent guidance here. Consult the [architecture](docs/architecture.md) and [workplan](docs/workplan.md) before changing scope.

- Keep inventories, cluster addresses, credentials, private keys, rendered user-data and site-specific configuration outside this public repository, its artifacts and its logs. Use placeholders or disposable fixtures.
- Keep candidate builds manually dispatched with read-only repository permissions. PR checks may use disposable signed Ubuntu inputs and test overlays. Do not publish images from PR validation, connect to Proxmox or deploy from public jobs.
- Preserve Canonical signature verification, guest ownership checks and isolation between codex and vmadmin. Never boot or customize a live disk. Boot only disposable overlays for automated tests.
- Run the [local checks](docs/ubuntu.md#validation) and inspect every GitHub validation job. Include a regression check for any build failure. Distinguish fixture, package simulation, firmware and full candidate results in reports.
- Keep the [implementation plan](docs/workplan.md) current. The [CI runner project](https://github.com/rritterson-labs/proxmox-actions-runner) is a separate consumer.
