# CLI reference

## Commands

- `agentkit init [path] [--name NAME] [--adapter none|claude-code|codex|opencode|antigravity|pi] [--profile ID]... [--dry-run]`
- `agentkit validate [path] [--format text|json]`
- `agentkit doctor [path] [--format text|json]`
- `agentkit upgrade [path] [--force] [--dry-run] [--format text|json]`
- `agentkit generate claude-code|codex|opencode|antigravity|pi [path] [--force] [--dry-run]`
- `agentkit update-hooks [path] [--dry-run] [--format text|json]`
- `agentkit migrate [path] [--to-version VERSION] [--dry-run]`
- `agentkit trust-scan [path] [--json | --format text|json]` (lists agent configuration that runs
  code or widens permissions; see [Check a repository before you trust it](../README.md#check-a-repository-before-you-trust-it))
- `agentkit artifact new KIND SLUG [--path PATH]`
- `agentkit artifact transition FILE TARGET [--approved-by ACTOR] [--evidence EVIDENCE] [--approval-mode local|github]`
- `agentkit artifact list [--path PATH] [--format text|json]`
- `agentkit artifact show FILE [--path PATH] [--format text|json]`
- `agentkit artifact graph [--path PATH] [--format text|json]`
- `agentkit review run [--provider mock|open-code-review|cli] [--run-id ID] [--requirement FILE] [--spec FILE] [--plan FILE] [--from REF] [--to REF] [--commit REF] [--mock-findings FILE] [--output-dir DIR]`
- `agentkit review recover --run-id ID [--attempt N]`
- `agentkit review approve --run-id ID --policy POLICY --actor HUMAN --evidence URL [--attempt N] [--reject]`
- `agentkit review status --run-id ID [--attempt N]`
- `agentkit review preview [--from REF] [--to REF] [--commit REF]`
- `agentkit review evaluate FINDINGS [--output-dir DIR]` (applies the project's `[[policies]]`, or the defaults outside a project)

`update-hooks` replaces the guards under a project's `hooks/` with the ones the installed version
ships and adds any that are missing; `init` never overwrites that folder. Run it after upgrading
the package and before `generate claude-code --force`, because regenerated settings can register a
guard an older project does not have. It reports what it added, updated and left unchanged, and
leaves files the package does not ship alone.

## Keeping generated files current

Upgrading the package changes nothing in a project, so the guards under `hooks/` and the files
`generate` wrote can fall behind what the installed version would write. `init`, `generate`,
`update-hooks` and `upgrade` record the SHA-256 of every file they write in `.agent/generated.json`
(line endings are ignored); commit it with the files. `doctor` compares each file of `hooks/` and of
every adapter in use (one with a file on disk) with today's output:

| Status | Meaning | Fails `doctor` | `upgrade` |
| --- | --- | --- | --- |
| `current` | Same as this version writes | no | leaves it, and records it |
| `missing` | An adapter in use lacks a file this version writes | yes | adds it |
| `outdated` | Still what an older version wrote (hash matches the record) | yes | rewrites it |
| `modified` | Edited since it was written (hash differs from the record) | no, it is reported | keeps it unless `--force` |
| `unknown` | Differs and has no record, so an edit cannot be told apart | no, it is reported | keeps it unless `--force` |

A project generated before the record existed reports its older files as `unknown`, a warning
that does not change the exit code. Check `agentkit upgrade --dry-run`, run
`agentkit upgrade --force`, and re-apply any edits of your own (`git diff` shows them); from then
on the record tells the two apart. `doctor` exits `1` while a file is `outdated` or `missing`,
which makes it usable as a CI step; `--format json` lists every file under
`generated.files` with its `path`, `component` and `status`. `upgrade` prints each file it adds,
updates or keeps, and writes guards before adapter files, so it replaces running `update-hooks` and
`generate <adapter> --force` by hand. It covers `hooks/` and adapter output only, never `core/`,
`profiles/`, the manifest or `AGENTS.md`.

`artifact new` takes the sections of every kind from `core/templates/<kind>.md`: the project's
copy first, then the packaged one, so a project that was initialized before a template existed
still gets it. The template's own frontmatter and title are placeholders and are not copied.

`validate` and `doctor` also read the instruction files agents follow (`AGENTS.md`, `CLAUDE.md`,
`.claude/agents/`, `.claude/skills/`, `.codex/agents/`, `core/roles/`) and warn when one names a
file that does not exist. A reference is a path with a directory or a Markdown link; fenced code
blocks, placeholders such as `<file>`, and bare file names are not checked. They also warn when
`.claude/settings.json` registers a guard file that is missing. Warnings do not change the exit
code.

## Governed review

A reviewer produces findings, and governance decides what they mean. `review run` calls the provider,
normalizes the findings, evaluates the `[[policies]]` from the manifest, and records the result under
`.agent/runs/<run-id>/review-attempt-N/`. Running again with the same `--run-id` records a new attempt;
existing attempts and approvals are never overwritten.

The requirement/specification/plan background is fixed for a run. A retry without context arguments
reuses it, and repeating the same context is allowed. Supplying different context returns exit `2`
before calling the reviewer; use a new `--run-id` for the changed requirement or plan.

- `open-code-review` runs the `ocr` CLI (`npm install -g @alibaba-group/open-code-review`). The
  executable comes from `OPEN_CODE_REVIEW_BIN` or `PATH`, never from the manifest. Pass
  `--requirement`, `--spec` or `--plan` to hand the reviewer a bounded `review-background.md`
  (`[review].include_*` switches each one off). The reviewer sees a filtered environment.
- A reviewer that cannot run (missing binary, timeout, malformed output) is a provider error, exit `3`,
  and is recorded as `provider-error.json`. It is never reported as a clean review.
- OCR's `skipped` result means no files were selected. The gate stays `skipped` with exit `6` in
  `review run` and `review status`; reports preserve that state instead of calling it a passed review.
- `review approve` records a human decision for a policy that required approval. AI actors are refused,
  evidence (ticket or PR URL) is required, and a decision cannot be recorded twice.
- `review status` recomputes the gate from the stored evidence, so it can be re-run after approving.
- Missing findings/provider evidence or inconsistent policy records return exit `2`; a report
  shows an unknown gate instead of reusing an earlier passing result.
- `review preview` uses `ocr delegate preview` to list reviewable files without an LLM.
- `review run --artifact docs/agent/reviews/<file>.md` links a run to the review artifact it supports.
  The artifact id and path are recorded in `provider.json` and the event log; only review artifacts
  under `docs/agent` are accepted.
- Every run keeps an append-only `events.jsonl` (`review.started`, `review.completed`, `review.failed`,
  `policy.evaluated`, `policy.blocked`, `policy.approval_required`, `approval.granted`,
  `approval.rejected`) with sequential ids. It is derived from the evidence files, not a source of
  truth, so audit tools and viewers can follow a run in order.
- `review report --run-id ID [--html FILE]` summarizes attempts, findings by severity, decisions,
  approvals, gate status and events from the stored evidence. It only reads; the optional HTML page
  escapes all evidence text and refuses to overwrite an existing file.
- `agentkit validate` also checks `.agent/runs/`: attempt evidence against the finding schema
  (`core/schemas/review-finding.schema.json`, shared with Junto), approval records (human actor,
  evidence, valid decision) and the event log.

Manifest tables (all optional, validated strictly):

```toml
[review]
provider = "open-code-review"   # or "mock", "cli"
timeout_seconds = 180
include_requirement = true
include_spec = true
include_plan = true
enforce_artifact_gate = false   # opt in: review artifacts require a fresh linked passing run
approval_mode = "local"        # or "github": verify review and artifact approvals on GitHub

[remediation]
enabled = true
max_attempts = 2                # after this many attempts require-remediation becomes block

[egress]                        # hosts commands may send local files or output to
allowed_hosts = ["uploads.example.com", "*.internal.example.com"]  # `*.` = every host below

[host_commands]                 # commands that stop, wipe or power off the host, allowed anyway
allowed = ["systemctl restart myapp", "kubectl * delete pod *"]  # `*` word = any words

[[policies]]                    # replaces the built-in defaults when present
id = "auth-block"
action = "block"                # continue | warn | block | require-human-approval | require-remediation
severity = "high"
category = "security"
file_pattern = "**/auth/**"
```

`review run` and `review status` exit codes: `0` passed (or approved), `1` blocked or rejected,
`2` configuration/filesystem error, `3` review provider error, `4` awaiting human approval,
`5` remediation required, `6` skipped (no completed review), `7` stale/unverified source evidence.

`--dry-run` reports paths without creating or overwriting them. Generation is additive unless
`--force` is supplied. Manifest migration refuses ambiguous projects and unsupported source or
target versions instead of guessing at a rewrite.

## Stable exit codes

- `0`: command completed and validation found no errors.
- `1`: validation completed with one or more project errors, `doctor` found a generated file
  outdated or missing, `trust-scan` found a high-risk item, or no command handler completed.
- `2`: invalid project configuration, artifact operation, filesystem operation, or unsupported
  migration prevented the command from completing.

JSON output writes one JSON document to stdout. Operational errors use the same shape on stderr:

```json
{"error": "description", "ok": false}
```

Human approval metadata must come from a human-controlled channel. In local mode the CLI checks
that approval fields are present and marks the record unverified; it does not grant an agent
authority to fill them on its own. GitHub mode checks the approver on GitHub (see below).

## Artifact approval verification

`artifact transition FILE approved` follows the same `[review].approval_mode` as `review approve`,
so a project verifies both kinds of approval or neither. The default is `local`, as it is for
`review approve`.

- **local** (default): records `--approved-by` and `--evidence` as given and writes
  `verification = "unverified"` in the `[approval]` table. Nothing is sent to GitHub, so it works
  offline. The identity is a claim, not a check.
- **github**: `--evidence` must be a pull request review URL (`…/pull/N#pullrequestreview-ID`) or an
  issue or pull request comment URL (`…/issues/N#issuecomment-ID`, `…/pull/N#issuecomment-ID`).
  Through your authenticated `gh` (the same `gh api` call, token variables and repository-origin
  check as `review approve`), the CLI confirms the URL belongs to this repository's GitHub
  origin, that GitHub returns it under exactly that URL, and that its author is a human whose
  association is `OWNER`, `MEMBER` or `COLLABORATOR`. A review must be a submitted `APPROVED`
  review. The verified login is recorded as `approved_by = "github:LOGIN"` with
  `verification = "github"`; `--approved-by` is optional and, when given, must be that login.
  Anything that cannot be verified is refused with exit `2` and the artifact is not changed.

`--approval-mode github` asks for verification in a local project. A project configured for
`github` refuses `--approval-mode local`, so its records cannot fall back to an unverified claim.

A comment proves who wrote it, not what it says: whoever reads the evidence judges that it
approves the artifact. Verification is a check at transition time; the record lives in the
repository, so its protection is the pull request review of that change. `agentkit validate`
accepts records without a `verification` field (written before it existed), rejects unknown
values, and requires a `github` record to name a `github:LOGIN`. In a project configured for
`github` it also rejects every approval that is not `verification = "github"`, including records
without the field, so a project that switches to `github` must re-approve its older artifacts.

## Testing the installed OCR integration

Set `OCR_SMOKE_BIN` to an installed OCR executable, then run
`python -m unittest discover -s tests`. The optional smoke test creates a temporary Git repository
and checks `delegate preview` for clean and changed workspaces. It does not call an LLM or download
software. Without this variable, that test is skipped. A complete semantic review additionally
requires an OCR LLM endpoint or the host CLI backend below; a successful preview does not verify
semantic review.

## Host CLI review and evaluation

`--provider cli` uses installed OCR only for `delegate preview` and version-1 `delegate rule` JSON.
The host CLI reviews the selected Git diff, untracked files, rules and requirement background on stdin.
Set `AGENTKIT_REVIEW_COMMAND` in the calling environment to a trusted JSON argv array, for example:

```json
["codex", "exec", "--sandbox", "read-only", "--ephemeral", "--color", "never", "-"]
```

Claude or another CLI can be used through the same stdin/stdout contract. A Claude example is
`["claude", "--safe-mode", "--print", "--tools=", "--no-session-persistence", "--output-format", "text"]`.
On Windows, if only an npm `.cmd` shim is available, use `node` and the absolute path to the
installed CLI JavaScript entry point instead of the shim. No binary is selected by repository
configuration and nothing is downloaded at runtime. Authenticate the CLI through its normal login.
Choose a read-only/tool-disabled invocation: the harness does not sandbox arbitrary host commands.

The command must return a JSON object with OCR's `status` and `comments` shape; failures, incomplete
output and findings outside the selected files do not pass. Input is capped at 512 KiB, output at
8 MiB per stream, and execution at `[review].timeout_seconds`. These bound time and data, not billing;
CLI token usage is not available to the harness. Ref mode requires an existing commit and `--to`
requires `--from`.

Opt into the two-call live evaluation with `REVIEW_LIVE=1`, `OPEN_CODE_REVIEW_BIN` and
`AGENTKIT_REVIEW_COMMAND`, then run `python -m unittest discover -s tests -p test_cli_review.py -v`.
It checks a known division-by-zero defect and a clean control (zero high/critical false positives),
with 120 seconds per call. Normal CI uses deterministic tests and never calls a paid model.

## Freshness, recovery and approval trust

Each attempt captures source hashes and file modes, HEAD/index, resolved refs and background before review and
checks them again afterward. Status refuses stale inputs (`7`); legacy attempts without a snapshot
are explicitly unverified (`7`). Fingerprints exclude generated evidence, caches and environment
files, and contain hashes instead of source text. A changed manifest also invalidates the gate.

A process lock covers attempts, approvals and event numbering; concurrent writers are refused.
The OS releases the lock after a crash. `review recover` seals an interrupted attempt without
replacing partial evidence; rerunning review allocates the next attempt. A corrupt event log is
reported and requires inspection, never silently truncated.

With `enforce_artifact_gate = true`, CLI transition of a review artifact to `completed` requires
the latest attempt of a linked run to pass with current source. The default preserves the previous
manual artifact workflow.

Local approval mode records a claimed human identity and durable evidence; it does not authenticate
that identity, and artifact approvals made in it are marked `verification = "unverified"`. GitHub mode uses authenticated `gh api` to verify the precise review URL, human login,
collaborator association, submitted decision and commit against HEAD and the repository origin.
It requires a clean committed tree. Use `--actor github:LOGIN` and a URL ending in
`#pullrequestreview-ID`. Verification is recorded at approval time; it is not continuously polled
for later dismissal, and local evidence storage remains a trust boundary. See the
[GitHub review API](https://docs.github.com/en/rest/pulls/reviews#get-a-review-for-a-pull-request).
