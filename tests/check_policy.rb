# Parse configuration and require an exact match before exercising the isolated predicate.
require "yaml"

def config(file)
  text = File.read(file)
  raise "Expected cloud-config" unless text.start_with?("#cloud-config\n")
  YAML.safe_load(text)
end

policy = config("profiles/99-image-factory.cfg")
raise unless policy.fetch("disable_root") && policy.fetch("ssh_deletekeys")
%w[ssh_pwauth package_update package_upgrade].each { |key| raise unless policy.fetch(key) == false }
power = policy.fetch("power_state")
raise unless power.fetch("mode") == "reboot"
raise unless power.fetch("condition") == ["sh", "-c", "test -f /run/image-factory-upgraded && test -f /run/reboot-required && cloud-init status --wait"]

default = config("profiles/99-image-factory-codex.cfg").fetch("system_info").fetch("default_user")
accounts = config("examples/access.yaml").fetch("users")
raise unless accounts.map { |u| u.fetch("name") } == %w[codex vmadmin]
[default, accounts.first].each do |user|
  raise unless user.fetch("name") == "codex" && user.fetch("sudo").nil?
end
raise unless default.fetch("groups") == "" && !accounts.first.key?("groups")
raise unless accounts.last.fetch("sudo") == ["ALL=(ALL:ALL) NOPASSWD:ALL"]
raise unless accounts.all? { |user| user.fetch("lock_passwd") }
raise unless accounts.map { |u| u.fetch("ssh_authorized_keys") } == [
  ["REPLACE_WITH_DOMAIN_CODEX_PUBLIC_KEY"], ["REPLACE_WITH_ADMIN_PUBLIC_KEY"]
]

# Exercise the exact allowlisted reboot predicate above in an isolated directory.
# Substitute only the two marker paths and provide a fake cloud-init on PATH.
require "tmpdir"
Dir.mktmpdir do |dir|
  File.write(File.join(dir, "cloud-init"), <<~'SH')
    #!/bin/sh
    [ "$*" = "status --wait" ] || exit 10
    exit "$STATUS"
  SH
  File.chmod(0o700, File.join(dir, "cloud-init"))
  predicate = power.fetch("condition").last.gsub("/run/", "./")
  upgraded = File.join(dir, "image-factory-upgraded")
  reboot = File.join(dir, "reboot-required")
  [true, false].repeated_permutation(2) do |finished, needed|
    [[finished, upgraded], [needed, reboot]].each do |present, path|
      File.write(path, "") if present
      File.delete(path) if !present && File.exist?(path)
    end
    [0, 1, 2].each do |code|
      env = {"PATH" => dir, "STATUS" => code.to_s}
      result = system(env, "/bin/sh", "-c", predicate, chdir: dir)
      unless result == (finished && needed && code.zero?)
        raise "Unexpected reboot decision for upgraded=#{finished}, required=#{needed}, status=#{code}"
      end
    end
  end
end

build = YAML.safe_load(File.read(".github/workflows/build-codex.yml"))
raise unless (build["on"] || build[true]).keys == ["workflow_dispatch"]
raise unless build.fetch("permissions") == {"contents" => "read"}
job = build.fetch("jobs").fetch("candidate")
raise unless job.fetch("if") == "github.ref_type == 'branch'"
raise unless job.fetch("runs-on") == "ubuntu-26.04"
upload = job.fetch("steps").find { |step| step["id"] == "upload" }.fetch("with")
raise unless upload.fetch("retention-days") == 3 && upload.fetch("if-no-files-found") == "error"
raise unless upload.fetch("path").lines.map(&:strip).sort == %w[build-output/candidate/SHA256SUMS build-output/candidate/manifest.json build-output/candidate/ubuntu-codex-26.04-amd64.qcow2]

validation = YAML.safe_load(File.read(".github/workflows/validate.yml"))
raise unless (validation["on"] || validation[true]).key?("pull_request")
strategy = validation.fetch("jobs").fetch("guest").fetch("strategy")
raise unless strategy.fetch("fail-fast") == false
raise unless strategy.fetch("matrix").fetch("stage").sort == %w[firmware network packages runner]

network = YAML.safe_load(File.read("examples/network-config.yaml"))
raise unless network.fetch("version") == 2
raise unless network.fetch("ethernets") == {
  "primary" => {"match" => {"macaddress" => "REPLACE_WITH_VM_MAC"},
                "dhcp4" => true, "dhcp-identifier" => "mac"}
}
seed = YAML.safe_load(File.read("profiles/99-image-factory.cfg") + File.read("tests/network-boot.yaml"))
raise unless seed.fetch("power_state") == power && seed.key?("bootcmd") && seed.key?("runcmd")

runner = YAML.safe_load(File.read(".github/workflows/build-runner.yml"))
raise unless (runner["on"] || runner[true]).keys == ["workflow_dispatch"]
raise unless runner.fetch("permissions") == {"contents" => "read"}
steps = runner.fetch("jobs").fetch("candidate").fetch("steps")
upload = steps.index { |step| step["id"] == "upload" }

raise unless steps[upload]["with"].fetch("path").lines.map(&:strip).sort == %w[build-output/candidate/SHA256SUMS build-output/candidate/manifest.json build-output/candidate/ubuntu-runner-26.04-amd64.qcow2]
worker = config("profiles/runner/cloud.cfg")
raise unless worker.fetch("users").empty? && worker.fetch("disable_root") && !worker.fetch("ssh_pwauth")

[[build, "build"], [runner, "build-runner"]].each do |workflow, command|
  steps = workflow.fetch("jobs").fetch("candidate").fetch("steps")
  qualify = steps.index { |step| step["run"] == "bash scripts/runner-accel.sh #{command}" }
  raise unless qualify && qualify < steps.index { |step| step["id"] == "upload" }
  diagnostics = steps.last
  raise unless diagnostics["if"].include?("always()")
  raise unless diagnostics["with"]["path"].lines.map(&:strip).sort == %w[build-output/diagnostics/*.log build-output/diagnostics/SHA256SUMS build-output/diagnostics/results.json]
end

portable = validation.fetch("jobs").fetch("portable")
raise unless portable["strategy"]["matrix"]["profile"].sort == %w[ubuntu-codex ubuntu-runner]
raise if portable["steps"].any? { |step| step["uses"].to_s.include?("upload-artifact") }
