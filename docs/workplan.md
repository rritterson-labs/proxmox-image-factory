# Image factory workplan

Temporary tracking document. [Architecture and audit](architecture.md) records the decisions. Each implementation PR should replace completed items with links to tests, code or runbooks. Retire this file and its README link when the remaining decisions have permanent homes.

The [portable build and diagnostic procedure](local-build.md) covers both Ubuntu profiles. Verify the intended local scratch and mounted destination on a disposable builder before site adoption.

The [Ubuntu validation suite](ubuntu.md#validation), [manual candidate build](../.github/workflows/build-codex.yml) and [accepted Codex clone procedure](manual-deployment.md#linked-clone-acceptance) are documented. Verify [remote control after reboot](manual-deployment.md#remote-control-after-reboot) on the next enrolled clone. The remaining release work starts with release trust.

1. [ ] **Trusted release.** Require approval, signed manifest, provenance and an independent verification test. Reject wrong signer, stale approval and changed bytes. Keep PR workflows read-only. Withhold proprietary payloads unless distribution is permitted.
2. [ ] **Private deployment pilot.** Record version-specific token checks and storage preflight in the operator's private repo. Exercise direct upload, managed import to RBD, template conversion, restricted clone, negative ACL tests, interrupted task recovery, promotion and rollback in a disposable pool. No automated deletion.
   - [ ] **Provision GitHub PATs during private deployment.** After each Codex clone passes identity and first-boot checks, retrieve a repository-scoped, expiring PAT from the operator’s secret store. Send it over host-verified SSH on stdin to `gh auth login` as `codex` and configure the HTTPS credential helper. Keep tokens out of images, templates, NoCloud data, public jobs, command arguments and logs. Follow the [manual enrollment checks](manual-deployment.md#authenticate-github-cli-on-a-codex-clone) in a fresh session before handoff. Test missing or rejected credentials, rotation, revocation on decommission and isolation between clones. Keep the existing VM available if enrollment fails.
3. [ ] **Operations.** Test secondary owner failover, stale pools and dependent clones. Propose weekly upstream review PRs and security-triggered refreshes even when the base serial is unchanged. Require review before scheduling. Track last known good and quarantined digests separately.

The [Linux runner profile](linux-runner.md) has a separate manual workflow. Qualify its controller readiness checks, recovery and private isolation before live registration.

### Isolated Linux worker qualification

The branch-only hosted check renders a synthetic NoCloud network seed into a temporary root and exercises the isolated runner policy parser. No network configuration is applied. Qualify the existing image with static seeds before considering a rebuild. The isolated policy check and explicit listener proxy environment in this branch require a new candidate for live use. Test the actual networkd link-local and global addresses, DAD, DNS and time, proxy trust, disabled direct fallback and qualified native network isolation before promotion. Never include private seed data in artifacts.

### ARM64 compilation appliance

Use the [benchmark qualification procedure](benchmark.md) for the one-shot image. Compare a supervised managed VM against the paired hosted samples and retain the verified input hashes with the results.
