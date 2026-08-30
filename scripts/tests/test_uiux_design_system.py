from __future__ import annotations

import json
from pathlib import Path
import tempfile
import unittest

from scripts.uiux_design_system import UIUXError, build_search_command, resolve_uiux_skill_dir, run_design_system


class UIUXDesignSystemTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_directory = tempfile.TemporaryDirectory(prefix="education-uiux-test-")
        self.root = Path(self.temp_directory.name)
        self.project = self.root / "project"
        self.project.mkdir()
        self.skill = self.root / "ui-ux-pro-max"
        (self.skill / "scripts").mkdir(parents=True)
        (self.skill / "data").mkdir()
        (self.skill / "SKILL.md").write_text(
            "---\nname: ui-ux-pro-max\ndescription: Fixture UI UX skill\n---\n",
            encoding="utf-8",
        )
        for relative in (
            "scripts/design_system.py",
            "data/products.csv",
            "data/styles.csv",
            "data/colors.csv",
            "data/typography.csv",
            "data/ui-reasoning.csv",
        ):
            path = self.skill / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("fixture\n", encoding="utf-8")
        (self.skill / "scripts/search.py").write_text(
            "import json\n"
            "import sys\n"
            "from pathlib import Path\n"
            "args = sys.argv\n"
            "output_dir = Path(args[args.index('--output-dir') + 1])\n"
            "master = output_dir / 'design-system' / 'fixture' / 'MASTER.md'\n"
            "master.parent.mkdir(parents=True, exist_ok=True)\n"
            "master.write_text('# Fixture design system\\n', encoding='utf-8')\n"
            "print(json.dumps({'persistence': {'status': 'success', 'master_file': str(master)}}))\n",
            encoding="utf-8",
        )

    def tearDown(self) -> None:
        self.temp_directory.cleanup()

    def test_resolver_requires_complete_payload(self) -> None:
        self.assertEqual(resolve_uiux_skill_dir(self.project, self.skill), self.skill.resolve())
        (self.skill / "data" / "ui-reasoning.csv").unlink()
        with self.assertRaises(UIUXError):
            resolve_uiux_skill_dir(self.project, self.skill)

    def test_command_is_explicit_and_never_forces_overwrite(self) -> None:
        command = build_search_command(
            self.skill / "scripts" / "search.py",
            "educational React learning app",
            "Fixture",
            self.project,
        )
        self.assertIn("--design-system", command)
        self.assertIn("--persist", command)
        self.assertIn("--json", command)
        self.assertNotIn("--force", command)

    def test_cli_fallback_persists_and_reports_master_file(self) -> None:
        report = run_design_system(
            project_root=self.project,
            query="educational React learning app",
            project_name="Fixture",
            skill_dir=self.skill,
            runtime_status="missing",
        )
        self.assertEqual(report["executionMode"], "cli-fallback")
        self.assertEqual(report["runtimeStatus"], "missing")
        self.assertEqual(report["status"], "success")
        master = Path(report["masterFile"])
        self.assertTrue(master.is_file())
        self.assertTrue((self.project / "work" / "education-webapp-redesign-uiux-report.json").is_file())
        saved = json.loads(
            (self.project / "work" / "education-webapp-redesign-uiux-report.json").read_text(
                encoding="utf-8"
            )
        )
        self.assertEqual(saved["masterFile"], str(master))

    def test_runtime_cli_rejects_unavailable_runtime(self) -> None:
        with self.assertRaises(UIUXError):
            run_design_system(
                project_root=self.project,
                query="educational React learning app",
                project_name="Fixture",
                skill_dir=self.skill,
                execution_mode="runtime-cli",
                runtime_status="missing",
            )


if __name__ == "__main__":
    unittest.main()
