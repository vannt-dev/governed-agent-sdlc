from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from agentkit import codex_hook
from agentkit.generator import generate_codex, install_scaffold

ROOT = Path(__file__).resolve().parents[1]


def load_hook(name: str):
    hooks = ROOT / "hooks"
    sys.path.insert(0, str(hooks))
    spec = importlib.util.spec_from_file_location(name, hooks / f"{name}.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


host = load_hook("guard_host")

# Commands that only read the state of the machine, or change nothing outside the project.
HOST_ALLOWED_COMMANDS = (
    # services, read only
    "systemctl status nginx",
    "systemctl is-active --quiet nginx",
    "systemctl list-units --type=service",
    "systemctl -H web1 show nginx -p ActiveState",
    "systemctl cat nginx",
    "systemctl start nginx",
    "systemctl --user restart pipewire",
    "systemctl",
    "service nginx status",
    "service --status-all",
    "journalctl -u nginx --since today",
    # containers, read only or the agent's own
    "docker ps -a",
    "docker logs -f web",
    "docker system df",
    "docker volume ls",
    "docker volume inspect data",
    "docker rm web",
    "docker container ls",
    "docker run --rm -it alpine sh",
    "docker -H tcp://build:2375 images",
    "podman ps",
    # clusters and infrastructure, read only or dry runs
    "kubectl get pods -A",
    "kubectl -n prod describe deployment web",
    "kubectl delete pod web --dry-run=client",
    "kubectl apply -f k8s/",
    "helm list -A",
    "helm uninstall web --dry-run",
    "terraform plan",
    "terraform plan -destroy",
    "terraform -chdir=infra apply",
    "tofu validate",
    # disks and mounts, read only
    "mount",
    "mount -l",
    "mount -t ext4",
    "findmnt",
    "df -h",
    "lsblk",
    "fdisk -l",
    "fdisk -l /dev/sda",
    "sfdisk --dump /dev/sda",
    "parted -l",
    "parted /dev/sda print",
    "wipefs /dev/sdb",
    "dd if=/dev/zero of=disk.img bs=1M count=10",
    "dd if=/dev/sda of=backup.img",
    "dd if=image.iso of=/dev/null",
    # power, cancelled
    "shutdown -c",
    # text that only names a command
    "echo 'sudo reboot now'",
    'git commit -m "refuse systemctl stop and kubectl delete"',
    'grep -rn "docker system prune" docs/',
    "cat <<'EOF' > notes.md\nsudo reboot\nterraform destroy\nEOF",
    "man shutdown",
    "which mkfs.ext4",
    "command -v reboot",
    "ssh web1 uptime",
    "ssh -p 2222 web1 'systemctl status nginx'",
)

# Commands that stop, wipe or power off something that is not the project.
HOST_DENIED_COMMANDS = (
    # services
    "systemctl stop nginx",
    "systemctl disable --now nginx",
    "systemctl mask nginx",
    "systemctl restart nginx",
    "systemctl kill nginx",
    "systemctl --no-block stop nginx",
    "systemctl -H web1 stop nginx",
    "systemctl isolate rescue.target",
    "systemctl reboot",
    "systemctl poweroff",
    "service nginx stop",
    "service nginx restart",
    "rc-service nginx stop",
    # power
    "reboot",
    "sudo reboot",
    "reboot -f",
    "shutdown -r now",
    "shutdown now",
    "halt",
    "poweroff",
    "/sbin/reboot",
    "init 6",
    "telinit 0",
    # containers
    "docker rm -f web",
    "docker rm --force web",
    "docker rm -fv web",
    "docker container rm -f web",
    "docker system prune",
    "docker system prune -af --volumes",
    "docker volume rm data",
    "docker volume remove data",
    "docker volume prune -f",
    "docker --context prod system prune -f",
    "docker -H tcp://prod:2375 rm -f web",
    "podman rm -f web",
    "podman system reset -f",
    # clusters and infrastructure
    "kubectl delete pod web",
    "kubectl -n prod delete deployment web",
    "kubectl --context=prod delete ns staging",
    "kubectl delete pod web --dry-run=none",
    "kubectl drain node-1 --ignore-daemonsets",
    "helm uninstall web",
    "helm -n prod delete web",
    "helm del web",
    "terraform destroy",
    "terraform destroy -auto-approve",
    "terraform -chdir=infra destroy",
    "terraform apply -destroy -auto-approve",
    "tofu destroy",
    # disks and mounts
    "mkfs.ext4 /dev/sdb1",
    "mkfs -t xfs /dev/sdb1",
    "mke2fs /dev/sdb1",
    "mkswap /dev/sdb2",
    "wipefs -a /dev/sdb",
    "dd if=/dev/zero of=/dev/sda bs=1M",
    "dd if=image.iso of=/dev/disk2",
    "dd if=image.iso of=$DEVICE",
    "dd if=image.iso of=//./PhysicalDrive1",
    "mount /dev/sdb1 /mnt",
    "mount -o remount,rw /",
    "mount -a",
    "umount /mnt",
    "umount -l /",
    "fdisk /dev/sda",
    "sfdisk /dev/sda < layout.txt",
    "parted /dev/sda mklabel gpt",
    "parted -s /dev/sda rm 1",
    "parted /dev/sda",
    "sgdisk -Z /dev/sda",
    # Windows commands run from a POSIX shell
    "sc stop Spooler",
    "net stop Spooler",
    "shutdown /r /t 0",
    "diskpart /s wipe.txt",
    "format D: /q",
    # every way the command line can hide one
    "FOO=1 sudo -E systemctl stop nginx",
    "env DEBUG=1 kubectl delete pod web",
    "timeout 5 docker system prune -f",
    "nohup reboot &",
    "cd infra && terraform destroy -auto-approve",
    "make build; sudo reboot",
    "false || docker volume rm data",
    "docker ps | grep web && docker rm -f web",
    'bash -c "systemctl stop nginx"',
    "sh -c 'reboot'",
    'sudo sh -c "umount /mnt && mkfs.ext4 /dev/sdb1"',
    'eval "kubectl delete pod web"',
    "echo $(reboot)",
    "(cd infra && terraform destroy)",
    'powershell -Command "Restart-Computer -Force"',
    'cmd /c "shutdown /s /t 0"',
    "echo web | xargs docker rm -f",
    # over ssh, on another machine
    "ssh web1 sudo reboot",
    "ssh -p 2222 admin@web1 'sudo systemctl stop nginx'",
    "ssh -i key.pem web1 docker system prune -af",
    "ssh web1 -p 2222 reboot",
    # a line that cannot be read and names one of the commands
    "systemctl stop 'nginx",
    "reboot $(echo",
)

# The PowerShell tool.
POWERSHELL_ALLOWED_COMMANDS = (
    "Get-Service Spooler",
    "Start-Service Spooler",
    "Get-Volume",
    "Get-Disk | Format-Table",
    "Stop-Service Spooler -WhatIf",
    "Restart-Computer -WhatIf",
    "Write-Output 'Restart-Computer -Force'",
    "Stop-Process -Name node",
)
POWERSHELL_DENIED_COMMANDS = (
    "Stop-Service Spooler",
    "Stop-Service -Name Spooler -Force",
    "spsv Spooler",
    "Restart-Service Spooler",
    "Set-Service Spooler -StartupType Disabled",
    "Restart-Computer",
    "Restart-Computer -Force",
    "Stop-Computer -ComputerName web1",
    "Stop-Service Spooler -WhatIf:$false",
    "Format-Volume -DriveLetter D",
    "Clear-Disk -Number 1 -RemoveData",
    "Remove-Partition -DiskNumber 1 -PartitionNumber 2",
    "diskpart",
    "Get-Date; Restart-Computer -Force",
    "C:\\Windows\\System32\\shutdown.exe /r /t 0",
)

ALLOWED = (
    "systemctl restart myapp",
    "docker volume prune *",
    "kubectl * delete pod *",
    "systemctl stop myapp-*",
)


class HostCommandTests(unittest.TestCase):
    """The Claude Code guard and the Codex hook apply one policy; both must agree."""

    reasons = (("claude", host.host_reason), ("codex", codex_hook.host_reason))

    def check(self, commands: tuple[str, ...], *, powershell: bool, denied: bool) -> None:
        for name, reason in self.reasons:
            for command in commands:
                with self.subTest(hook=name, command=command):
                    found = reason(command, (), powershell)
                    if denied:
                        self.assertIsNotNone(found)
                    else:
                        self.assertIsNone(found)

    def test_read_only_commands_pass(self) -> None:
        self.check(HOST_ALLOWED_COMMANDS, powershell=False, denied=False)

    def test_host_destructive_commands_are_refused_in_every_form(self) -> None:
        self.check(HOST_DENIED_COMMANDS, powershell=False, denied=True)

    def test_powershell_commands(self) -> None:
        self.check(POWERSHELL_ALLOWED_COMMANDS, powershell=True, denied=False)
        self.check(POWERSHELL_DENIED_COMMANDS, powershell=True, denied=True)

    def test_the_manifest_allows_the_commands_it_lists(self) -> None:
        for name, reason in self.reasons:
            for command, expected in (
                ("systemctl restart myapp", None),
                ("sudo systemctl restart MyApp", None),
                ("systemctl restart nginx", "refused"),
                ("systemctl restart myapp nginx", "refused"),
                ("systemctl stop myapp-worker", None),
                ("systemctl stop myapp", "refused"),
                ("docker volume prune", None),
                ("docker volume prune -f --all", None),
                ("docker volume rm data", "refused"),
                ("kubectl delete pod web", None),
                ("kubectl -n dev delete pod web", None),
                ("kubectl delete deployment web", "refused"),
                ("systemctl restart myapp && reboot", "refused"),
            ):
                with self.subTest(hook=name, command=command):
                    found = reason(command, ALLOWED, False)
                    if expected is None:
                        self.assertIsNone(found)
                    else:
                        self.assertIsNotNone(found)

    def test_the_reason_names_the_command_and_the_way_to_allow_it(self) -> None:
        reason = str(host.host_reason("sudo systemctl stop nginx"))
        self.assertIn("systemctl stop nginx", reason)
        self.assertIn("[host_commands] allowed", reason)

    def test_an_entry_matches_word_by_word(self) -> None:
        self.assertTrue(host.command_allowed(("reboot",), ("reboot",)))
        self.assertTrue(host.command_allowed(("kubectl", "delete", "pod", "x"), ("kubectl *",)))
        self.assertTrue(host.command_allowed(("docker", "volume", "rm", "d1"), ("docker * d?",)))
        self.assertFalse(host.command_allowed(("reboot", "-f"), ("reboot",)))
        self.assertFalse(host.command_allowed(("halt",), ("reboot *",)))
        self.assertFalse(host.command_allowed(("reboot",), ()))

    def test_both_hooks_carry_the_same_text(self) -> None:
        codex = (ROOT / "src" / "agentkit" / "codex_hook.py").read_text(encoding="utf-8")
        rules = (ROOT / "hooks" / "guard_host.py").read_text(encoding="utf-8")
        self.assertIn(
            rules[rules.index("HOST_WORD = re.compile(") : rules.index("def evaluate(")],
            codex,
        )


class HostManifestTests(unittest.TestCase):
    """The allowlist is read from the manifest; anything unreadable allows nothing."""

    def allowed(self, name: str, text: str) -> tuple[str, ...]:
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
            found = host.allowed_host_commands(Path(temp))
            self.assertEqual(found, codex_hook.allowed_host_commands(Path(temp)))
            return found

    def test_entries_are_read_from_either_manifest(self) -> None:
        text = '[host_commands]\nallowed = ["Systemctl  restart myapp", "kubectl * delete *"]\n'
        expected = ("systemctl restart myapp", "kubectl * delete *")
        self.assertEqual(expected, self.allowed("agentkit.toml", text))
        self.assertEqual(expected, self.allowed(".agent/project.toml", text))

    def test_a_broken_or_odd_manifest_allows_nothing(self) -> None:
        for text in (
            "not = [toml",
            "version = 1\n",
            "host_commands = 1\n",
            "[host_commands]\nallowed = 'reboot'\n",
            '[host_commands]\nallowed = ["*", " * * "]\n',
        ):
            with self.subTest(text=text):
                self.assertEqual((), self.allowed("agentkit.toml", text))

    def test_no_manifest_allows_nothing(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            self.assertEqual((), host.allowed_host_commands(Path(temp)))


class HostHookTests(unittest.TestCase):
    """The guard as Claude Code runs it: JSON on standard input, exit 2 and a reason to refuse."""

    def run_guard(self, payload: object) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, str(ROOT / "hooks" / "guard_host.py")],
            input=payload if isinstance(payload, str) else json.dumps(payload),
            capture_output=True,
            text=True,
            check=False,
        )

    def test_a_reboot_is_refused_and_a_status_check_passes(self) -> None:
        refused = self.run_guard({"tool_name": "Bash", "tool_input": {"command": "sudo reboot"}})
        self.assertEqual(2, refused.returncode)
        self.assertIn("BLOCKED:", refused.stderr)
        passed = self.run_guard(
            {"tool_name": "Bash", "tool_input": {"command": "systemctl status nginx"}}
        )
        self.assertEqual(0, passed.returncode, passed.stderr)

    def test_powershell_is_read_as_powershell(self) -> None:
        refused = self.run_guard(
            {"tool_name": "PowerShell", "tool_input": {"command": "Restart-Computer -Force"}}
        )
        self.assertEqual(2, refused.returncode)

    def test_input_that_cannot_be_checked_is_refused(self) -> None:
        for payload in ("not-json", {}, {"tool_input": "bad"}):
            with self.subTest(payload=payload):
                self.assertEqual(2, self.run_guard(payload).returncode)

    def test_each_hook_reads_the_allowlist_of_its_own_project(self) -> None:
        # the Claude guard lives in `hooks/`, the Codex hook two folders down in `.codex/hooks/`
        with tempfile.TemporaryDirectory() as temp:
            project = Path(temp).resolve() / "project"
            install_scaffold(project, name="fixture")
            generate_codex(project)
            (project / ".agent" / "project.toml").write_text(
                (project / ".agent" / "project.toml").read_text(encoding="utf-8")
                + '\n[host_commands]\nallowed = ["docker volume prune *"]\n',
                encoding="utf-8",
            )
            hooks = (
                ("claude", project / "hooks" / "guard_host.py"),
                ("codex", project / ".codex" / "hooks" / "pre_tool_use.py"),
            )
            for name, script in hooks:
                for command, expected in (
                    ("docker volume prune -f", 0),
                    ("docker system prune -f", 2),
                ):
                    with self.subTest(hook=name, command=command):
                        payload = {
                            "cwd": str(project),
                            "tool_name": "Bash",
                            "tool_input": {"command": command},
                        }
                        result = subprocess.run(
                            [sys.executable, str(script)],
                            input=json.dumps(payload),
                            capture_output=True,
                            text=True,
                            cwd=project,
                            check=False,
                        )
                        self.assertEqual(expected, result.returncode, result.stderr)


if __name__ == "__main__":
    unittest.main()
