#!/usr/bin/env python
"""PreToolUse guard: agents do not stop services, power off a machine or wipe shared state.

An agent asked to restart one thing can take a server down with it: a reboot, a stopped service,
a pruned volume or an unmounted disk is felt by everything else on the machine, and a cluster or
cloud resource by everyone who uses it. Such a command is refused unless the manifest allows it.

The command line is read by `command_line.py`, so a rule fires on a command that runs and not on
text that names one: `git commit -m "never reboot"` passes, while `make; sudo reboot`,
`bash -c "systemctl stop nginx"` and `env X=1 kubectl delete pod web` are refused. Heredoc bodies
are data. The command given to `ssh host ...` is read the same way, as it runs on another machine.
Refused:

- services: `systemctl stop`, `disable`, `mask`, `kill`, `restart`, `isolate`, `reboot` and the
  other power states; `service NAME stop` or `restart` (and `rc-service`); PowerShell's
  `Stop-Service`, `Restart-Service`, `Suspend-Service`, `Set-Service` to Disabled or Stopped;
  `sc stop`, `sc delete`, `sc config`, `net stop`;
- power: `reboot`, `shutdown` (but not `shutdown -c` or `/a`, which cancel one), `halt`,
  `poweroff`, `init` or `telinit` to a runlevel, `Restart-Computer`, `Stop-Computer`;
- containers (`docker` and `podman`): `rm -f`, `container rm -f`, `system prune`, `volume rm`,
  `volume prune`, `podman system reset`;
- clusters and infrastructure: `kubectl delete`, `kubectl drain`, `helm uninstall` (and `delete`,
  `del`, `un`), `terraform destroy`, `terraform apply -destroy` (and the same for `tofu`);
- disks: `mkfs*`, `mke2fs`, `mkswap`, `wipefs -a`, `dd of=/dev/...` (or to a target the text does
  not tell), `mount` of a device or `mount -a`, `umount`, `fdisk`, `sfdisk`, `cfdisk`, `gdisk`,
  `sgdisk` and `parted` unless they only list, `diskpart`, `format X:`, `Format-Volume`,
  `Clear-Disk`, `Remove-Partition`.

Read-only use passes: `systemctl status`, `service --status-all`, `docker ps`, `docker rm` of a
stopped container, `kubectl get`, a `--dry-run` delete or uninstall, `terraform plan -destroy`,
`mount` alone, `fdisk -l`, `parted /dev/sda print`, a PowerShell cmdlet given `-WhatIf`.

The manifest lists the commands a project does want an agent to run:

    [host_commands]
    allowed = ["systemctl restart myapp", "docker volume prune *", "kubectl * delete pod *"]

An entry is compared with the command, wrappers such as `sudo` taken off, word by word and
ignoring case: `*` as a word stands for any number of words, and `*` or `?` inside a word for part
of it. `systemctl restart myapp` allows that command only, not `systemctl restart myapp nginx`.
A command line that cannot be read is refused when it names one of these commands.

Not attempted: a script file, aliases, a device written through a redirection (`> /dev/sda`),
`docker compose down -v`, and other remote shells than `ssh`. This is a guard against a mistake,
not a sandbox.

`src/agentkit/codex_hook.py` carries the same rules for Codex; `tests/test_host_guard.py` runs
one command table against both.
"""

from __future__ import annotations

import re
from fnmatch import fnmatchcase
from pathlib import Path
from typing import Any

from command_line import UNKNOWN, CommandParseError, SimpleCommand, simple_commands
from common import deny, input_error, read_hook_input, tool_input, tool_input_error
from guard_credentials import strip_heredoc_bodies
from guard_egress import MANIFEST_NAMES

# A line that cannot be read is refused only when one of these is in it.
HOST_WORD = re.compile(
    r"(?<![\w-])(?:systemctl|service|rc-service|sc|net|reboot|shutdown|halt|poweroff|init|"
    r"telinit|docker|podman|kubectl|helm|terraform|tofu|mkfs[\w.]*|mke2fs|mkswap|wipefs|dd|"
    r"mount|umount|fdisk|sfdisk|cfdisk|gdisk|sgdisk|parted|diskpart|format|ssh|stop-service|"
    r"spsv|restart-service|suspend-service|set-service|restart-computer|stop-computer|"
    r"format-volume|clear-disk|remove-partition)(?![\w-])",
    re.I,
)
HOST_HINT = "if the user wants it run, ask them to add it to [host_commands] allowed"
SERVICE = "stops, restarts or disables a system service"
POWER = "restarts, shuts down or changes the state of the machine"
CONTAINERS = "removes running containers or container data"
CLUSTER = "deletes resources from a cluster"
INFRASTRUCTURE = "destroys managed infrastructure"
DISK = "formats, partitions or overwrites a disk"
MOUNTS = "mounts or unmounts a file system"
# The options before a subcommand that take a value, so a value is not read as the subcommand.
SYSTEMCTL_VALUES = frozenset(
    {"-H", "--host", "-M", "--machine", "-t", "--type", "-p", "--property", "-s", "--signal"}
    | {"--state", "-n", "--lines", "-o", "--output", "--root", "--image", "--job-mode"}
    | {"--kill-whom", "--kill-value", "--what", "--when", "--message", "--reboot-argument"}
)
# What stops or disables a unit; with `--user` only the user's own services, which pass.
SYSTEMCTL_UNIT = frozenset(
    {"stop", "kill", "restart", "try-restart", "reload-or-restart", "try-reload-or-restart"}
    | {"condrestart", "force-reload", "disable", "mask", "clean"}
)
SYSTEMCTL_STATE = frozenset(
    {"isolate", "default", "rescue", "emergency", "reboot", "soft-reboot", "poweroff", "halt"}
    | {"kexec", "exit", "suspend", "hibernate", "hybrid-sleep", "suspend-then-hibernate"}
    | {"switch-root"}
)
SERVICE_REFUSED = frozenset(
    {"stop", "restart", "force-reload", "try-restart", "condrestart", "force-stop", "zap"}
)
SERVICE_COMMANDS = frozenset({"service", "rc-service", "invoke-rc.d"})
POWER_COMMANDS = frozenset({"reboot", "halt", "poweroff", "restart-computer", "stop-computer"})
SHUTDOWN_CANCEL = frozenset({"-c", "/a", "--help", "/?"})
DOCKER_VALUES = frozenset(
    {"-H", "--host", "-c", "--context", "--config", "-l", "--log-level", "--tlscacert"}
    | {"--tlscert", "--tlskey", "--connection", "--url", "--root", "--runroot", "--identity"}
    | {"--storage-driver", "--cgroup-manager", "--module"}
)
KUBECTL_VALUES = frozenset(
    {"-n", "--namespace", "--context", "--cluster", "--kubeconfig", "-s", "--server", "--user"}
    | {"--token", "--as", "--as-group", "--as-uid", "--certificate-authority", "--cache-dir"}
    | {"--client-certificate", "--client-key", "--request-timeout", "--tls-server-name", "-v"}
    | {"--username", "--password", "--profile", "--profile-output"}
)
HELM_VALUES = frozenset(
    {"-n", "--namespace", "--kube-context", "--kubeconfig", "--kube-apiserver", "--kube-token"}
    | {"--kube-as-user", "--kube-as-group", "--kube-ca-file", "--kube-tls-server-name"}
    | {"--registry-config", "--repository-cache", "--repository-config", "--burst-limit", "--qps"}
)
HELM_UNINSTALL = frozenset({"uninstall", "un", "delete", "del"})
SSH_VALUES = frozenset("BbcDEeFIiJLlmOoPpQRSWw")
FORMAT_COMMANDS = frozenset({"mke2fs", "mkswap", "diskpart", "clear-disk", "remove-partition"})
# What each partition tool may be given and still only list; anything else counts as a change.
PARTITION_READ_ONLY = {
    "fdisk": frozenset({"-l", "--list", "-x", "--list-details", "--bytes", "-V", "--version"}),
    "sfdisk": frozenset(
        {"-l", "--list", "-d", "--dump", "-J", "--json", "-s", "--show-size", "-F", "-V"}
        | {"--list-free", "-T", "--list-types", "--verify", "-g", "--show-geometry", "-v"}
    ),
    "cfdisk": frozenset({"-V", "--version"}),
    "gdisk": frozenset({"-l"}),
    "sgdisk": frozenset({"-p", "--print", "-v", "--verify", "-O", "--print-mbr", "-L"}),
    "parted": frozenset({"-l", "--list", "-s", "--script", "-m", "--machine", "-j", "--json"}),
}
PARTED_READ_ONLY = frozenset({"print", "p", "unit", "s", "b", "kb", "mb", "gb", "tb", "%"})
MOUNT_ACTS = frozenset({"-a", "--all", "-B", "--bind", "-R", "--rbind", "-M", "--move"})
MOUNT_VALUES = frozenset(
    {"-t", "--types", "-o", "--options", "-O", "--test-opts", "-T", "--fstab", "-N"}
    | {"--namespace", "-L", "--label", "-U", "--uuid", "--source", "--target"}
)
SAFE_DEVICES = frozenset({"/dev/null", "/dev/stdout", "/dev/stderr"})
# A device: `/dev/sda`, and on Windows `\\.\PhysicalDrive0` (`//./` in Git Bash, `\.\` when
# double quotes in a POSIX shell took one backslash).
DEVICE_PREFIXES = ("/dev/", "//./", "\\\\.\\", "\\.")
WINDOWS_SERVICE = frozenset({"stop-service", "spsv", "restart-service", "suspend-service"})
DRIVE = re.compile(r"^[A-Za-z]:[\\/]?$")


def _subcommand(args: tuple[str, ...], values: frozenset[str]) -> tuple[str, tuple[str, ...]]:
    """The first word after a command's leading options, in lower case, and the words after it."""
    index = 0
    while index < len(args) and args[index].startswith("-") and args[index] != "--":
        index += 2 if args[index] in values else 1
    if index < len(args) and args[index] == "--":
        index += 1
    if index >= len(args):
        return "", ()
    return args[index].lower(), args[index + 1 :]


def _forced(args: tuple[str, ...]) -> bool:
    return any(
        arg == "--force" or (arg.startswith("-") and not arg.startswith("--") and "f" in arg)
        for arg in args
    )


def _dry_run(args: tuple[str, ...]) -> bool:
    return any(
        arg == "--dry-run" or (arg.startswith("--dry-run=") and arg[10:].lower() != "none")
        for arg in args
    )


def _what_if(args: tuple[str, ...]) -> bool:
    """Whether a PowerShell cmdlet is told only to say what it would do."""
    for arg in args:
        name, _, value = arg.lower().partition(":")
        if len(name) >= 3 and "-whatif".startswith(name) and value != "$false":
            return True
    return False


def _operands(args: tuple[str, ...], values: frozenset[str]) -> tuple[list[str], list[str]]:
    """A command's options and its other words, skipping the value of an option that takes one."""
    options: list[str] = []
    operands: list[str] = []
    index = 0
    while index < len(args):
        arg = args[index]
        index += 1
        if arg.startswith("-") and len(arg) > 1:
            options.append(arg.split("=", 1)[0])
            if arg in values:
                index += 1
        else:
            operands.append(arg)
    return options, operands


def _docker(args: tuple[str, ...]) -> str | None:
    sub, rest = _subcommand(args, DOCKER_VALUES)
    action = rest[0].lower() if rest else ""
    if sub == "container" and action in ("rm", "remove"):
        sub, rest = "rm", rest[1:]
    if (sub == "rm" and _forced(rest)) or (sub == "system" and action in ("prune", "reset")):
        return CONTAINERS
    if sub == "volume" and action in ("rm", "remove", "prune"):
        return CONTAINERS
    return None


def _partition(name: str, args: tuple[str, ...]) -> str | None:
    options, operands = _operands(args, frozenset())
    read_only = PARTITION_READ_ONLY[name]
    lists = name != "parted" or any(option in ("-l", "--list") for option in options)
    if options and lists and all(option in read_only or option == "--help" for option in options):
        return None
    if name == "parted" and len(operands) > 1:
        words = {word.lower() for word in operands[1:]}
        if words <= PARTED_READ_ONLY and words & {"print", "p"}:
            return None
    return DISK


def _dd(args: tuple[str, ...]) -> str | None:
    for arg in args:
        if not arg.lower().startswith("of="):
            continue
        target = arg[3:]
        if "$" in target or UNKNOWN in target or "`" in target:
            return DISK
        device = target.startswith(DEVICE_PREFIXES) and not target.startswith("/dev/fd/")
        if device and target not in SAFE_DEVICES:
            return DISK
    return None


def _mount(args: tuple[str, ...]) -> str | None:
    options, operands = _operands(args, MOUNT_VALUES)
    acts = any(option in MOUNT_ACTS or option in ("--source", "--target") for option in options)
    clustered = any(not o.startswith("--") and "a" in o for o in options if o not in MOUNT_VALUES)
    return MOUNTS if operands or acts or clustered else None


def _windows(name: str, args: tuple[str, ...]) -> str | None:
    """PowerShell cmdlets and the service tools of cmd.exe."""
    if name in WINDOWS_SERVICE and not _what_if(args):
        return SERVICE
    stops = any(arg.lower().rsplit(":", 1)[-1] in ("disabled", "stopped") for arg in args)
    if name == "set-service" and stops and not _what_if(args):
        return SERVICE
    if name == "sc":
        words = [arg.lower() for arg in args if not arg.startswith("\\")]
        if words and words[0] in ("stop", "delete", "config", "pause"):
            return SERVICE
    if name == "net" and args and args[0].lower() in ("stop", "pause"):
        return SERVICE
    if name == "format-volume" and not _what_if(args):
        return DISK
    if name == "format" and any(DRIVE.match(arg) for arg in args):
        return DISK
    return None


def destruction(item: SimpleCommand) -> str | None:
    """What a command does to the machine or shared infrastructure, or None when it is harmless."""
    name, args = item.name, item.args
    if name in POWER_COMMANDS:
        return None if name.endswith("-computer") and _what_if(args) else POWER
    if name == "shutdown":
        return None if any(arg.lower() in SHUTDOWN_CANCEL for arg in args) else POWER
    if name in ("init", "telinit"):
        return POWER if any(re.fullmatch(r"[0-6sS]", arg) for arg in args) else None
    if name == "systemctl":
        sub, _ = _subcommand(args, SYSTEMCTL_VALUES)
        if sub in SYSTEMCTL_STATE:
            return POWER
        return SERVICE if sub in SYSTEMCTL_UNIT and "--user" not in args else None
    if name in SERVICE_COMMANDS:
        _, operands = _operands(args, frozenset())
        return SERVICE if len(operands) > 1 and operands[1].lower() in SERVICE_REFUSED else None
    if name in ("docker", "podman"):
        return _docker(args)
    if name == "kubectl":
        sub, _ = _subcommand(args, KUBECTL_VALUES)
        return CLUSTER if sub in ("delete", "drain") and not _dry_run(args) else None
    if name == "helm":
        sub, _ = _subcommand(args, HELM_VALUES)
        return CLUSTER if sub in HELM_UNINSTALL and not _dry_run(args) else None
    if name in ("terraform", "tofu"):
        sub, rest = _subcommand(args, frozenset())
        destroys = sub == "apply" and any(arg in ("-destroy", "--destroy") for arg in rest)
        return INFRASTRUCTURE if sub == "destroy" or destroys else None
    if name.startswith("mkfs") or name in FORMAT_COMMANDS:
        return DISK
    if name == "wipefs":
        options, _ = _operands(args, frozenset({"-o", "--offset", "-t", "--types", "-b"}))
        if any(option in ("-n", "--no-act") for option in options):
            return None
        writes = any(o in ("--all", "--offset") or (o[1:2] != "-" and "a" in o) for o in options)
        return DISK if writes or "-o" in options else None
    if name == "dd":
        return _dd(args)
    if name == "mount":
        return _mount(args)
    if name in ("umount", "umount2"):
        return MOUNTS
    if name in PARTITION_READ_ONLY:
        return _partition(name, args)
    return _windows(name, args)


def _matches(pattern: list[str], words: list[str]) -> bool:
    if not pattern:
        return not words
    if pattern[0] == "*":
        return any(_matches(pattern[1:], words[start:]) for start in range(len(words) + 1))
    return bool(words) and fnmatchcase(words[0], pattern[0]) and _matches(pattern[1:], words[1:])


def command_allowed(words: tuple[str, ...], allowed: tuple[str, ...]) -> bool:
    """Whether an entry of `[host_commands] allowed` matches a command's words."""
    lowered = [word.lower() for word in words]
    return any(_matches(entry.lower().split(), lowered) for entry in allowed)


def allowed_host_commands(root: Path) -> tuple[str, ...]:
    """The commands `[host_commands] allowed` lists in the manifest; none if it is unreadable."""
    try:
        import tomllib  # Python 3.11; an older interpreter allows nothing
    except ImportError:
        return ()
    for name in MANIFEST_NAMES:
        path = root / name
        if not path.is_file():
            continue
        try:
            raw = tomllib.loads(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, tomllib.TOMLDecodeError):
            return ()
        table = raw.get("host_commands")
        entries = table.get("allowed") if isinstance(table, dict) else None
        if not isinstance(entries, list):
            return ()
        # An entry of `*` alone would allow every command; `agentkit validate` rejects it too.
        return tuple(
            " ".join(entry.lower().split())
            for entry in entries
            if isinstance(entry, str) and entry.strip() and set(entry.split()) != {"*"}
        )
    return ()


def _skip_ssh_options(args: tuple[str, ...], index: int) -> int:
    while index < len(args) and args[index].startswith("-") and args[index] != "--":
        arg = args[index]
        index += 1
        for position in range(1, len(arg)):
            if arg[position] in SSH_VALUES:
                if position == len(arg) - 1:
                    index += 1  # the value is the next word
                break
    return index


def _remote_command(args: tuple[str, ...]) -> str:
    """The command `ssh` runs on the other machine, as one line; empty when it opens a shell."""
    index = _skip_ssh_options(args, 0)
    if index < len(args) and args[index] == "--":
        index += 1
    # OpenSSH reads options after the host as well: `ssh host -p 22 reboot`.
    index = _skip_ssh_options(args, index + 1)
    return " ".join(args[index:])


def host_reason(
    command: str, allowed: tuple[str, ...] = (), powershell: bool = False
) -> str | None:
    """Why the host rules refuse a command line, or None when they do not."""
    try:
        commands = simple_commands(strip_heredoc_bodies(command), powershell=powershell)
    except CommandParseError as exc:
        if HOST_WORD.search(command):
            return f"the command line cannot be read ({exc}), so what it runs cannot be checked"
        return None
    for item in commands:
        if item.name == "ssh":
            remote = _remote_command(item.args)
            reason = host_reason(remote, allowed) if remote else None
            if reason:
                return f"on another machine over ssh: {reason}"
            continue
        effect = destruction(item)
        if effect is None or command_allowed((item.name, *item.args), allowed):
            continue
        shown = " ".join((item.name, *item.args))
        if len(shown) > 80:
            shown = shown[:77] + "..."
        return f"{shown} {effect}, which can break the machine or what others rely on; {HOST_HINT}"
    return None


def evaluate(data: dict[str, Any]) -> str | None:
    malformed = input_error(data)
    if malformed:
        return malformed
    malformed_tool = tool_input_error(data)
    if malformed_tool:
        return malformed_tool
    command = str(tool_input(data).get("command") or "")
    if not command:
        return None
    project = Path(__file__).resolve().parents[1]
    powershell = str(data.get("tool_name") or "").lower() == "powershell"
    return host_reason(command, allowed_host_commands(project), powershell)


def main() -> int:
    reason = evaluate(read_hook_input())
    return deny(reason) if reason else 0


if __name__ == "__main__":
    raise SystemExit(main())
