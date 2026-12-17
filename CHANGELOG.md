# Changelog

All notable changes to Governed Agent SDLC are documented here. The project follows Semantic
Versioning while its public interfaces remain alpha.

## [Unreleased]

## [0.16.0] - 2026-12-17

### Added

- `agentkit trust-scan` lists GitHub Copilot CLI repository hooks: every `.github/hooks/*.json`
  file and the `hooks` field of `.github/copilot/settings.json` and `settings.local.json`. Each
  `bash`, `powershell`, `command` or `exec` command is high risk and each `http` hook is medium,
  with its event, file and line, the same way `.codex/hooks.json` is listed.

## [0.15.0] - 2026-12-10

### Added

- `agentkit trust-scan [path]` lists the agent configuration in a repository that runs code or
  widens permissions as soon as an agent opens it, before you trust a clone: Claude Code hooks,
  helper commands, broad allow rules, `bypassPermissions`, `enableAllProjectMcpServers` and base
  URL overrides; MCP servers (unpinned `npx`/`uvx` packages, remote URLs); Codex
  `approval_policy = "never"`, `danger-full-access`, `notify` and MCP servers; Codex, Antigravity,
  Pi and OpenCode hooks and plugins; VS Code `folderOpen` tasks; git `core.hooksPath` and
  `core.fsmonitor`; and risky lines in `AGENTS.md`/`CLAUDE.md` (low confidence). Each item has its
  file and line, what it does and a risk. `--json` gives the same for scripts, and the command
  exits 1 when any item is high. It only reads files and runs nothing it finds. See
  [Check a repository before you trust it](README.md#check-a-repository-before-you-trust-it).

## [0.14.0] - 2026-12-07

### Upgrade notes

- Run `agentkit upgrade` after upgrading the package to write `hooks/guard_host.py` and its entry
  in `.claude/settings.json`; the Codex hook is part of the package and changes with it. Commands
  an agent ran before may now be refused when they stop a service, reboot the machine or wipe
  shared state; list the ones a project wants in `[host_commands] allowed`.

### Added

- A host guard, `hooks/guard_host.py`, for Claude Code, Codex, OpenCode, Antigravity and Pi. It
  refuses commands that stop or disable a system service (`systemctl stop`, `service ... stop`,
  `Stop-Service`, `sc stop`, `net stop`), restart or power off the machine (`reboot`, `shutdown`,
  `systemctl reboot`, `Restart-Computer`), remove running containers or container data
  (`docker rm -f`, `docker system prune`, `docker volume rm`/`prune`), delete cluster resources
  (`kubectl delete`/`drain`, `helm uninstall`), destroy infrastructure (`terraform destroy`), or
  format, partition, overwrite or unmount a disk (`mkfs`, `wipefs -a`, `dd of=/dev/...`, `fdisk`,
  `parted`, `diskpart`, `Format-Volume`, `umount`). Read-only use, `--dry-run` and `-WhatIf`
  pass, and so does the command `ssh host ...` runs when it is harmless. See
  [what the host guard refuses](adapters/claude-code/README.md#what-guard_hostpy-refuses).
- `[host_commands] allowed` in the project manifest lists the commands a project does want an
  agent to run, word by word with `*` and `?` wildcards; an entry of `*` alone is rejected.

### Changed

- The Antigravity hook gives each guard 5 seconds instead of 6, so the four command guards fit in
  its 20-second budget.

## [0.13.0] - 2026-11-24

### Upgrade notes

- Run `agentkit upgrade` after upgrading the package to write `hooks/guard_egress.py`,
  `hooks/scan_tool_output.py` and the new entries in `.claude/settings.json`; the Codex hook is
  part of the package and changes with it. Commands an agent ran before may now be refused when
  they send a local file or command output to a host not listed in `[egress] allowed_hosts`.

### Added

- An egress guard, `hooks/guard_egress.py`, for Claude Code, Codex, OpenCode, Antigravity and Pi.
  It refuses a command that sends a local file or command output off the machine: `curl -d @file`,
  `--data-binary @file`, `curl -F field=@file`, `curl -T`, a body read from standard input or made
  of a command's output, `curl -K`, `wget --post-file`, `scp`/`rsync` to another host,
  `Invoke-WebRequest`/`Invoke-RestMethod` with `-InFile`, and `nc` to a host. Plain requests,
  downloads and `-d 'a=1'` style bodies pass. A destination the line does not name (`$URL`) is
  refused. See
  [what the egress guard refuses](adapters/claude-code/README.md#what-guard_egresspy-refuses).
- `[egress] allowed_hosts` in the project manifest lists hosts such a command may send to; `*.`
  matches every host below a name. An entry with a scheme, port or path is rejected.
- In Claude Code, `hooks/scan_tool_output.py` runs after a command, a file read, a search, a web
  fetch or an MCP tool. When the output looks like it holds a secret (a GitHub or cloud key, a
  bearer token, a private key), it adds a note for the agent that names the kind of secret, never
  the value, and asks it not to repeat, store or send it. The output is left as it is.

## [0.12.0] - 2026-11-24

### Added

- A Pi coding agent adapter: `agentkit init --adapter pi` and `agentkit generate pi` write
  `.pi/extensions/governed-guards.js`, an extension that asks `hooks/guard_credentials.py` and
  `hooks/guard_git.py` before Pi runs a `bash` or `powershell` command, and the credential guard
  before it reads, lists or searches files (`read`, `ls`, `find`, `grep`). A guard that objects,
  is missing or fails blocks the call. Pi loads the extension only once the project is trusted;
  see the [Pi adapter](adapters/pi/README.md).

### Changed

- The README and the site list `agentkit migrate` and the review commands.

## [0.11.0] - 2026-11-16

### Upgrade notes

- Run `agentkit upgrade` after upgrading the package to replace the guards under `hooks/`; the
  Codex hook is part of the package and changes with it. Commands an agent ran before may now be
  refused: a recursive delete of `/`, `~`, `$HOME`, `.`, `..`, `*`, `.git`, a path outside the
  workspace or a target the guard cannot name, and destructive git commands passed through
  `bash -c`, `sh -c`, `eval`, `$( )` or backquotes.

### Added

- The command guard refuses a recursive delete (`rm -rf`, `rd /s`, `Remove-Item -Recurse`) unless
  every target is a named path inside the workspace.

### Changed

- The command guard reads a command line as a shell does: text inside quotes is no longer taken
  for a command, each part of a `;`, `&&`, `||` or pipe chain is checked on its own, and so is the
  text given to `bash -c`, `sh -c`, `eval`, `$( )` and backquotes.

## [0.10.0] - 2026-11-13

### Upgrade notes

- In a project with `[review].approval_mode = "github"`, `agentkit validate` now fails on every
  artifact approval that is not GitHub-verified, including approvals made in local mode and records
  written before 0.8.0 that have no `verification` field. Re-approve those artifacts with
  `agentkit artifact transition ... approved --approval-mode github` before upgrading a CI step
  that runs `validate`. Projects in the default `local` mode are not affected.

### Fixed

- `agentkit validate` enforces `[review].approval_mode = "github"`: before, it accepted a
  hand-written approval marked `unverified` or without a `verification` field in that mode.

## [0.9.0] - 2026-10-29

### Upgrade notes

- After upgrading the package, run `agentkit upgrade` instead of `agentkit update-hooks` followed
  by `agentkit generate <adapter> --force`, and commit `.agent/generated.json` with the files. A
  project set up by 0.8.0 or earlier has no generation record yet, so a guard or adapter file that
  differs from what this version writes, such as one edited by hand, is reported as of unknown
  origin and kept; `agentkit upgrade --force` replaces it, after which edits of your own must be
  re-applied.
- `agentkit doctor` now exits `1` when a guard or adapter file is outdated or missing, so a CI step
  that runs it can fail after a package upgrade until `agentkit upgrade` is run.

### Added

- `agentkit upgrade [--force] [--dry-run]` rewrites the guards under `hooks/` and the files of every
  adapter in use that are older than the installed version writes, and adds missing ones, guards
  first. Files edited by hand are kept unless `--force` is given; `--dry-run` shows what would
  change.
- `agentkit doctor` compares the guards and adapter files with what the installed version writes
  and reports each as current, outdated, missing, modified or of unknown origin. Outdated and
  missing files fail it; modified and unknown files only warn. `--format json` lists them under
  `generated.files`.
- `init`, `generate`, `update-hooks` and `upgrade` record the hash of every file they write in
  `.agent/generated.json`, which tells a file an older version wrote from one edited by hand.

### Changed

- The README and site lead with one policy for four agents and GitHub-verified approvals.

## [0.8.0] - 2026-10-21

### Added

- GitHub-verified artifact approvals. With `[review].approval_mode = "github"`, or
  `agentkit artifact transition FILE approved --approval-mode github`, the evidence must be a pull
  request review URL or an issue or pull request comment URL in this repository, written by a
  human owner, member or collaborator. The CLI checks it through `gh` as `review approve` does and
  records the verified `github:LOGIN` as the approver, with `verification = "github"`. A project
  set to `github` cannot record an unverified approval.
- Stack profiles for Go (`go`: gofmt, `go vet`, `go test`), Rust (`rust`: `cargo fmt --check`,
  Clippy with warnings denied, `cargo test`), Kotlin on Gradle (`kotlin`: `./gradlew check`,
  which runs ktlint or detekt when the build applies them) and PHP (`php`:
  `composer validate`, PHPUnit), for `agentkit init --profile`. Existing projects are not changed.

### Changed

- Artifact approvals made in local mode, the default, are marked `verification = "unverified"`.
  Approvals recorded by earlier versions have no such field and stay valid.
- The reusable validation workflow runs the toolkit revision the caller's `uses:` line pins
  instead of `main`; `toolkit-ref` still overrides it.

## [0.7.0] - 2026-10-13

### Added

- Stack profiles for Node.js and TypeScript (`node`), Java with Spring Boot on Maven (`java`), and
  Flutter (`flutter`), beside `generic`, `python`, `dotnet` and `nuxt`.
- `agentkit init --profile ID` (repeatable) starts a project on a stack: the manifest names the
  profiles and takes their commands as its `[commands]`, the first profile to name a command
  winning. Without the option a project starts on `generic`, with no commands, as before. A
  profile that is not shipped is refused before anything is written.
- An OpenCode adapter (`agentkit generate opencode`, `init --adapter opencode`): one subagent per
  role under `.opencode/agents/`, where only the developer may edit and every role is asked
  about shell commands, and a plugin under `.opencode/plugins/` that asks the project's
  credential and git guards before a command runs or a file is read.
- An Antigravity adapter (`agentkit generate antigravity`, `init --adapter antigravity`): one
  agent per role under `.agents/agents/<role>/agent.md` and a `PreToolUse` hook in
  `.agents/hooks.json` that asks the same guards. Both adapters deny what they cannot check: a
  guard that is missing or fails, and input that is not a tool call. A manifest may name
  `opencode` and `antigravity` as capabilities of a repository.

## [0.6.0] - 2026-10-12

### Upgrade notes

- `agentkit artifact new plan`, `new review`, and `new qa` create different sections than before.
  Artifacts that already exist are not changed and stay valid.

### Added

- Templates for plans, reviews, and QA records under `core/templates/`, with the sections this
  project's own records settled on: a plan has `Outcome`, `Preconditions`, `Task graph`,
  `Ordering rationale`, `Verification`, and `Risks and required approvals`; a review has
  `Outcome`, `Scope reviewed`, `Findings`, `Missing tests`, `Verification evidence`, and
  `Residual risk`; a QA record has `Outcome`, `Environment and subject`,
  `Verification evidence`, `Unresolved defects`, and `Residual risks and untested areas`.

### Changed

- `agentkit artifact new plan`, `new review`, and `new qa` start from those templates instead of
  the generic sections. A project without its own copy of a template gets the packaged one.
  Artifacts that already exist are not changed.

## [0.5.0] - 2026-10-11

### Upgrade notes

- After upgrading the package, run `agentkit update-hooks` and then
  `agentkit generate claude-code --force` (or `generate codex --force`), in that order.
- `agentkit artifact new spec` and `agentkit artifact new task` create different sections than
  before. Artifacts that already exist are not changed and stay valid.

### Added

- `agentkit update-hooks [path] [--dry-run]` replaces a project's guard hooks with the ones the
  installed version ships. `init` never overwrites an existing `hooks/`, so this is how an
  existing project gets new and fixed guards. Files the package does not ship are left alone.
- `agentkit validate` and `agentkit doctor` warn when `.claude/settings.json` registers a guard
  file the project does not have.

### Changed

- `agentkit artifact new spec` and `agentkit artifact new task` start from the sections in
  `core/templates/` (the project's copy first, then the packaged one) instead of a second,
  generic list kept in the CLI. A new task now has `Write scope`, `Read-only impact scope`,
  `Dependencies`, `Verification`, and `Completion evidence`. Kinds with no template keep the
  generic sections.

### Fixed

- `agentkit init` run from a source checkout copied `__pycache__` folders into the new project's
  `hooks/`.

## [0.4.0] - 2026-10-11

### Upgrade notes

- `agentkit init` never overwrites an existing `hooks/` directory, so a project initialized with an
  earlier version keeps its old guards. Copy `hooks/*.py` from this version into the project before
  running `agentkit generate claude-code --force`: the regenerated settings name
  `hooks/guard_role_gate.py`, and a guard file that is missing fails every subagent spawn closed.
- The `developer` role is now restricted under `docs/agent/`: it may change only the completion
  evidence section of an existing task file. `reviewer` and `qa` gain the same right on task files
  outside their own directories. The main session is not affected.
- A command that only contains the word `env` is no longer refused. `env` and `printenv` are
  refused in command position, a secret file is refused when named as a shell word, and
  `echo`/`printf` are refused when they expand a variable next to a secret name.

### Added

- `hooks/guard_role_gate.py`: a role is spawned only from artifacts that passed their gate in
  `core/policies/workflow.toml`. It checks the artifacts the spawn prompt names and respects the
  manifest's `[workflow]` flags. Claude Code only; Codex has no equivalent tool hook.
- Task level `mechanical` for one uniform edit repeated across many files, with every level defined
  under `[task_levels]` in `core/policies/workflow.toml`.
- `agentkit validate` and `agentkit doctor` warn when an agent instruction file names a file that
  does not exist.
- The generated Claude Code settings also run the credential and git guards for the `PowerShell`
  tool, and the role-scope guard for `MultiEdit`.

### Fixed

- The credential guards (Claude Code and Codex) refused ordinary commands that mention a rule:
  `git commit -m "document env vars"`, `uv run --env-file x pytest`, `npx cross-env ...`,
  `echo "token refresh done"`, and heredocs whose text names `git credential`. Heredoc bodies are
  now treated as data, except for the command substitutions an unquoted heredoc still expands.
- `cat .env` was refused only because it contains the word `env`; secret files are now matched as
  files.

## [0.3.0] - 2026-09-24

### Upgrade notes

- Findings files evaluated with `review evaluate` now use the project's `[[policies]]`; stricter project rules can change the exit code.
- A missing or unknown finding severity now normalizes to `medium` (warns under the default policies) instead of `info`.

### Fixed

- `review evaluate` now applies the project's configured `[[policies]]` instead of always using the defaults.
- File findings with a missing or unknown severity normalize to `medium`, like OCR findings, instead of non-blocking `info`.

## [0.2.0] - 2026-09-22

### Upgrade notes

- Invalid review severity/category filters now fail configuration loading. Use canonical values from the finding schema; correct misspellings before upgrading.
- Old review evidence without source fingerprints is unverified. Run a new review after upgrading; do not reuse historical passing verdicts.

### Added

- Source-bound review evidence, stale/legacy gate states, process locks and interrupted-attempt recovery.
- Opt-in artifact completion gates and GitHub PR review verification for human approvals.
- Host CLI review with validated OCR delegation rules, bounded stdin context, shared version-1 finding fixtures and opt-in semantic evaluations.

- Native Codex adapter generation based on project-scoped `AGENTS.md` discovery.
- Machine-readable CLI output, safe previews, artifact inspection, and manifest migration support.
- Artifact-level package verification, lint, type, coverage, and browser-backed site checks.
- Code scanning and stronger repository/release governance.
- Governed review: `agentkit review run|approve|status|preview` with an OpenCodeReview provider that
  uses the real `ocr` CLI, policy decisions from the manifest, human approval records, bounded
  remediation attempts, requirement-aware review background, and append-only per-attempt evidence
  under `.agent/runs/`.
- Manifest tables `[review]`, `[[policies]]` and `[remediation]`.
- Append-only per-run event log, `review report` (text, JSON and escaped static HTML), `--artifact`
  linking of a run to a review artifact, and `agentkit validate` checks for stored review evidence.
- `core/schemas/review-finding.schema.json`, the finding contract shared with Junto.

### Changed

- Bind freshness to working-tree file modes as well as content, keep selected Git paths literal, and record Git input timeouts as provider failures.
- Canonicalize review artifact test paths across Windows short names and macOS symlinks.
- Malformed OCR statuses produce typed provider errors; both output streams are bounded while running and decoded as UTF-8. Evidence redaction preserves escaped JSON strings.
- Status and reports refuse incomplete or inconsistent evidence, and invalid stored approval records cannot satisfy a human approval gate.
- Added an opt-in real OCR preview smoke test using `OCR_SMOKE_BIN`; it needs an installed binary but no LLM.
- Skipped OCR reviews now remain nonpassing in run, status, and report output (`run`/`status` exit `6`).
- Review retries reuse their original background when context arguments are omitted and reject changed context before invoking the provider; changed requirements or plans need a new run id.
- A review provider failure (missing binary, timeout, malformed output) is now a distinct provider
  error with exit code `3`, not a synthetic finding; review evidence is never overwritten and raw
  provider output is redacted before it is stored or printed.

- Completed PyPI project metadata and public installation guidance.
- Pinned the release build toolchain and hardened tag-to-main validation.

## [0.1.0] - 2026-09-14

### Added

- Initial governed workflow kernel, roles, policies, schemas, profiles, Claude Code adapter, CLI,
  deterministic safety hooks, cross-platform CI, GitHub Pages site, GitHub Release automation, and
  PyPI Trusted Publishing.

[0.16.0]: https://github.com/vannt-dev/governed-agent-sdlc/compare/v0.15.0...v0.16.0
[0.15.0]: https://github.com/vannt-dev/governed-agent-sdlc/compare/v0.14.0...v0.15.0
[0.14.0]: https://github.com/vannt-dev/governed-agent-sdlc/compare/v0.13.0...v0.14.0
[0.13.0]: https://github.com/vannt-dev/governed-agent-sdlc/compare/v0.12.0...v0.13.0
[0.12.0]: https://github.com/vannt-dev/governed-agent-sdlc/compare/v0.11.0...v0.12.0
[0.11.0]: https://github.com/vannt-dev/governed-agent-sdlc/compare/v0.10.0...v0.11.0
[0.10.0]: https://github.com/vannt-dev/governed-agent-sdlc/compare/v0.9.0...v0.10.0
[0.9.0]: https://github.com/vannt-dev/governed-agent-sdlc/compare/v0.8.0...v0.9.0
[0.8.0]: https://github.com/vannt-dev/governed-agent-sdlc/compare/v0.7.0...v0.8.0
[0.7.0]: https://github.com/vannt-dev/governed-agent-sdlc/compare/v0.6.0...v0.7.0
[0.6.0]: https://github.com/vannt-dev/governed-agent-sdlc/compare/v0.5.0...v0.6.0
[0.5.0]: https://github.com/vannt-dev/governed-agent-sdlc/compare/v0.4.0...v0.5.0
[0.4.0]: https://github.com/vannt-dev/governed-agent-sdlc/compare/v0.3.0...v0.4.0
[0.3.0]: https://github.com/vannt-dev/governed-agent-sdlc/compare/v0.2.0...v0.3.0
[0.2.0]: https://github.com/vannt-dev/governed-agent-sdlc/compare/v0.1.0...v0.2.0
[0.1.0]: https://github.com/vannt-dev/governed-agent-sdlc/releases/tag/v0.1.0
