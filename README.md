# Proxmox Image Factory

Tooling under development for preparing versioned VM images for Proxmox VE. The first target is an Ubuntu 26.04 LTS amd64 cloud image with a Codex development profile. A separate private deployment job will turn approved artifacts into site-specific templates.

Use [Build Ubuntu Codex candidate](.github/workflows/build-codex.yml) on main or a reviewed repository branch to prepare a compressed 32 GiB virtual disk. Follow the [manual deployment guide](docs/manual-deployment.md) to download, verify and import it within three days. PR validation checks fixtures and builder tools without creating an image. The candidate is unsigned and needs a clone boot test.

- [Ubuntu profiles](docs/ubuntu.md) describes the inputs, first boot, SSH roles and on-demand updates.
- [Build and deployment audit](docs/architecture.md) compares Open Images with a small GitHub Actions workflow and identifies what a restricted Proxmox token must prove.
- [Implementation plan](docs/workplan.md) tracks the first validation PR through template retirement.
- [Proxmox Actions Runner](https://github.com/rritterson/proxmox-actions-runner) is a separate consumer. An interactive developer image and a disposable CI worker require different software and credentials.

Keep inventories, cluster addresses, job credentials, private keys and installation-specific configuration outside this repository.
