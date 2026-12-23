# Parse only configuration. Never execute a command from a profile.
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
  raise unless user.fetch("name") == "codex" && user.fetch("sudo") == false && user.fetch("groups").empty?
end
raise unless accounts.last.fetch("sudo") == ["ALL=(ALL:ALL) NOPASSWD:ALL"]
raise unless accounts.all? { |user| user.fetch("lock_passwd") }
raise unless accounts.map { |u| u.fetch("ssh_authorized_keys") } == [
  ["REPLACE_WITH_DOMAIN_CODEX_PUBLIC_KEY"], ["REPLACE_WITH_ADMIN_PUBLIC_KEY"]
]
