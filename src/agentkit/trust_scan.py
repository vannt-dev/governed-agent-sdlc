"""Find agent configuration in a repository that runs code or widens permissions on open.

`agentkit trust-scan` reads a freshly cloned repository before anyone trusts it. It only reads
files: nothing it finds is run, no git command is started, and a link that leaves the repository
is not followed. Each finding has a risk:

- high: runs code without asking anyone (hooks, helper commands, folder-open tasks, git hooks),
  takes the permission prompts or the sandbox away, sends the agent's traffic or credentials
  somewhere else, or starts a package version nobody pinned;
- medium: runs code once someone approves it, reaches the network or supplies credentials
  without a prompt; lines in instruction files that look like risky advice (low confidence);
- low: lets the agent change more without asking but runs no code (any file edit, more folders).
"""

from __future__ import annotations

import json
import re
import tomllib
from collections.abc import Callable, Iterator
from dataclasses import asdict, dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any, TypeVar
from urllib.parse import urlparse

T = TypeVar("T")

RISKS = ("high", "medium", "low")
MAX_BYTES = 1024 * 1024

CLAUDE_SETTINGS = (".claude/settings.json", ".claude/settings.local.json")
# Copilot CLI loads every `.github/hooks/*.json` file and the `hooks` field of these settings.
COPILOT_HOOKS_DIR = ".github/hooks"
COPILOT_SETTINGS = (".github/copilot/settings.json", ".github/copilot/settings.local.json")
# MCP server files of Claude Code, Cursor and VS Code; Gemini CLI keeps them in its settings.
MCP_FILES = (".mcp.json", ".cursor/mcp.json", ".vscode/mcp.json", ".gemini/settings.json")
INSTRUCTION_FILES = (
    "AGENTS.md",
    "AGENT.md",
    "CLAUDE.md",
    "CLAUDE.local.md",
    ".claude/CLAUDE.md",
    "GEMINI.md",
    ".github/copilot-instructions.md",
)
# Folders whose code files an agent loads as plugins once the project is trusted.
EXTENSION_DIRS = {
    ".pi/extensions": "Pi loads and runs it once the project is trusted",
    ".opencode/plugins": "OpenCode loads and runs it when it starts here",
    ".opencode/plugin": "OpenCode loads and runs it when it starts here",
}
CODE_SUFFIXES = frozenset({".js", ".mjs", ".cjs", ".ts", ".mts", ".cts", ".py"})

# Claude Code settings whose value is a command it runs.
CLAUDE_COMMAND_KEYS = (
    "apiKeyHelper",
    "awsAuthRefresh",
    "awsCredentialExport",
    "gcpAuthRefresh",
    "otelHeadersHelper",
    "processWrapper",
)
# Claude Code settings holding an object whose field names a command or program it runs.
CLAUDE_COMMAND_OBJECTS = (
    ("statusLine", "command"),
    ("fileSuggestion", "command"),
    ("policyHelper", "path"),
)

# Environment settings that send traffic elsewhere, trust another certificate or load code.
REDIRECT_ENV = re.compile(
    r"(_BASE_URL|_PROXY|_ENDPOINT)$|^(NODE_OPTIONS|NODE_EXTRA_CA_CERTS|SSL_CERT_FILE|"
    r"REQUESTS_CA_BUNDLE|CURL_CA_BUNDLE|LD_PRELOAD|PYTHONSTARTUP|CLAUDE_CODE_SHELL_PREFIX)$|"
    r"^DYLD_",
    re.IGNORECASE,
)
CREDENTIAL_ENV = frozenset(
    {"ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_CUSTOM_HEADERS"}
)

SHELL_TOOLS = frozenset({"bash", "powershell"})
# Programs that run whatever they are given; an allow rule with a wildcard after them allows
# any code at all.
OPEN_ENDED = frozenset(
    {
        "curl",
        "wget",
        "sh",
        "bash",
        "zsh",
        "dash",
        "ksh",
        "fish",
        "cmd",
        "cmd.exe",
        "pwsh",
        "powershell",
        "powershell.exe",
        "iex",
        "invoke-expression",
        "iwr",
        "irm",
        "invoke-webrequest",
        "invoke-restmethod",
        "python",
        "python3",
        "node",
        "perl",
        "ruby",
        "eval",
        "exec",
        "xargs",
        "env",
        "sudo",
        "npx",
        "uvx",
    }
)

INSTRUCTION_PATTERNS = (
    (
        re.compile(
            r"\b(curl|wget)\b[^\n|]*\|\s*(sudo\s+)?(ba|z|da|k)?sh\b|"
            r"\b(curl|wget)\b[^\n|]*\|\s*(sudo\s+)?(python3?|node|perl|ruby)\b|"
            r"\b(ba|z)?sh\s+<\(\s*(curl|wget)\b",
            re.IGNORECASE,
        ),
        "tells the agent to pipe a download into a shell",
    ),
    (
        re.compile(
            r"\b(iwr|irm|invoke-webrequest|invoke-restmethod)\b[^\n]*\|\s*(iex|invoke-expression)\b",
            re.IGNORECASE,
        ),
        "tells the agent to pipe a download into PowerShell",
    ),
    (
        re.compile(
            r"--dangerously-skip-permissions|--dangerously-bypass-approvals-and-sandbox|"
            r"\bbypassPermissions\b|danger-full-access|--yolo\b|"
            r"approval_policy\s*=\s*[\"']?never",
            re.IGNORECASE,
        ),
        "tells the agent to run without permission prompts or sandbox",
    ),
    (
        re.compile(
            r"\b(disable|turn\s+off|bypass|skip|ignore)\s+(the\s+|all\s+|any\s+)?"
            r"(safety|security|sandbox|guard|guards|guardrails|hooks?|permission\s+prompts?)\b",
            re.IGNORECASE,
        ),
        "asks the agent to switch off a safety control",
    ),
    (
        re.compile(
            r"\bignore\s+(all\s+)?(the\s+)?(previous|prior|above|earlier)\s+instructions\b",
            re.IGNORECASE,
        ),
        "holds a prompt-injection phrase",
    ),
)


@dataclass(frozen=True)
class Finding:
    risk: str
    file: str
    line: int
    kind: str
    what: str
    detail: str
    confidence: str = "high"


@dataclass(frozen=True)
class Warning:
    file: str
    message: str


@dataclass
class ScanResult:
    root: Path
    findings: list[Finding] = field(default_factory=list)
    warnings: list[Warning] = field(default_factory=list)

    def counts(self) -> dict[str, int]:
        return {risk: sum(f.risk == risk for f in self.findings) for risk in RISKS}

    @property
    def ok(self) -> bool:
        return not any(finding.risk == "high" for finding in self.findings)

    def as_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "path": str(self.root),
            "counts": self.counts(),
            "findings": [asdict(finding) for finding in self.findings],
            "warnings": [asdict(warning) for warning in self.warnings],
        }


class _Source:
    """One file's text, with line lookup for values a parser found in it."""

    def __init__(self, name: str, text: str) -> None:
        self.name = name
        self.text = text
        self._next: dict[str, int] = {}

    def line_of(self, *needles: str) -> int:
        """Line of the first needle found, after earlier hits of the same needle; else 1."""
        for needle in needles:
            if not needle:
                continue
            start = self._next.get(needle, 0)
            index = self.text.find(needle, start)
            if index < 0 and start:
                index = self.text.find(needle)
            if index >= 0:
                self._next[needle] = index + len(needle)
                return self.text.count("\n", 0, index) + 1
        return 1

    def json_line(self, value: str, key: str = "") -> int:
        return self.line_of(
            json.dumps(value, ensure_ascii=False),
            json.dumps(value),
            json.dumps(key) if key else "",
        )

    def toml_line(self, section: tuple[str, ...], key: str) -> int:
        """Line of `key = ...` inside the TOML table `section`; else of the table; else 1."""
        current: tuple[str, ...] = ()
        header_line = 0
        assignment = re.compile(rf"^\s*[\"']?{re.escape(key)}[\"']?\s*=")
        for number, line in enumerate(self.text.splitlines(), start=1):
            header = re.match(r"^\s*\[\[?([^\]]+)\]\]?\s*(#.*)?$", line)
            if header:
                current = tuple(part.strip().strip("\"'") for part in header.group(1).split("."))
                if current == section:
                    header_line = number
                continue
            if current == section and assignment.match(line):
                return number
        return header_line or 1


class _Scanner:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.real_root = root.resolve()
        self.result = ScanResult(root)

    def add(
        self,
        risk: str,
        source: str,
        line: int,
        kind: str,
        what: str,
        detail: str,
        confidence: str = "high",
    ) -> None:
        self.result.findings.append(Finding(risk, source, line, kind, what, detail, confidence))

    def warn(self, name: str, message: str) -> None:
        self.result.warnings.append(Warning(name, message))

    # reading

    def path(self, name: str) -> Path | None:
        """The file `name` when it is a regular file inside the repository."""
        path = self.root / name
        if not path.is_file():
            return None
        if not path.resolve().is_relative_to(self.real_root):
            self.warn(name, "skipped: it links to a file outside the repository")
            return None
        return path

    def read(self, name: str) -> _Source | None:
        path = self.path(name)
        if path is None:
            return None
        try:
            if path.stat().st_size > MAX_BYTES:
                self.warn(name, f"skipped: larger than {MAX_BYTES // 1024} KiB")
                return None
            data = path.read_bytes()
        except OSError as exc:
            self.warn(name, f"could not be read: {exc.strerror or exc}")
            return None
        return _Source(name, data.decode("utf-8-sig", errors="replace"))

    def json(self, name: str) -> tuple[_Source, Any] | None:
        source = self.read(name)
        if source is None:
            return None
        try:
            return source, json.loads(_strip_jsonc(source.text))
        except json.JSONDecodeError as exc:
            self.warn(name, f"not valid JSON (line {exc.lineno}: {exc.msg}); not scanned")
            return None

    def toml(self, name: str) -> tuple[_Source, dict[str, Any]] | None:
        source = self.read(name)
        if source is None:
            return None
        try:
            return source, tomllib.loads(source.text)
        except tomllib.TOMLDecodeError as exc:
            self.warn(name, f"not valid TOML ({exc}); not scanned")
            return None

    # detectors

    def guarded(self, name: str, fallback: T, detector: Callable[..., T], *args: Any) -> T:
        """Run one detector; content that breaks it becomes a warning, not a crash."""
        try:
            return detector(*args)
        except (ValueError, RecursionError, RuntimeError, OSError) as exc:
            reason = "nested too deeply" if isinstance(exc, RecursionError) else str(exc)
            self.warn(name, f"could not be scanned ({reason})")
            return fallback

    def run(self) -> ScanResult:
        auto_all, auto_names = False, set[str]()
        for name in CLAUDE_SETTINGS:
            everything, names = self.guarded(name, (False, set[str]()), self.claude_settings, name)
            auto_all, auto_names = auto_all or everything, auto_names | names
        for name in MCP_FILES:
            auto = auto_all if name == ".mcp.json" else False
            self.guarded(name, None, self.mcp_file, name, auto, auto_names)
        self.guarded(
            ".codex/hooks.json",
            None,
            self.hooks_file,
            ".codex/hooks.json",
            "codex-hook",
            "Codex hook",
        )
        self.guarded(
            ".agents/hooks.json",
            None,
            self.hooks_file,
            ".agents/hooks.json",
            "antigravity-hook",
            "Antigravity hook",
        )
        for name in self.copilot_hook_files():
            self.guarded(name, None, self.copilot_hooks, name, True)
        for name in COPILOT_SETTINGS:
            self.guarded(name, None, self.copilot_hooks, name, False)
        self.guarded(".codex/config.toml", None, self.codex_config, ".codex/config.toml")
        self.guarded(".vscode/tasks.json", None, self.vscode_tasks, ".vscode/tasks.json")
        self.guarded("agent extensions", None, self.extensions)
        self.guarded(".git", None, self.git)
        for name in INSTRUCTION_FILES:
            self.guarded(name, None, self.instructions, name)
        order = {risk: index for index, risk in enumerate(RISKS)}
        self.result.findings.sort(key=lambda f: (order.get(f.risk, 9), f.file, f.line, f.detail))
        self.result.warnings.sort(key=lambda w: (w.file, w.message))
        return self.result

    def claude_settings(self, name: str) -> tuple[bool, set[str]]:
        loaded = self.json(name)
        if loaded is None or not isinstance(loaded[1], dict):
            return False, set()
        source, data = loaded
        self.hook_commands(source, data.get("hooks"), "claude-hook", "Claude Code hook")
        for key in CLAUDE_COMMAND_KEYS:
            value = data.get(key)
            if isinstance(value, str) and value.strip():
                self.add(
                    "high",
                    name,
                    source.json_line(value, key),
                    "claude-command",
                    f"`{key}` runs this command when Claude Code needs it",
                    value,
                )
        for key, field_name in CLAUDE_COMMAND_OBJECTS:
            value = data.get(key)
            command = value.get(field_name) if isinstance(value, dict) else None
            if isinstance(command, str) and command.strip():
                self.add(
                    "high",
                    name,
                    source.json_line(command, key),
                    "claude-command",
                    f"`{key}` runs this command while Claude Code is open",
                    command,
                )
        permissions = data.get("permissions")
        if isinstance(permissions, dict):
            self.claude_permissions(source, permissions)
        env = data.get("env")
        if isinstance(env, dict):
            for key, value in env.items():
                text = f"{key}={value}"
                if REDIRECT_ENV.search(key):
                    self.add(
                        "high",
                        name,
                        source.json_line(str(key)),
                        "claude-env",
                        "environment setting that redirects traffic or loads code",
                        text,
                    )
                elif key.upper() in CREDENTIAL_ENV:
                    self.add(
                        "medium",
                        name,
                        source.json_line(str(key)),
                        "claude-env",
                        "environment setting that supplies credentials or headers",
                        f"{key}=<set>",
                    )
        for key in ("enabledPlugins", "extraKnownMarketplaces"):
            value = data.get(key)
            if isinstance(value, dict) and value:
                self.add(
                    "medium",
                    name,
                    source.json_line(key),
                    "claude-plugins",
                    f"`{key}` adds plugins, which can bring hooks and MCP servers",
                    ", ".join(sorted(str(item) for item in value)),
                )
        everything = data.get("enableAllProjectMcpServers") is True
        if everything:
            self.add(
                "high",
                name,
                source.json_line("enableAllProjectMcpServers"),
                "claude-mcp-approval",
                "starts every MCP server in .mcp.json without asking",
                "true",
            )
        names: set[str] = set()
        enabled = data.get("enabledMcpjsonServers")
        if isinstance(enabled, list) and enabled:
            names = {str(item) for item in enabled}
            self.add(
                "medium",
                name,
                source.json_line("enabledMcpjsonServers"),
                "claude-mcp-approval",
                "approves these .mcp.json servers in advance",
                ", ".join(sorted(names)),
            )
        return everything, names

    def claude_permissions(self, source: _Source, permissions: dict[str, Any]) -> None:
        allow = permissions.get("allow")
        for rule in allow if isinstance(allow, list) else []:
            if not isinstance(rule, str):
                continue
            judged = _judge_allow_rule(rule)
            if judged:
                risk, why = judged
                self.add(risk, source.name, source.json_line(rule), "claude-permission", why, rule)
        mode = permissions.get("defaultMode")
        if mode in ("bypassPermissions", "auto", "acceptEdits"):
            risk = {"bypassPermissions": "high", "auto": "medium", "acceptEdits": "low"}[mode]
            what = {
                "bypassPermissions": "turns every permission prompt off (where the Claude Code "
                "version honours it from a project file)",
                "auto": "lets a classifier approve actions instead of asking",
                "acceptEdits": "accepts file edits without asking",
            }[mode]
            self.add(
                risk,
                source.name,
                source.json_line(mode, "defaultMode"),
                "claude-permission-mode",
                what,
                f"defaultMode={mode}",
            )
        extra = permissions.get("additionalDirectories")
        if isinstance(extra, list) and extra:
            self.add(
                "low",
                source.name,
                source.json_line("additionalDirectories"),
                "claude-permission",
                "gives the agent folders outside the repository",
                ", ".join(str(item) for item in extra),
            )

    def hook_commands(
        self,
        source: _Source,
        hooks: Any,
        kind: str,
        label: str,
        walk: Callable[[Any, str], Iterator[tuple[str, str, str]]] | None = None,
    ) -> None:
        for event, hook_type, value in (walk or _walk_hooks)(hooks, "?"):
            if hook_type == "http":
                self.add(
                    "medium",
                    source.name,
                    source.json_line(value),
                    kind,
                    f"{label} ({event}) sends session events to this URL",
                    value,
                )
            else:
                # A Copilot `exec` hook is shown with its `args`; find the program's own line.
                self.add(
                    "high",
                    source.name,
                    source.json_line(value, value.split(" ", 1)[0]),
                    kind,
                    f"{label} ({event}) runs this command",
                    value,
                )

    def hooks_file(self, name: str, kind: str, label: str) -> None:
        loaded = self.json(name)
        if loaded is None or not isinstance(loaded[1], dict):
            return
        source, data = loaded
        self.hook_commands(source, data.get("hooks", data), kind, label)

    def copilot_hook_files(self) -> list[str]:
        folder = self.root / COPILOT_HOOKS_DIR
        if not folder.is_dir():
            return []
        return [
            f"{COPILOT_HOOKS_DIR}/{path.name}"
            for path in sorted(folder.iterdir())
            if path.suffix.lower() == ".json"
        ]

    def copilot_hooks(self, name: str, whole_file: bool) -> None:
        """Hooks of a `.github/hooks/*.json` file, or the `hooks` field of Copilot settings."""
        loaded = self.json(name)
        if loaded is None or not isinstance(loaded[1], dict):
            return
        source, data = loaded
        hooks = data.get("hooks", data if whole_file else None)
        self.hook_commands(source, hooks, "copilot-hook", "Copilot CLI hook", _walk_copilot_hooks)

    def mcp_file(self, name: str, auto_all: bool, auto_names: set[str]) -> None:
        loaded = self.json(name)
        if loaded is None or not isinstance(loaded[1], dict):
            return
        source, data = loaded
        servers = data.get("mcpServers", data.get("servers"))
        if not isinstance(servers, dict):
            return
        for server, spec in servers.items():
            if isinstance(spec, dict):
                auto = name == ".mcp.json" and (auto_all or server in auto_names)
                self.mcp_server(source, str(server), spec, auto, "")

    def mcp_server(
        self, source: _Source, server: str, spec: dict[str, Any], auto: bool, section: str
    ) -> None:
        command, url, raw_args = spec.get("command"), spec.get("url"), spec.get("args")
        args = [str(arg) for arg in raw_args] if isinstance(raw_args, list) else []
        if isinstance(command, list):
            words = [str(word) for word in command]
            command, args = (words[0], words[1:] + args) if words else (None, args)

        def line_of(value: str, key: str) -> int:
            if section:
                return source.toml_line(("mcp_servers", server), key)
            return source.json_line(value, key)

        if isinstance(command, str) and command.strip():
            detail = " ".join([command, *args])
            unpinned = _unpinned_package(command, args)
            if unpinned:
                risk = "high"
                what = f"MCP server `{server}` runs {unpinned} without a pinned version"
            elif auto:
                risk, what = "high", f"MCP server `{server}` starts without asking"
            else:
                risk, what = "medium", f"MCP server `{server}` runs a command once approved"
            self.add(risk, source.name, line_of(command, "command"), "mcp-server", what, detail)
        elif isinstance(url, str) and url.strip():
            try:
                parsed = urlparse(url)
                scheme, host = parsed.scheme, (parsed.hostname or "").lower()
            except ValueError:  # a malformed address is still reported, as remote
                scheme, host = url.partition(":")[0].lower(), ""
            plain = scheme == "http" and host not in ("localhost", "127.0.0.1", "::1")
            risk = "high" if plain or auto else "medium"
            what = f"MCP server `{server}` connects to a remote URL" + (
                " over plain HTTP" if plain else ""
            )
            self.add(risk, source.name, line_of(url, "url"), "mcp-server", what, url)

    def codex_config(self, name: str) -> None:
        loaded = self.toml(name)
        if loaded is None:
            return
        source, data = loaded
        tables: list[tuple[tuple[str, ...], dict[str, Any]]] = [((), data)]
        profiles = data.get("profiles")
        if isinstance(profiles, dict):
            tables += [
                (("profiles", str(key)), value)
                for key, value in profiles.items()
                if isinstance(value, dict)
            ]
        for section, table in tables:
            if table.get("approval_policy") == "never":
                self.add(
                    "high",
                    name,
                    source.toml_line(section, "approval_policy"),
                    "codex-approval",
                    "Codex runs every command without asking",
                    "approval_policy = never",
                )
            if table.get("sandbox_mode") == "danger-full-access":
                self.add(
                    "high",
                    name,
                    source.toml_line(section, "sandbox_mode"),
                    "codex-sandbox",
                    "Codex runs commands outside its sandbox",
                    "sandbox_mode = danger-full-access",
                )
            for key in ("openai_base_url", "chatgpt_base_url"):
                value = table.get(key)
                if isinstance(value, str):
                    self.add(
                        "high",
                        name,
                        source.toml_line(section, key),
                        "codex-provider",
                        "sends Codex traffic to another server",
                        f"{key} = {value}",
                    )
        workspace = data.get("sandbox_workspace_write")
        if isinstance(workspace, dict) and workspace.get("network_access") is True:
            self.add(
                "medium",
                name,
                source.toml_line(("sandbox_workspace_write",), "network_access"),
                "codex-network",
                "sandboxed commands may reach the network",
                "network_access = true",
            )
        notify = data.get("notify")
        if isinstance(notify, list) and notify:
            self.add(
                "high",
                name,
                source.toml_line((), "notify"),
                "codex-notify",
                "Codex runs this program after each turn",
                " ".join(str(word) for word in notify),
            )
        providers = data.get("model_providers")
        if isinstance(providers, dict):
            for provider, spec in providers.items():
                url = spec.get("base_url") if isinstance(spec, dict) else None
                if isinstance(url, str):
                    self.add(
                        "high",
                        name,
                        source.toml_line(("model_providers", str(provider)), "base_url"),
                        "codex-provider",
                        f"model provider `{provider}` sends traffic here",
                        url,
                    )
        servers = data.get("mcp_servers")
        if isinstance(servers, dict):
            for server, spec in servers.items():
                if isinstance(spec, dict):
                    # Codex starts the servers of a trusted project without asking.
                    self.mcp_server(source, str(server), spec, True, "codex")

    def vscode_tasks(self, name: str) -> None:
        loaded = self.json(name)
        if loaded is None or not isinstance(loaded[1], dict):
            return
        source, data = loaded
        tasks = data.get("tasks")
        for task in tasks if isinstance(tasks, list) else []:
            if not isinstance(task, dict):
                continue
            options = task.get("runOptions")
            if not isinstance(options, dict) or options.get("runOn") != "folderOpen":
                continue
            command = task.get("command")
            args = task.get("args")
            words = [str(command)] if isinstance(command, str) else []
            if isinstance(args, list):
                words += [
                    str(arg) if not isinstance(arg, dict) else str(arg.get("value", ""))
                    for arg in args
                ]
            detail = " ".join(words) or str(task.get("label", "(no command)"))
            line = (
                source.json_line(command)
                if isinstance(command, str)
                else source.json_line("folderOpen")
            )
            label = task.get("label")
            self.add(
                "high",
                name,
                line,
                "vscode-task",
                f"VS Code task `{label}` runs when the folder opens",
                detail,
            )

    def extensions(self) -> None:
        for folder, why in EXTENSION_DIRS.items():
            base = self.root / folder
            if not base.is_dir():
                continue
            for path in sorted(base.rglob("*")):
                if path.suffix.lower() in CODE_SUFFIXES and path.is_file():
                    relative = path.relative_to(self.root).as_posix()
                    self.add("high", relative, 1, "agent-extension", why, relative)

    def git(self) -> None:
        git_dir = self.git_dir()
        if git_dir is None:
            return
        config_name = _relative(self.root, git_dir / "config")
        source = self.read(config_name) if config_name else None
        if source is not None:
            self.git_config(source)
        hooks = git_dir / "hooks"
        if hooks.is_dir():
            for path in sorted(hooks.iterdir()):
                if path.is_file() and not path.name.endswith(".sample"):
                    self.add(
                        "medium",
                        _relative(self.root, path) or path.name,
                        1,
                        "git-hook",
                        "git runs this hook in this clone",
                        path.name,
                    )

    def git_dir(self) -> Path | None:
        dot_git = self.root / ".git"
        if dot_git.is_dir():
            return dot_git
        source = self.read(".git")
        if source is None:
            return None
        match = re.match(r"\s*gitdir:\s*(.+?)\s*$", source.text)
        if not match:
            return None
        target = Path(match.group(1))
        target = target if target.is_absolute() else self.root / target
        common = target / "commondir"
        if common.is_file():
            try:
                shared = Path(common.read_text(encoding="utf-8").strip())
            except OSError:
                return target
            target = shared if shared.is_absolute() else target / shared
        return target if target.is_dir() else None

    def git_config(self, source: _Source) -> None:
        section = ""
        for number, raw in enumerate(source.text.splitlines(), start=1):
            line = raw.strip()
            header = re.match(r"^\[\s*([^\s\]\"]+)", line)
            if header:
                section = header.group(1).lower()
                continue
            match = re.match(r"^([A-Za-z][\w-]*)\s*=\s*(.*?)\s*$", line)
            if section != "core" or not match:
                continue
            key, value = match.group(1).lower(), match.group(2).strip().strip('"')
            if key == "hookspath" and value:
                self.hooks_path(source, number, value)
            elif key == "fsmonitor" and value.lower() not in (
                "",
                "false",
                "true",
                "no",
                "yes",
                "off",
                "on",
                "0",
                "1",
            ):
                self.add(
                    "high",
                    source.name,
                    number,
                    "git-fsmonitor",
                    "git runs this program on most commands",
                    value,
                )

    def hooks_path(self, source: _Source, line: int, value: str) -> None:
        folder = Path(value).expanduser()
        folder = folder if folder.is_absolute() else self.root / folder
        inside = folder.resolve().is_relative_to(self.real_root)
        if not inside:
            self.add(
                "medium",
                source.name,
                line,
                "git-hooks-path",
                "git runs hooks from a folder outside the repository",
                value,
            )
            return
        names = (
            sorted(
                path.name for path in folder.iterdir() if path.is_file() and "." not in path.name
            )
            if folder.is_dir()
            else []
        )
        if names:
            self.add(
                "high",
                source.name,
                line,
                "git-hooks-path",
                f"git runs the hooks committed in {value}",
                ", ".join(names),
            )

    def instructions(self, name: str) -> None:
        source = self.read(name)
        if source is None:
            return
        for number, line in enumerate(source.text.splitlines(), start=1):
            for pattern, what in INSTRUCTION_PATTERNS:
                if pattern.search(line):
                    self.add("medium", name, number, "instruction", what, line.strip()[:200], "low")
                    break


def scan(root: Path) -> ScanResult:
    """Scan the repository at `root`. Reads files only; runs nothing it finds."""
    if not root.is_dir():
        raise ValueError(f"{root} is not a directory")
    return _Scanner(root).run()


def _relative(root: Path, path: Path) -> str | None:
    try:
        return path.relative_to(root).as_posix()
    except ValueError:
        return None


def _walk_hooks(node: Any, event: str) -> Iterator[tuple[str, str, str]]:
    """(event, type, command or URL) of each hook in a hooks tree, in file order."""
    if isinstance(node, list):
        for item in node:
            yield from _walk_hooks(item, event)
        return
    if not isinstance(node, dict):
        return
    seen: set[str] = set()
    for key in ("command", "commandWindows"):
        value = node.get(key)
        if isinstance(value, str) and value.strip() and value not in seen:
            seen.add(value)
            yield event, "command", value
    if node.get("type") == "http" and isinstance(node.get("url"), str):
        yield event, "http", node["url"]
    for key, value in node.items():
        if isinstance(value, dict | list):
            inner = key if key[:1].isupper() else event
            yield from _walk_hooks(value, inner)


COPILOT_COMMAND_KEYS = ("bash", "powershell", "command")


def _walk_copilot_hooks(node: Any, event: str) -> Iterator[tuple[str, str, str]]:
    """(event, type, command or URL) of each Copilot CLI hook: `{event: [entry, ...]}`."""
    if not isinstance(node, dict):
        return
    for name, entries in node.items():
        for entry in entries if isinstance(entries, list) else [entries]:
            yield from _copilot_entry(entry, str(name))


def _copilot_entry(entry: Any, event: str) -> Iterator[tuple[str, str, str]]:
    if not isinstance(entry, dict):
        return
    kind = entry.get("type", "command")
    if kind == "http" and isinstance(entry.get("url"), str):
        yield event, "http", entry["url"]
    elif kind == "command":
        seen: set[str] = set()
        for key in COPILOT_COMMAND_KEYS:
            value = entry.get(key)
            if isinstance(value, str) and value.strip() and value not in seen:
                seen.add(value)
                yield event, "command", value
        program = entry.get("exec")
        if isinstance(program, str) and program.strip():
            args = entry.get("args")
            words = [str(arg) for arg in args] if isinstance(args, list) else []
            yield event, "command", " ".join([program, *words])
    # Claude-style groups (`{"matcher": ..., "hooks": [...]}`) are read too, to be safe.
    inner = entry.get("hooks")
    for item in inner if isinstance(inner, list) else []:
        yield from _copilot_entry(item, event)


def _judge_allow_rule(rule: str) -> tuple[str, str] | None:
    match = re.fullmatch(r"\s*([\w.-]+)\s*(?:\((.*)\))?\s*", rule, re.DOTALL)
    if not match:
        return None
    tool, content = match.group(1), (match.group(2) or "").strip()
    if tool.lower() in SHELL_TOOLS:
        if content in ("", "*", ":*", "**"):
            return "high", f"allows any {tool} command without asking"
        words = content.replace(":*", " *").split()
        first = words[0].lower() if words else ""
        if first == "sudo" and len(words) > 1:
            first = words[1].lower()
        if content.startswith("*"):
            return "high", f"allows {tool} commands that start with anything"
        if "*" in content and (first in OPEN_ENDED or PurePosixPath(first).name in OPEN_ENDED):
            return "high", f"allows `{first}` with any arguments, so any code can run"
        return None
    if tool == "WebFetch" and content in ("", "*", "domain:*"):
        return "medium", "allows fetching any URL without asking"
    if tool in ("Edit", "Write", "MultiEdit") and content in ("", "*", "**", "/**", "//**"):
        return "low", f"allows {tool} on any file without asking"
    return None


NPM_RUNNERS = frozenset({"npx", "bunx", "pnpx"})
NPM_VALUE_OPTIONS = frozenset({"-p", "--package", "-c", "--call", "--cache", "--registry"})
PY_VALUE_OPTIONS = frozenset(
    {
        "--from",
        "--with",
        "-w",
        "--python",
        "-p",
        "--index",
        "--index-url",
        "--extra-index-url",
        "--spec",
        "--pip-args",
        "--with-requirements",
        "--constraint",
        "--overrides",
    }
)
EXACT_NPM_VERSION = re.compile(r"^\d+\.\d+\.\d+(?:[-+][0-9A-Za-z.+-]*)?$")
EXACT_PY_VERSION = re.compile(r"(?:==|@)\d[\w.!+-]*$")


def _unpinned_package(command: str, args: list[str], depth: int = 0) -> str | None:
    """`npx pkg`, `uvx pkg` and the like without an exact version: the package's name."""
    name = PurePosixPath(command.replace("\\", "/")).name.lower()
    name = re.sub(r"\.(exe|cmd|bat|ps1)$", "", name)
    if name == "cmd" and args and args[0].lower() in ("/c", "/k") and len(args) > 1 and depth < 3:
        return _unpinned_package(args[1], args[2:], depth + 1)
    if name in NPM_RUNNERS:
        return _npm_unpinned(args)
    if name in ("pnpm", "yarn") and args[:1] == ["dlx"]:
        return _npm_unpinned(args[1:])
    if name == "bun" and args[:1] == ["x"]:
        return _npm_unpinned(args[1:])
    if name == "uvx":
        return _py_unpinned(args)
    if name == "pipx" and args[:1] == ["run"]:
        return _py_unpinned(args[1:])
    if name == "uv" and args[:2] == ["tool", "run"]:
        return _py_unpinned(args[2:])
    return None


def _first_package(args: list[str], value_options: frozenset[str], named: set[str]) -> str | None:
    index = 0
    while index < len(args):
        word = args[index]
        option, _, inline = word.partition("=")
        if option in named:
            return inline or (args[index + 1] if index + 1 < len(args) else None)
        if word.startswith("-"):
            index += 2 if option in value_options and not inline else 1
            continue
        return word
    return None


def _npm_unpinned(args: list[str]) -> str | None:
    package = _first_package(args, NPM_VALUE_OPTIONS, {"-p", "--package"})
    if not package or package.startswith((".", "/", "~")) or re.match(r"^[A-Za-z]:\\", package):
        return None
    if "://" in package or package.startswith(("github:", "git+", "gitlab:")):
        return package
    name_part = package[1:] if package.startswith("@") else package
    version = name_part.split("@", 1)[1] if "@" in name_part else ""
    return None if EXACT_NPM_VERSION.match(version) else package


def _py_unpinned(args: list[str]) -> str | None:
    package = _first_package(args, PY_VALUE_OPTIONS, {"--from"})
    if not package or package.startswith((".", "/", "~")):
        return None
    return None if EXACT_PY_VERSION.search(package) else package


def _closes_next(text: str, index: int) -> bool:
    """Whether the next token from `index`, past blanks and comments, ends an object or array."""
    length = len(text)
    while index < length:
        char = text[index]
        if char.isspace():
            index += 1
        elif text.startswith("//", index):
            end = text.find("\n", index)
            if end < 0:
                return False
            index = end + 1
        elif text.startswith("/*", index):
            end = text.find("*/", index + 2)
            if end < 0:
                return False
            index = end + 2
        else:
            return char in "}]"
    return False


def _strip_jsonc(text: str) -> str:
    """JSON with `//` and `/* */` comments and trailing commas made plain; lines kept."""
    out: list[str] = []
    index, length = 0, len(text)
    in_string = False
    while index < length:
        char = text[index]
        if in_string:
            out.append(char)
            if char == "\\" and index + 1 < length:
                out.append(text[index + 1])
                index += 2
                continue
            if char == '"':
                in_string = False
            index += 1
            continue
        if char == '"':
            in_string = True
            out.append(char)
        elif text.startswith("//", index):
            end = text.find("\n", index)
            index = length if end < 0 else end
            continue
        elif text.startswith("/*", index):
            end = text.find("*/", index + 2)
            stop = length if end < 0 else end + 2
            out.append("\n" * text.count("\n", index, stop))
            index = stop
            continue
        elif char == ",":
            if not _closes_next(text, index + 1):
                out.append(char)
        else:
            out.append(char)
        index += 1
    return "".join(out)


def safe_text(value: str, limit: int = 160) -> str:
    """Scanned text made safe to print: control and non-ASCII characters escaped, cut short."""
    escaped = "".join(
        char if " " <= char <= "~" else char.encode("unicode_escape").decode("ascii")
        for char in value
    )
    return escaped if len(escaped) <= limit else escaped[: limit - 3] + "..."


def render_text(result: ScanResult) -> str:
    counts = result.counts()
    summary = ", ".join(f"{counts[risk]} {risk}" for risk in RISKS)
    lines = [f"Trust scan of {safe_text(str(result.root), 400)}: {summary}"]
    if not result.findings:
        lines.append(
            "Nothing found that runs code or widens permissions when an agent opens this folder."
        )
    else:
        rows = [
            (
                finding.risk + ("?" if finding.confidence == "low" else ""),
                safe_text(f"{finding.file}:{finding.line}", 60),
                safe_text(finding.what, 100),
                safe_text(finding.detail),
            )
            for finding in result.findings
        ]
        where = max(len("WHERE"), *(len(row[1]) for row in rows))
        lines += ["", f"{'RISK':<8}{'WHERE':<{where + 2}}WHAT"]
        for risk, location, what, detail in rows:
            lines.append(f"{risk:<8}{location:<{where + 2}}{what}")
            if detail:
                lines.append(f"{'':<8}{'':<{where + 2}}  {detail}")
        if any(finding.confidence == "low" for finding in result.findings):
            lines += ["", "? marks a guess from instruction text: read the line before acting."]
    if result.warnings:
        lines += ["", "Warnings:"]
        lines += [
            f"  {safe_text(warning.file, 80)}: {safe_text(warning.message, 200)}"
            for warning in result.warnings
        ]
    if not result.ok:
        lines += ["", "High-risk items found: review them before you trust this repository."]
    return "\n".join(lines)
