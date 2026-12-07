from __future__ import annotations

import json
import tempfile
import tomllib
import unittest
from pathlib import Path
from unittest.mock import patch

from agentkit.generator import generate_claude, generate_codex, install_scaffold, update_hooks


class GeneratorTests(unittest.TestCase):
    def test_scaffold_includes_instructions_and_profiles(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            install_scaffold(root, name='quoted "project"')
            self.assertTrue((root / "AGENTS.md").is_file())
            self.assertTrue((root / "profiles" / "generic" / "profile.toml").is_file())
            manifest = (root / ".agent" / "project.toml").read_text(encoding="utf-8")
            self.assertIn('name = "quoted \\"project\\""', manifest)

    def test_scaffold_preserves_existing_instructions(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            instructions = root / "AGENTS.md"
            instructions.write_text("owned by project\n", encoding="utf-8")
            install_scaffold(root, name="fixture")
            self.assertEqual("owned by project\n", instructions.read_text(encoding="utf-8"))

    def test_generated_agent_supports_both_manifest_locations(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            generate_claude(root)
            developer = (root / ".claude" / "agents" / "developer.md").read_text(encoding="utf-8")
            self.assertIn("agentkit.toml", developer)
            self.assertIn(".agent/project.toml", developer)

    def test_scaffold_leaves_bytecode_caches_behind(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            source = Path(temp) / "source"
            for folder in ("core", "hooks", "profiles"):
                (source / folder).mkdir(parents=True)
            (source / "hooks" / "guard_git.py").write_text("print('guard')\n", encoding="utf-8")
            cache = source / "hooks" / "__pycache__"
            cache.mkdir()
            (cache / "guard_git.cpython-312.pyc").write_bytes(b"\x00")
            (source / "hooks" / "stray.pyc").write_bytes(b"\x00")
            project = Path(temp) / "project"
            with patch("agentkit.generator.package_root", return_value=source):
                install_scaffold(project, name="fixture")
            self.assertTrue((project / "hooks" / "guard_git.py").is_file())
            self.assertFalse((project / "hooks" / "__pycache__").exists())
            self.assertFalse((project / "hooks" / "stray.pyc").exists())

    def test_update_hooks_brings_an_older_project_up_to_date(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            install_scaffold(root, name="fixture")
            packaged = (root / "hooks" / "guard_git.py").read_bytes()
            (root / "hooks" / "guard_git.py").write_text("# older guard\n", encoding="utf-8")
            (root / "hooks" / "guard_role_gate.py").unlink()
            (root / "hooks" / "project_guard.py").write_text("# ours\n", encoding="utf-8")

            preview = update_hooks(root, dry_run=True)
            self.assertEqual(["guard_role_gate.py"], preview["added"])
            self.assertEqual(["guard_git.py"], preview["updated"])
            self.assertFalse((root / "hooks" / "guard_role_gate.py").exists())

            result = update_hooks(root)
            self.assertEqual(preview, result)
            self.assertEqual(packaged, (root / "hooks" / "guard_git.py").read_bytes())
            self.assertTrue((root / "hooks" / "guard_role_gate.py").is_file())
            self.assertEqual(
                "# ours\n", (root / "hooks" / "project_guard.py").read_text(encoding="utf-8")
            )
            self.assertIn("common.py", result["unchanged"])
            self.assertFalse((root / "hooks" / "__pycache__").exists())

            again = update_hooks(root)
            self.assertEqual([], again["added"] + again["updated"])

    def test_update_hooks_creates_the_folder_when_it_is_missing(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            result = update_hooks(root)
            self.assertIn("guard_credentials.py", result["added"])
            self.assertTrue((root / "hooks" / "common.py").is_file())

    def test_generated_claude_settings_register_every_guard(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            generate_claude(root)
            settings = json.loads((root / ".claude" / "settings.json").read_text(encoding="utf-8"))

            def commands(event: str) -> dict[str, str]:
                return {
                    entry["matcher"]: " ".join(hook["command"] for hook in entry["hooks"])
                    for entry in settings["hooks"][event]
                }

            before = commands("PreToolUse")
            self.assertIn("guard_credentials.py", before["Bash|PowerShell|Read|Glob|Grep"])
            self.assertIn("guard_git.py", before["Bash|PowerShell"])
            self.assertIn("guard_egress.py", before["Bash|PowerShell"])
            self.assertIn("guard_host.py", before["Bash|PowerShell"])
            self.assertIn("guard_role_scope.py", before["Write|Edit|MultiEdit"])
            self.assertIn("guard_role_gate.py", before["Agent|Task"])
            (output_matcher,) = commands("PostToolUse")
            for tool in ("Bash", "PowerShell", "Read", "Grep", "WebFetch", "mcp__.*"):
                self.assertIn(tool, output_matcher.split("|"))
            self.assertIn("scan_tool_output.py", commands("PostToolUse")[output_matcher])
            # every script the settings name is one the package ships
            shipped = {path.name for path in (Path(__file__).parents[1] / "hooks").glob("*.py")}
            for event in ("PreToolUse", "PostToolUse"):
                for entry in settings["hooks"][event]:
                    for hook in entry["hooks"]:
                        self.assertIn(hook["command"].split("hooks/")[-1], shipped)

    def test_committed_claude_settings_match_the_generator(self) -> None:
        repository = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            generate_claude(root)
            generated = json.loads((root / ".claude" / "settings.json").read_text(encoding="utf-8"))
        committed = json.loads(
            (repository / ".claude" / "settings.json").read_text(encoding="utf-8")
        )
        self.assertEqual(generated, committed)

    def test_generate_codex_creates_project_config_and_roles(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            generated = generate_codex(root)
            self.assertEqual(9, len(generated))
            config_path = root / ".codex" / "config.toml"
            config = tomllib.loads(config_path.read_text(encoding="utf-8"))
            self.assertNotIn("approval_policy", config)
            self.assertNotIn("sandbox_mode", config)
            self.assertTrue(config["features"]["multi_agent"])
            self.assertTrue(config["features"]["hooks"])
            self.assertEqual("agents/developer.toml", config["agents"]["developer"]["config_file"])
            developer = (root / ".codex" / "agents" / "developer.toml").read_text(encoding="utf-8")
            self.assertIn("core/roles/developer.toml", developer)
            self.assertIn("Never self-approve", developer)
            self.assertNotIn("sandbox_mode", developer)
            reviewer = (root / ".codex" / "agents" / "reviewer.toml").read_text(encoding="utf-8")
            self.assertIn('sandbox_mode = "read-only"', reviewer)
            hooks = json.loads((root / ".codex" / "hooks.json").read_text(encoding="utf-8"))
            self.assertEqual("*", hooks["hooks"]["PreToolUse"][0]["matcher"])
            handler = hooks["hooks"]["PreToolUse"][0]["hooks"][0]
            self.assertIn("uv run --no-project python", handler["command"])
            self.assertEqual(handler["command"], handler["commandWindows"])
            self.assertTrue((root / ".codex" / "hooks" / "pre_tool_use.py").is_file())

    def test_generate_codex_is_additive_unless_forced(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            config = root / ".codex" / "config.toml"
            config.parent.mkdir(parents=True)
            config.write_text("project owned\n", encoding="utf-8")
            generate_codex(root)
            self.assertEqual("project owned\n", config.read_text(encoding="utf-8"))
            generate_codex(root, force=True)
            forced = config.read_text(encoding="utf-8")
            self.assertIn("multi_agent = true", forced)
            self.assertNotIn("approval_policy", forced)

    def test_dry_run_does_not_touch_destination(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / "new-project"
            scaffold = install_scaffold(root, name="preview", dry_run=True)
            codex = generate_codex(root, dry_run=True)
            self.assertFalse(root.exists())
            self.assertGreaterEqual(len(scaffold), 5)
            self.assertEqual(9, len(codex))


if __name__ == "__main__":
    unittest.main()
