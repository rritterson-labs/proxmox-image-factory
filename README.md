# Proxmox Image Factory

Proposed tooling for preparing versioned VM images for Proxmox VE. The first target is an Ubuntu 24.04 amd64 cloud image with a Codex development profile. A separate private deployment job will turn approved artifacts into site-specific templates.

**Status** — design review. There is no image build, release or deployment workflow yet.

- [Build and deployment audit](docs/architecture.md) compares Open Images with a small GitHub Actions workflow and identifies what a restricted Proxmox token must prove.
- [Implementation plan](docs/workplan.md) tracks the first validation PR through template retirement.
- [Proxmox Actions Runner](https://github.com/rritterson/proxmox-actions-runner) is a separate consumer. An interactive developer image and a disposable CI worker require different software and credentials.

Keep inventories, cluster addresses, job credentials, private keys and installation-specific configuration outside this repository.
