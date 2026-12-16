<div align="center">

# Governed Agent SDLC

**Ship with agents. Keep humans in control.**

[![Validate](https://github.com/vannt-dev/governed-agent-sdlc/actions/workflows/validate.yml/badge.svg)](https://github.com/vannt-dev/governed-agent-sdlc/actions/workflows/validate.yml)
[![PyPI](https://img.shields.io/pypi/v/governed-agent-sdlc.svg)](https://pypi.org/project/governed-agent-sdlc/)
[![PyPI downloads](https://static.pepy.tech/badge/governed-agent-sdlc)](https://pepy.tech/projects/governed-agent-sdlc)
[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-0b7771)](https://www.python.org/)
[![MIT License](https://img.shields.io/badge/License-MIT-f06f4f.svg)](LICENSE)
[![Official vannt-dev build](https://vannt-dev.github.io/badges/official.svg)](https://vannt-dev.github.io/official.html)

[Project website](https://vannt-dev.github.io/governed-agent-sdlc/) · [Architecture](docs/architecture.md) · [Workflow](docs/workflow.md) · [CLI reference](docs/cli.md) · [Adoption guide](docs/adoption.md)

</div>

Governed Agent SDLC keeps one workflow policy for five AI coding agents: Claude Code, Codex,
OpenCode, Antigravity and the [Pi coding agent](https://github.com/earendil-works/pi). The roles, artifact lifecycle, approval rules and protected areas live in
a tool-neutral core and one project manifest, and `agentkit generate` turns them into each agent's
own configuration; none of them keeps a parallel policy file. Stack profiles supply each stack's
commands and exclusions. [Maturity](#maturity) says which guards each agent enforces.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/vannt-dev/governed-agent-sdlc/main/docs/diagrams/overview-dark.svg">
  <img alt="agentkit generate or agentkit upgrade turns the core policy and the agentkit.toml manifest into each agent's own files and the guards in hooks/; the roles then take a change from an approved spec and plan through implementation, review and QA to a pull request after human publish approval." src="https://raw.githubusercontent.com/vannt-dev/governed-agent-sdlc/main/docs/diagrams/overview-light.svg">
</picture>

Human approvals can be checked against GitHub. With `[review].approval_mode = "github"` (or
`--approval-mode github` on an artifact transition), `agentkit artifact transition ... approved`
and `agentkit review approve` accept an approval only when its evidence is a pull request review
(or, for an artifact, an issue or pull request comment) in this repository, written by a human
owner, member or collaborator, as looked up through `gh`.
In the default local mode an approval is recorded as given and marked `unverified`.

The project is intentionally **human-in-the-loop**. It helps agents work predictably; it does not
grant an AI permission to approve, merge, release, or retrieve credentials.

> **Alpha status:** the core workflow, the Claude Code, Codex, OpenCode, Antigravity and Pi adapters,
> deterministic safety hooks, cross-platform validation, and PyPI Trusted Publishing are available.
> Interfaces may still evolve before 1.0.

## What is included

- Six tool-neutral roles: architect, planner, developer, reviewer, QA, and publisher.
- A structured artifact lifecycle with explicit approval evidence and supersession.
- A TOML project manifest for repository layout, profiles, commands, and protected areas.
- A dependency-free Python CLI: `init`, `generate`, `update-hooks`, `upgrade`, `migrate`,
  `validate`, `doctor`, `trust-scan`, and artifact commands.
- Governed review (`agentkit review evaluate|run|approve|status|recover|report|preview`): findings
  from OpenCodeReview (`ocr`), a host CLI or a mock provider are judged against the manifest's
  `[[policies]]`, with human approval records and append-only evidence under `.agent/runs/`
  ([CLI reference](docs/cli.md#governed-review)).
- Claude Code agent generation and safety hooks.
- Native Codex project configuration and governed role generation.
- OpenCode subagents with a guard plugin, Antigravity agents with a guard hook, and a guard
  extension for Pi ([OpenCode adapter](adapters/opencode/README.md),
  [Antigravity adapter](adapters/antigravity/README.md), [Pi adapter](adapters/pi/README.md)).
- Stack profiles for generic repositories, Python, .NET, Nuxt, Node.js and TypeScript, Java
  (Spring Boot on Maven), Flutter, Go, Rust, Kotlin (Gradle), and PHP (Composer).
- Cross-platform tests and reusable GitHub Actions.

## Quick start

Requires Python 3.11 or newer. Install the published package:

```bash
python -m pip install governed-agent-sdlc
agentkit --version
agentkit doctor
```

Upgrade an existing installation to this release:

```bash
python -m pip install --upgrade governed-agent-sdlc==0.15.0
agentkit --version
agentkit upgrade --dry-run
agentkit upgrade
agentkit doctor
```

Version 0.15.0 adds `agentkit trust-scan [path]`: before you trust a clone, it lists the agent
configuration that runs code or widens permissions as soon as an agent opens the repository
(Claude Code hooks and allow rules, MCP servers, Codex, Antigravity, Pi and OpenCode hooks and
plugins, VS Code `folderOpen` tasks, git `core.hooksPath` and `core.fsmonitor`), each with its file,
line and risk, and exits 1 when any item is high. It only reads files. No `agentkit upgrade` is
needed for it. See [release notes](CHANGELOG.md) for the full changes.

For local development:

```bash
python -m pip install -e .
agentkit doctor
agentkit validate
python -m unittest discover -s tests -v
```

Initialize another project:

```bash
agentkit init ../my-project --name my-project --adapter claude-code
cd ../my-project
agentkit doctor
```

Use `--format json` with `validate`, `doctor`, generation, migration, and artifact inspection
commands for automation. Preview additive initialization or adapter generation with `--dry-run`.

Initialization is additive: existing `AGENTS.md`, manifest, core policy, hook, and adapter files are
not overwritten. A fresh project receives the stack profiles and a minimal `AGENTS.md` so
generated roles always have the instructions they reference.

`agentkit doctor` also compares the guards under `hooks/` and the files of each adapter in use with
what the installed version writes, and exits `1` when one is outdated or missing, so CI can catch a
project left behind by a package upgrade; a file that differs without a record only warns.
`agentkit upgrade` rewrites those files and keeps the ones edited by hand unless `--force` is
given; `--dry-run` shows what it would change. Generated files are recorded by hash in
`.agent/generated.json`; commit it with them. See the
[CLI reference](docs/cli.md#keeping-generated-files-current).

Name the stack when you initialize, and the manifest starts with its profile and its commands
instead of the generic one:

```bash
agentkit init my-service --profile java
agentkit init my-app --profile flutter --profile node   # several: the first to name a command wins
```

The profiles are `generic`, `python`, `dotnet`, `nuxt`, `node`, `java`, `flutter`, `go`, `rust`,
`kotlin` and `php`. The commands a profile gives are a starting point written into `[commands]` of
the manifest: a Gradle project replaces the Maven ones of `java`, and `flutter` names no build
because which artefact to build is the project's to say. `kotlin` runs `./gradlew check`, which
runs ktlint or detekt only when the build applies them, and `php` names `composer validate` and
PHPUnit; a project using PHPStan or PHP CS Fixer adds those commands. The `go` format check is a
POSIX shell line, because `gofmt -l` lists files without failing.

Create and move a governed artifact:

```bash
agentkit artifact new spec add-search
agentkit artifact transition docs/agent/specs/<file>.md awaiting_approval
agentkit artifact transition docs/agent/specs/<file>.md approved \
  --approved-by "github:maintainer" \
  --evidence "https://github.com/org/repo/issues/123#issuecomment-..."
```

An agent must never supply approval metadata for itself. The human supplies the actor and durable
evidence, and CI validates that the fields exist. By default (`[review].approval_mode = "local"`,
as for `review approve`) the approval is recorded as given and marked
`verification = "unverified"`. With `approval_mode = "github"`, or `--approval-mode github` on the
command, the CLI checks through `gh` that the review or comment URL is in this repository and was
written by a human collaborator, and records that login (`github:LOGIN`) as the approver. In a
`github` project, `agentkit validate` rejects any approval not recorded that way; see
[artifact approval verification](docs/cli.md#artifact-approval-verification).

## Check a repository before you trust it

A repository you clone can carry agent configuration that runs code, or takes the prompts away,
as soon as an agent opens it. `agentkit trust-scan` lists it before you trust the folder:

```bash
git clone https://github.com/someone/project && cd project
agentkit trust-scan            # a table: risk, file:line, what it does, the command or rule
agentkit trust-scan --json     # the same as JSON, for scripts
```

It reads files only: it runs nothing it finds, starts no git command and follows no link out of
the folder. It looks at:

- Claude Code `.claude/settings.json` and `settings.local.json`: every hook command, `apiKeyHelper`
  and other helper commands, `statusLine`, allow rules such as `Bash`, `Bash(*)`, `Bash(curl:*)`
  or `WebFetch(*)`, `defaultMode: bypassPermissions`, `enableAllProjectMcpServers`, plugins, and
  `env` entries that change a base URL, a proxy, trusted certificates or `NODE_OPTIONS`;
- MCP servers in `.mcp.json`, `.cursor/mcp.json`, `.vscode/mcp.json` and `.gemini/settings.json`:
  each command, an `npx`/`uvx`/`pnpm dlx`/`pipx run` package without an exact version, and remote
  URLs;
- Codex `.codex/config.toml` (`approval_policy = "never"`, `sandbox_mode = "danger-full-access"`,
  network access, `notify`, model provider base URLs, `mcp_servers`) and `.codex/hooks.json`;
- GitHub Copilot CLI hooks in `.github/hooks/*.json` and in the `hooks` field of
  `.github/copilot/settings.json` and `settings.local.json`: each `bash`, `powershell`, `command`
  or `exec` command, and `http` hook URLs (Copilot CLI also runs the `.claude/settings.json` hooks
  listed above);
- Antigravity `.agents/hooks.json`, Pi `.pi/extensions/` and OpenCode `.opencode/plugins/`;
- `.vscode/tasks.json` tasks that run on `folderOpen`;
- git: `core.hooksPath` pointing at hooks committed in the repository, a `core.fsmonitor` program
  and hooks already installed in `.git/hooks`;
- `AGENTS.md`, `CLAUDE.md`, `GEMINI.md` and `.github/copilot-instructions.md` lines that tell the
  agent to pipe a download into a shell or to switch off its prompts, sandbox or guards. These are
  guesses from a short pattern list, marked `?` in the table and `"confidence": "low"` in JSON.

| Risk | Means |
| --- | --- |
| high | Runs code without asking anyone, takes the prompts or the sandbox away, sends traffic or credentials elsewhere, or runs a package version nobody pinned |
| medium | Runs code once someone approves it, reaches the network or supplies credentials without a prompt; instruction-file lines |
| low | Lets the agent change more without asking but runs no code: any file edit, more folders |

It exits 0 when nothing is high and 1 when anything is, so a script can stop before it trusts the
folder; a path that is not a folder exits 2. A file it cannot parse gives a warning and the rest is
still scanned. A high item is not proof of harm: this project's own `.claude/settings.json` has
high items, its guard hooks. Read each one and decide.

## Project manifest

`agentkit.toml` or `.agent/project.toml` is the source of truth:

```toml
version = 1
protected_areas = ["authentication", "database-schema", "billing"]

[project]
name = "commerce"
topology = "monorepo"

[[repositories]]
id = "backend"
path = "services/api"
profiles = ["dotnet"]

[[repositories]]
id = "frontend"
path = "apps/web"
profiles = ["nuxt"]

[workflow]
require_spec = true
require_plan = true
require_review = true
require_qa = true
```

Repository paths are resolved from the manifest and must remain inside the project root. No machine
or user-specific absolute path belongs in committed configuration.

Validation is strict and dependency-free. It rejects unsupported manifest versions and topology,
missing workflow flags, invalid field types, duplicate repository identities or paths, escaping
repository paths, and profile capabilities that are not provided by `profiles/`, `adapters/`, or
the repository's GitHub integration.

Artifact validation also checks kind-specific parent gates, approval history for approved/active/
completed/superseded states, repository and protected-area references, timestamps, supersession,
and metadata types. Artifact creation refuses filename collisions. Transitions made through the CLI
are restricted to Markdown files below the active project's `docs/agent/` directory.

## Design boundaries

- `core/` is vendor-neutral and is the only source of workflow meaning.
- `profiles/` contain stack-specific commands and exclusions.
- `adapters/` and generated tool files translate the core; they do not redefine it.
- `hooks/` enforce deterministic safety rules. Prompts explain behavior but are not security controls.
- Hook input is fail-closed: malformed input is denied, as are credential paths/environment dumps,
  force pushes, direct protected-branch refspecs, destructive git commands, and a recursive delete
  (`rm -rf`, `rd /s`, `Remove-Item -Recurse`) of anything but a named path inside the workspace:
  `/`, `~`, `$HOME`, `.`, `..`, `*`, `.git`, a path outside it.
- The git and delete rules read a command line as the commands it runs: quoted text is not a
  command, each part of a `;`/`&&`/`||`/pipe chain is checked on its own, and so is the text given
  to `bash -c`, `eval`, `$( )` and backquotes. See the
  [Claude Code adapter](adapters/claude-code/README.md#how-guard_gitpy-reads-a-command).
- Commands that send local files or command output off the machine are refused unless every
  destination is listed in `[egress] allowed_hosts`: `curl -d @file`, `curl -T`, `curl -F x=@file`,
  `wget --post-file`, `scp`/`rsync` to another host, `Invoke-WebRequest -InFile`, and `nc`. Plain
  requests and downloads pass. See
  [what the egress guard refuses](adapters/claude-code/README.md#what-guard_egresspy-refuses).
- Commands that take down the machine or shared infrastructure are refused unless listed in
  `[host_commands] allowed`: `systemctl stop`/`disable`, `reboot`, `shutdown`, `docker system
  prune`, `docker volume rm`, `kubectl delete`, `helm uninstall`, `terraform destroy`, `mkfs`,
  `dd of=/dev/...`, `umount`, `Stop-Service`, `Restart-Computer`. Status checks pass. See
  [what the host guard refuses](adapters/claude-code/README.md#what-guard_hostpy-refuses).
- In Claude Code, a tool's output that looks like it holds a secret (a GitHub or cloud key, a
  bearer token, a private key) gets a warning next to it telling the agent not to repeat, store or
  send the value. The output itself is left as it is.
- Hooks also hold the workflow: a role is spawned only from artifacts that passed their gate, and a
  role that does not own a task file may change only its completion evidence.
- `docs/agent/` holds project artifacts, not hidden agent memory.

See [Architecture](docs/architecture.md), [Workflow](docs/workflow.md), and
[Adopting Governed Agent SDLC](docs/adoption.md).

## Maturity

The project is an alpha. Claude Code, Codex, OpenCode, Antigravity and Pi consume the same core
contracts rather than introducing parallel policy files. The credential and git guards hold on
all five (on Pi once the project is trusted); the role write scope and the role gate are enforced on Claude Code only, because only
its hook input says which role is acting.

See [CHANGELOG.md](CHANGELOG.md) for release history and upgrade notes.

## License

MIT. See [LICENSE](LICENSE).
